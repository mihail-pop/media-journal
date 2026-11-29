from core.services.g_api_errors import ApiError, ApiClient, api_errors, require_api_data
import json
import re
import time
import datetime
import unicodedata

import requests
from django.apps import apps
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET

from core.models import APIKey, MediaItem
from core.services.m_games import get_igdb_token
from core.services.g_api import serialize_game_screenshot
from core.services.g_utils import adult_content_allowed, normalize_search_text
from core.services.g_details_sections import IGDB_FIELDS, initial_igdb_bundle

IGDB_ACCESS_TOKEN = None
IGDB_TOKEN_EXPIRY = 0


@ensure_csrf_cookie
@require_GET
@api_errors('igdb')
def igdb_search(request):
    query = request.GET.get("q", "").strip()
    if not query:
        return JsonResponse({"error": "Query parameter 'q' is required."}, status=400)

    token = get_igdb_token()
    if not token:
        return JsonResponse({"error": "Failed to get IGDB access token."}, status=500)

    try:
        igdb_keys = APIKey.objects.get(name="igdb")
    except APIKey.DoesNotExist:
        return JsonResponse({"error": "IGDB API keys not found."}, status=500)

    headers = {
        "Client-ID": igdb_keys.key_1,
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }

    ascii_query = unicodedata.normalize('NFKD', query).encode('ascii', 'ignore').decode('ascii').lower()
    query_slug = '-'.join(re.sub(r'[^a-z0-9\s-]', '', ascii_query).split())

    def title_key(title):
        return re.sub(r'[\W_]+', ' ', normalize_search_text(title)).strip()

    query_title = title_key(query)
    adult_condition = '' if adult_content_allowed() else '(themes = null | themes != (42))'
    adult_search_filter = f'where {adult_condition};' if adult_condition else ''
    fields = 'id, name, cover.url, slug'
    search_query = json.dumps(query, ensure_ascii=False)

    def rank(game):
        name = title_key(game.get('name'))
        if (query_slug and game.get('slug') == query_slug) or (query_title and name == query_title):
            return 0
        aliases = game.get('alternative_names') or []
        if query_title and any(title_key(alias.get('name')) == query_title for alias in aliases):
            return 1
        if query_title and name.startswith(query_title):
            return 2
        if query_title and query_title in name:
            return 3
        return 4

    # Reuse the HTTP connection if a second query is needed.
    with requests.Session() as session:
        client = ApiClient('igdb', session)

        def get_games(body):
            response = client.post('https://api.igdb.com/v4/games', headers=headers,
                                   data=body.encode('utf-8'), timeout=(10, 30))
            games = response.json()
            require_api_data(
                isinstance(games, list) and all(isinstance(game, dict) and game.get('id') for game in games),
                'igdb',
            )
            return games

        matches = get_games(
            f'search {search_query}; fields {fields}, alternative_names.name; {adult_search_filter} limit 30;'
        )
        ranked = [(rank(game), game) for game in matches]

        # An expansion can match the prefix even when the base game is missing.
        if len(query_slug) > 2 and not any(priority <= 1 for priority, _ in ranked):
            condition = f'slug = "{query_slug}"'
            if adult_condition:
                condition += f' & {adult_condition}'
            try:
                direct_matches = get_games(f'fields {fields}; where {condition}; limit 1;')
            except ApiError:
                if not ranked:
                    raise
            else:
                ranked.extend((0, game) for game in direct_matches)

    results = []
    seen_ids = set()
    for _, game in sorted(ranked, key=lambda entry: entry[0]):
        game_id = str(game['id'])
        if game_id not in seen_ids:
            cover = (game.get('cover') or {}).get('url')
            if cover:
                cover = cover.replace('t_thumb', 't_cover_big')
                if cover.startswith('//'):
                    cover = 'https:' + cover
            results.append({'id': game_id, 'title': game.get('name', 'Untitled'), 'poster_path': cover})
            seen_ids.add(game_id)

    return JsonResponse({'results': results[:30]})


