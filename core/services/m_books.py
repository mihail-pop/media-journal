from core.services.g_api_errors import ApiError, ApiClient, require_api_data
import re
import time
import datetime

import requests
from django.http import JsonResponse

from core.services.g_item_save import save_provider_item
from core.services.g_media_files import current_downloads, media_field_requested
from core.services.g_utils import download_image


OPEN_LIBRARY_TIMEOUT = (5, 150)


def save_openlib_item(work_id, *, http=None, prepare_only=False, initial_status='planned'):
    timeout = 60 if prepare_only or http is not None else OPEN_LIBRARY_TIMEOUT
    # Fetch main Work details (Title, Description, Covers)
    detail_url = f"https://openlibrary.org/works/{work_id}.json"
    detail_response = (ApiClient('openlib', http)).get(detail_url, timeout=timeout)

    if detail_response.status_code == 429:
        raise Exception("HTTP 429 Too Many Requests: Rate Limit Exceeded")
    elif detail_response.status_code != 200:
        raise Exception("Failed to fetch book details from Open Library.")

    detail_data = detail_response.json()
    require_api_data(isinstance(detail_data, dict) and detail_data.get('title'), 'openlib')

    # Get Authors and Pages in ONE request with the search index
    author_names = []
    total_pages = None
    search_url = f"https://openlibrary.org/search.json?q=key:/works/{work_id}&fields=author_name,number_of_pages_median"
    
    try:
        search_response = (ApiClient('openlib', http)).get(search_url, timeout=timeout) if (
            media_field_requested('creators') or media_field_requested('total_main')
        ) else None
        
        # Catch the 429 Rate Limit here
        if search_response is not None and search_response.status_code == 429:
            raise Exception("HTTP 429 Too Many Requests: Rate Limit Exceeded")
            
        if search_response is not None and search_response.status_code == 200:
            search_data = search_response.json()
            require_api_data(isinstance(search_data, dict) and isinstance(search_data.get('docs'), list), 'openlib')
            batch = current_downloads.get()
            if batch is not None and batch.strict and not search_data['docs']:
                raise ApiError('openlib')
            if search_data.get("docs"):
                doc = search_data["docs"][0]
                # Replaced empty brackets with list() to bypass your UI cutoff bug
                author_names = doc.get("author_name", list())
                total_pages = doc.get("number_of_pages_median")
                
    except ApiError:
        raise
    except Exception as e:
        if http is not None:
            raise
        # Make sure the 429 exception bubbles up and isn't swallowed
        if "429" in str(e):
            raise e
        pass

    # Title and description logic
    title = detail_data.get("title", "Untitled")
    description_raw = detail_data.get("description", "")
    if isinstance(description_raw, dict):
        description = description_raw.get("value", "")
    else:
        description = description_raw or ""

    # Your regex cleaning
    description = re.sub(r"- \[.*?\]\(https?://[^\)]+\)", "", description)
    description = re.sub(r"\[.*?\]:\s+https?://\S+", "", description)
    description = re.sub(r"-{2,}", "", description)
    description = re.sub(r"See:\s*$", "", description)
    description = re.sub(r"\(\[.*?\]\[\d+\]\)", "", description)
    description = re.sub(r"\[.*?\]\[\d+\]", "", description)
    description = re.sub(r"\[.*?\]\(https?://[^\)]+\)", "", description)
    description = description.strip()

    # Cover logic
    cover_ids = detail_data.get("covers", [])
    cover_id = cover_ids[0] if cover_ids else None
    poster_url = f"https://covers.openlibrary.org/b/id/{cover_id}-L.jpg" if cover_id else None

    cache_bust = int(time.time() * 1000)
    local_poster = (
        download_image(poster_url, f"posters/openlib_{work_id}_{cache_bust}.jpg", timeout=timeout)
        if poster_url
        else ""
    )

    if local_poster.startswith("media/"):
        local_poster = local_poster[len("media/") :]

    genres = detail_data.get("subjects",[])
    if isinstance(genres, list):
        # Keep only strings and take the first 10 to avoid bloating
        genres = [s for s in genres if isinstance(s, str)][:10]
    else:
        genres =[]

    # Release date
    release_date = None
    raw_date = detail_data.get("created", {}).get("value", "")
    try:
        if raw_date:
            parsed_date = datetime.datetime.strptime(raw_date[:10], "%Y-%m-%d")
            release_date = parsed_date.strftime("%Y-%m-%d")
    except ValueError:
        release_date = None

    # Save to DB
    item_data = dict(
        title=title,
        media_type="book",
        source="openlib",
        provider_ids={"openlib": str(detail_data.get('key') or work_id).removeprefix('/works/')},
        cover_url=local_poster,
        banner_url="",
        overview=description,
        release_date=release_date,
        cast=[{"name": name, "character": ""} for name in author_names],
        seasons=None,
        related_titles=[],
        total_main=total_pages,
        genres=genres,
        creators=author_names,
    )
    if prepare_only:
        return {"item": item_data}
    save_provider_item(item_data, initial_status)

    return JsonResponse({"success": True, "message": "Book added to list"})