@ensure_csrf_cookie
@require_GET
@api_errors('igdb', detail_page=True)
def igdb_detail(request, igdb_id):
    try:
        item = MediaItem.objects.get(provider_ids__igdb=str(igdb_id))
        in_my_list = True
    except MediaItem.DoesNotExist:
        in_my_list = False
        item = None

    formatted_release_date = ""

    if in_my_list:
        screenshots = item.game_screenshots.order_by('position', 'date_added', 'pk')

        # Format release date from DB
        if item.release_date:
            try:
                parsed_date = datetime.datetime.strptime(item.release_date, "%Y-%m-%d")
                formatted_release_date = parsed_date.strftime("%d %B %Y")
            except ValueError:
                formatted_release_date = item.release_date

        # Slice screenshots for initial load
        total_screenshots = screenshots.count()
        initial_screenshots = [serialize_game_screenshot(shot) for shot in screenshots[:40]]

        # Get theme mode
        AppSettings = apps.get_model("core", "AppSettings")
        settings = AppSettings.objects.first()
        theme_mode = settings.theme_mode if settings else "dark"
        details_sections_order = settings.details_sections_order if settings else []

        context = {
            "item": item,
            "item_id": item.id,
            "source": "igdb",
            "source_id": igdb_id,
            "media_type": "game",
            "title": item.title,
            "overview": item.overview,
            "poster_url": item.cover_url,
            "banner_url": item.banner_url,
            "release_date": formatted_release_date,
            "cast": [],
            "seasons": None,
            "recommendations": [],
            "screenshots": initial_screenshots,
            "total_screenshots": total_screenshots,
            "in_my_list": True,
            "page_type": "game",
            "theme_mode": theme_mode,
            "details_sections_order": details_sections_order,
        }
        return render(request, "core/p_media_details.html", context)

    # Not in DB, fetch from IGDB API but DO NOT save to DB
    token = get_igdb_token()
    if not token:
        return JsonResponse({"error": "Failed to get IGDB access token."}, status=500)

    try:
        igdb_keys = APIKey.objects.get(name="igdb")
    except APIKey.DoesNotExist:
        return JsonResponse({"error": "IGDB API keys not found."}, status=500)

    headers = {
        "Client-ID": igdb_keys.key_1,
        "Authorization": f"Bearer {token}",
    }

    query = f"""
    fields {IGDB_FIELDS};
    where id = {igdb_id};
    """

    response = ApiClient('igdb').post(
        "https://api.igdb.com/v4/games", headers=headers, data=query
    )
    if response.status_code != 200:
        return JsonResponse({"error": "Failed to fetch details from IGDB."}, status=500)

    data = response.json()
    require_api_data(isinstance(data, list), 'igdb')
    if not data:
        raise ApiError('igdb', 'not_found')

    game = data[0]
    title = game.get("name") or "Unknown Title"
    overview = game.get("summary") or game.get("storyline") or ""

    poster_url = None
    if "cover" in game and game["cover"]:
        raw_url = game["cover"]["url"].replace("t_thumb", "t_cover_big_2x")
        poster_url = raw_url if raw_url.startswith("https:") else "https:" + raw_url

    screenshots = []
    for ss in game.get("screenshots", []):
        if ss and "url" in ss:
            raw_url = ss["url"].replace("t_thumb", "t_1080p")
            url = raw_url if raw_url.startswith("https:") else "https:" + raw_url
            screenshots.append({"url": url, "is_full_url": True})

    banner_url = None

    if "artworks" in game and game["artworks"]:
        first_artwork = game["artworks"][0]
        if first_artwork and "url" in first_artwork:
            raw_url = first_artwork["url"].replace("t_thumb", "t_1080p")
            banner_url = raw_url if raw_url.startswith("https:") else "https:" + raw_url

    # Fallback to screenshot if no artwork is present
    if not banner_url and screenshots:
        banner_url = screenshots[0]["url"]
        screenshots = screenshots[1:] if len(screenshots) > 1 else []

    # Slice screenshots for initial load
    total_screenshots = len(screenshots)
    initial_screenshots = screenshots[:40]

    # Format release date from IGDB (timestamp -> %Y-%m-%d -> %d %B %Y)
    if game.get("first_release_date"):
        try:
            date_str = time.strftime(
                "%Y-%m-%d", time.localtime(game["first_release_date"])
            )
            parsed_date = datetime.datetime.strptime(date_str, "%Y-%m-%d")
            formatted_release_date = parsed_date.strftime("%d %B %Y")
        except Exception:
            formatted_release_date = ""  # fallback if error

    recommendations = []
    for rec in game.get("similar_games", [])[:16]:
        rec_cover_url = None
        if rec.get("cover") and rec["cover"].get("url"):
            rec_cover_url = "https:" + rec["cover"]["url"].replace(
                "t_thumb", "t_cover_big"
            )
        recommendations.append(
            {
                "id": rec["id"],
                "title": rec["name"],
                "poster_path": rec_cover_url,
            }
        )

    genres = [g["name"] for g in game.get("genres", []) if "name" in g]
    platforms = [p["name"] for p in game.get("platforms", []) if "name" in p]

    # Get theme mode
    AppSettings = apps.get_model("core", "AppSettings")
    settings = AppSettings.objects.first()
    theme_mode = settings.theme_mode if settings else "dark"
    details_sections_order = settings.details_sections_order if settings else []

    context = {
        "item": None,
        "item_id": None,
        "source": "igdb",
        "source_id": igdb_id,
        "media_type": "game",
        "title": title,
        "overview": overview,
        "poster_url": poster_url,
        "banner_url": banner_url,
        "release_date": formatted_release_date,
        "cast": [],
        "seasons": None,
        "recommendations": recommendations,
        "screenshots": initial_screenshots,
        "total_screenshots": total_screenshots,
        "details_bundle": initial_igdb_bundle(game, headers),
        "genres": genres,
        "platforms": platforms,
        "in_my_list": False,
        "page_type": "game",
        "theme_mode": theme_mode,
        "details_sections_order": details_sections_order,
    }

    return render(request, "core/p_media_details.html", context)