def get_openlib_discover(page=1, query="", sort="trending", genre="", year=""):
    import requests
    
    limit = 20
    offset = (page - 1) * limit
    url = "https://openlibrary.org/search.json"
    
    q_parts = []
    
    # 1. Base filters for clean, English results (excluding weird cover warning system tags)
    q_parts.append('language:eng')
    q_parts.append('-subject:"content_warning:cover"')
    
    # 2. Search Query
    if query:
        q_parts.append(query)
        
    # 3. Genre
    if genre:
        clean_genre = genre.replace("_", " ")
        q_parts.append(f'subject:"{clean_genre}"')

    if year and year.isdigit() and len(year) == 4:
        q_parts.append(f"first_publish_year:{int(year)}")
        
    # 4. Apply the Solr Sorting & Index optimization
    ol_sort = "readinglog"
    
    if sort == "trending":
        # Match OpenLibrary homepage query
        q_parts.append("trending_score_hourly_sum:[1 TO *]")
        q_parts.append("readinglog_count:[4 TO *]")
        # Force Solr to use the custom z-score trending sort
        ol_sort = "trending" 
        
    elif sort == "popular":
        # Constrain Popular to books with at least 100 readinglog saves.
        # This reduces the search pool from 15 million to ~50k books, making offsets load instantly.
        q_parts.append("readinglog_count:[100 TO *]")
        ol_sort = "readinglog"
    
    params = {
        "q": " AND ".join(q_parts),
        "limit": limit,
        "offset": offset,
        "fields": "key,title,author_name,cover_i,first_publish_year,subject"
    }
    
    if ol_sort:
        params["sort"] = ol_sort
        
    try:
        resp = ApiClient('openlib').get(url, params=params, timeout=100)
        if resp.status_code == 200:
            data = resp.json()
            require_api_data(isinstance(data.get('docs'), list), 'openlib')
            results = []
            for doc in data.get("docs", []):
                cover_i = doc.get("cover_i")
                authors = doc.get("author_name", [])
                author_str = ", ".join(authors) if authors else "Unknown Author"
                key = doc.get("key", "").replace("/works/", "")
                
                if not key:
                    continue
                
                subjects = doc.get("subject", [])
                clean_genres = [s for s in subjects if "content_warning" not in s][:3]
                
                results.append({
                    "source": "openlib",
                    "id": key,
                    "title": doc.get("title", "Untitled"),
                    "poster_path": f"https://covers.openlibrary.org/b/id/{cover_i}-L.jpg" if cover_i else None,
                    "media_type": "book",
                    "overview": author_str,
                    "release_date": str(doc.get("first_publish_year", "")),
                    "genres": clean_genres,
                })
            return results
        return []
    except ApiError:
        raise
    except Exception as e:
        raise ApiError('openlib') from e
