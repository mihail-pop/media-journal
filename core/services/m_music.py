from urllib.parse import parse_qs, urlsplit
from core.services.g_api_errors import ApiError, ApiClient, MusicBrainzBusy, require_api_data
import time
import threading
import logging
import datetime
import re
from random import uniform

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from django.http import JsonResponse
from django.utils.http import parse_http_date_safe

from core.models import MediaItem
from core.services.g_item_save import save_provider_item
from core.services.g_media_files import media_field_requested
from core.services.g_utils import download_image
from core.context_processors import version_context

logger = logging.getLogger(__name__)

last_request_time = None
_rate_limit_lock = threading.Lock()

def get_mb_session():
    session = requests.Session()
    # 5 retries with exponential backoff (1s, 2s, 4s, 8s, 16s) = ~30s total window
    retry = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
        raise_on_status=False,
        respect_retry_after_header=False  # CRITICAL: Ignores MB's 1s instruction so our exponential backoff actually works to bypass the AI scraper traffic
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    
    # Dynamically pull the version from context processors (ignoring the request arg)
    app_version = version_context(None).get("version", "v1.0")
    
    # Set the User-Agent strictly as recommended
    session.headers.update({
        "User-Agent": f"MediaJournal/{app_version} ( https://github.com/mihail-pop/media-journal )"
    })
    return session

# Global session to use for all MusicBrainz calls
mb_session = get_mb_session()


def wait_for_rate_limit():
    """
    Ensures that at least one second has passed since the last API call for all the musicbrainz functions.
    """
    global last_request_time
    with _rate_limit_lock:
        if last_request_time is not None:
            remaining = 1 - (time.monotonic() - last_request_time)
            if remaining > 0:
                time.sleep(remaining)
        last_request_time = time.monotonic()


def fetch_musicbrainz_once(url, *, params):
    """Make one paced request and leave any retries to the caller."""
    wait_for_rate_limit()
    try:
        return ApiClient('musicbrainz').get(
            url, params=params, headers={'User-Agent': mb_session.headers['User-Agent']}, timeout=10,
        ).json()
    except ApiError as error:
        upstream = getattr(error.__cause__, 'response', None)
        if upstream is not None and upstream.status_code in (429, 503):
            raise MusicBrainzBusy(upstream) from error
        raise


def musicbrainz_search_terms(query):
    """Treat the input as words and require each one in the provider search."""
    words = re.sub(r'[^\w\s]', ' ', query).lower().split()
    return ' AND '.join(word for word in words if word not in ('and', 'or', 'not'))


def check_musicbrainz_status():
    """Allow two short, paced retries before reporting MusicBrainz as throttled."""
    for attempt in range(3):
        try:
            fetch_musicbrainz_once(
                'https://musicbrainz.org/ws/2/recording',
                params={'query': 'test', 'limit': 1, 'fmt': 'json'},
            )
            return 'ok'
        except MusicBrainzBusy as error:
            if attempt == 2:
                return 'rate_limited'
            try:
                retry_after = float(error.retry_after)
            except ValueError:
                retry_at = parse_http_date_safe(error.retry_after)
                retry_after = retry_at - time.time() if retry_at is not None else 0
            delay = max(1.5 * 2 ** attempt, retry_after)
            if delay > 8:
                return 'rate_limited'
            time.sleep(delay + uniform(0, 0.6))
        except ApiError as error:
            upstream = getattr(error.__cause__, 'response', None)
            # Other 4xx responses still show that the provider is reachable.
            return 'ok' if upstream is not None and 400 <= upstream.status_code < 500 else 'down'


def fetch_musicbrainz_recording(recording_id, *, http=None):
    recording_url = f"https://musicbrainz.org/ws/2/recording/{recording_id}"
    recording_params = {
        "inc": "artists+releases+release-groups+isrcs+tags",
        "fmt": "json",
    }

    if http is None:
        recording_data = fetch_musicbrainz_once(recording_url, params=recording_params)
    else:
        wait_for_rate_limit()
        recording_data = ApiClient('musicbrainz', http).get(recording_url, params=recording_params, timeout=10).json()
    require_api_data(isinstance(recording_data, dict) and recording_data.get('id') and recording_data.get('title'), 'musicbrainz')
    return recording_data


def save_musicbrainz_item(recording_id, *, http=None, prepare_only=False, initial_status='planned'):
    if prepare_only and http is None:
        http = mb_session
    recording_data = fetch_musicbrainz_recording(recording_id, http=http)

    # Get title and artist
    title = recording_data.get("title", "Untitled")
    artist_credits = recording_data.get("artist-credit", [])
    artists = ", ".join([a.get("name", "") for a in artist_credits])
    artist_label = "Artist" if len(artist_credits) == 1 else "Artists"

    # Get first release by date and ISRC
    first_release = ""
    first_release_id = ""
    first_release_type = ""
    releases = recording_data.get("releases", [])
    if releases:
        sorted_releases = sorted(
            [r for r in releases if r.get("date")], key=lambda x: x.get("date", "")
        )
        if sorted_releases:
            release = sorted_releases[0]
            first_release = release.get("title", "")
            first_release_id = release.get("id", "")
            first_release_type = release.get("release-group", {}).get(
                "primary-type", ""
            )

    isrcs = recording_data.get("isrcs", [])
    isrc = isrcs[0] if isrcs else ""

    # Get genres from tags
    genres = [tag.get("name", "") for tag in recording_data.get("tags", [])[:10]]
    creators =[a.get("name", "") for a in artist_credits if a.get("name")]

    # Build overview
    overview_parts = []
    if artists:
        overview_parts.append(f"{artist_label}: {artists}")
    if first_release:
        release_display = (
            f"{first_release} ({first_release_type})"
            if first_release_type
            else first_release
        )
        overview_parts.append(f"First released as: {release_display}")
    if genres:
        overview_parts.append(f"Genres: {', '.join(genres)}")
    overview = "\n".join(overview_parts)

    # Store data in cast field
    cast_data = {
        "artists": [
            {"name": a.get("name", ""), "id": a.get("artist", {}).get("id", "")}
            for a in artist_credits
        ],
        "genres": genres,
        "album": {
            "title": first_release,
            "id": first_release_id,
            "type": first_release_type,
        }
        if first_release
        else None,
        "isrc": isrc,
    }

    # Search YouTube
    youtube_links = []
    local_poster = ""
    if isrc:
        search_query = isrc
    else:
        search_query = f"{artists} {title}"

    # Simple YouTube search
    try:
        import unicodedata
        import urllib.parse

        def normalize_text(text):
            # Remove accents and convert to lowercase
            text = "".join(
                c
                for c in unicodedata.normalize("NFD", text)
                if unicodedata.category(c) != "Mn"
            ).lower()
            # Keep only letters, numbers and spaces
            text = "".join(c for c in text if c.isalnum() or c.isspace())
            # Normalize all whitespace to single spaces
            return " ".join(text.split())

        yt_search_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote(search_query)}"

        yt_headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
        yt_response = requests.get(yt_search_url, headers=yt_headers, timeout=10)

        if yt_response.status_code == 200:
            import re

            # Find video entries
            video_ids = re.findall(r'"videoId":"([^"]+)"', yt_response.text)

            # Get unique videos
            videos = []
            seen = set()
            for vid in video_ids:
                if vid not in seen and len(videos) < 10:
                    videos.append(vid)
                    seen.add(vid)

            # Match videos by title
            best_video = None
            title_normalized = normalize_text(title)

            video_titles = []
            for video_id in videos:
                video_pos = yt_response.text.find(f'"videoId":"{video_id}"')
                if video_pos == -1:
                    continue
                search_window = yt_response.text[video_pos : video_pos + 2000]
                title_pattern = r'"title":{"runs":\[{"text":"([^"]+)"}'
                title_match = re.search(title_pattern, search_window)

                if title_match:
                    video_title = title_match.group(1)
                    video_title_normalized = normalize_text(video_title)
                    video_titles.append((video_id, video_title, video_title_normalized))

                    if (
                        title_normalized in video_title_normalized
                        or video_title_normalized in title_normalized
                    ):
                        best_video = video_id
                        break

            # Fallback: try matching by artist names
            if not best_video and artists:
                artist_list = [normalize_text(a.strip()) for a in artists.split(",")]

                for artist_name in artist_list:
                    for video_id, video_title, video_title_normalized in video_titles:
                        if artist_name in video_title_normalized:
                            best_video = video_id
                            break
                    if best_video:
                        break

            if not best_video and isrc:
                # Retry search by title + artist
                search_query = f"{artists} {title}"
                yt_search_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote(search_query)}"
                yt_response = requests.get(
                    yt_search_url, headers=yt_headers, timeout=10
                )

                video_ids = re.findall(r'"videoId":"([^"]+)"', yt_response.text)
                videos = []
                seen = set()
                for vid in video_ids:
                    if vid not in seen and len(videos) < 10:
                        videos.append(vid)
                        seen.add(vid)

                video_titles = []
                for video_id in videos:
                    video_pos = yt_response.text.find(f'"videoId":"{video_id}"')
                    if video_pos == -1:
                        continue
                    search_window = yt_response.text[video_pos : video_pos + 2000]
                    title_pattern = r'"title":{"runs":\[{"text":"([^"]+)"}'
                    title_match = re.search(title_pattern, search_window)
                    if title_match:
                        video_title = title_match.group(1)
                        video_title_normalized = normalize_text(video_title)
                        video_titles.append(
                            (video_id, video_title, video_title_normalized)
                        )
                        if (
                            normalize_text(title) in video_title_normalized
                            or video_title_normalized in normalize_text(title)
                        ):
                            best_video = video_id
                            break

                # fallback by artist again
                if not best_video and artists:
                    artist_list = [
                        normalize_text(a.strip()) for a in artists.split(",")
                    ]
                    for artist_name in artist_list:
                        for (
                            video_id,
                            video_title,
                            video_title_normalized,
                        ) in video_titles:
                            if artist_name in video_title_normalized:
                                best_video = video_id
                                break
                        if best_video:
                            break

            if best_video:
                youtube_links.append(
                    {
                        "url": f"https://www.youtube.com/watch?v={best_video}",
                        "position": 1,
                    }
                )
                # Try maxresdefault first, fallback to hqdefault if not available
                max_res_url = (
                    f"https://img.youtube.com/vi/{best_video}/maxresdefault.jpg"
                )
                try:
                    img_check = requests.head(max_res_url, timeout=3)
                    if (
                        img_check.status_code == 200
                        and int(img_check.headers.get("content-length", 0)) > 5000
                    ):
                        thumbnail_url = max_res_url
                    else:
                        thumbnail_url = (
                            f"https://img.youtube.com/vi/{best_video}/hqdefault.jpg"
                        )
                except Exception:
                    thumbnail_url = (
                        f"https://img.youtube.com/vi/{best_video}/hqdefault.jpg"
                    )
                cache_bust = int(time.time() * 1000)
                folder = 'posters' if media_field_requested('cover_url') else 'banners'
                local_poster = local_banner = download_image(
                    thumbnail_url, f"{folder}/musicbrainz_{recording_id}_{cache_bust}.jpg",
                )
            else:
                print("[SAVE] No match found, saving without YouTube link")
    except Exception as e:
        print(f"[SAVE] YouTube search error: {str(e)}")
        pass

    # Get release date
    release_date = None
    releases = recording_data.get("releases", [])
    if releases:
        first_release = releases[0]
        release_date_str = first_release.get("date", "")

        # Format release date
        if release_date_str:
            try:
                if len(release_date_str) >= 10:
                    parsed_date = datetime.datetime.strptime(
                        release_date_str[:10], "%Y-%m-%d"
                    )
                    release_date = parsed_date.strftime("%Y-%m-%d")
                elif len(release_date_str) >= 4:
                    release_date = f"{release_date_str[:4]}-01-01"
            except ValueError:
                pass

    # Save to database
    item_data = dict(
        title=title,
        media_type="music",
        source="musicbrainz",
        provider_ids={"musicbrainz": str(recording_data['id'])},
        cover_url=local_poster,
        banner_url=local_banner if "local_banner" in locals() else "",
        overview=overview,
        release_date=release_date,
        cast=cast_data,
        seasons=None,
        related_titles=[],
        genres=genres,
        creators=creators,
    )
    if prepare_only:
        return {"item": item_data, "music_videos": youtube_links}
    save_provider_item(item_data, initial_status, music_videos=youtube_links)

    return JsonResponse({"success": True, "message": "Song added to list"})


def get_music_extra_info(recording_id, artist_id=None, album_id=None):

    print(
        f"[MUSIC] Starting for recording_id: {recording_id}, artist_id: {artist_id}, album_id: {album_id}"
    )

    cast_data = {}
    try:
        item = MediaItem.objects.get(provider_ids__musicbrainz=str(recording_id))
        cast_data = item.cast or {}
        if not artist_id:
            artist_id = (
                cast_data.get("artists", [{}])[0].get("id", "")
                if cast_data.get("artists")
                else ""
            )
        if not album_id:
            album_id = (
                cast_data.get("album", {}).get("id", "")
                if cast_data.get("album")
                else ""
            )
        print(f"[MUSIC] From DB - artist_id: {artist_id}, album_id: {album_id}")
    except MediaItem.DoesNotExist:
            print("[MUSIC] Item not in DB, using passed IDs")

    album_tracks = []
    artist_singles = []
    album_title = (cast_data.get('album') or {}).get('title') or ''

    # Fetch album tracks
    if album_id:
        time.sleep(1)
        album_url = f"https://musicbrainz.org/ws/2/release/{album_id}"
        album_params = {"inc": "recordings", "fmt": "json"}
        try:
            album_response = ApiClient('musicbrainz', mb_session).get(
                album_url, params=album_params, timeout=10
            )
            if album_response.status_code == 429:
                raise Exception("HTTP 429 Too Many Requests: Rate Limit Exceeded")
            print(f"[MUSIC] Album status: {album_response.status_code}")
            if album_response.status_code == 200:
                album_data = album_response.json()
                album_title = album_data.get('title') or album_title
                for medium in album_data.get("media", []):
                    for track in medium.get("tracks", []):
                        recording = track.get("recording", {})
                        rec_id = recording.get("id", "")
                        if rec_id and rec_id != recording_id:
                            album_tracks.append(
                                {"title": recording.get("title", ""), "id": rec_id}
                            )
                print(f"[MUSIC] Album tracks: {len(album_tracks)}")
        except ApiError:
            raise
        except Exception as e:
            print(f"[MUSIC] Album error: {e}")

    # Fetch artist singles via release-groups (no IDs)
    if artist_id:
        time.sleep(1)
        rg_url = "https://musicbrainz.org/ws/2/release-group"
        rg_params = {
            "artist": artist_id,
            "type": "single",
            "fmt": "json",
            "limit": 100,
            "offset": 0,
        }

        try:
            while True:
                rg_response = ApiClient('musicbrainz', mb_session).get(
                    rg_url, params=rg_params, timeout=10
                )
                if rg_response.status_code == 429:
                    raise Exception("HTTP 429 Too Many Requests: Rate Limit Exceeded")
                elif rg_response.status_code != 200:
                    print(f"[MUSIC] Release-group request failed: {rg_response.status_code}")
                    break

                rg_data = rg_response.json()
                rgs = rg_data.get("release-groups", [])
                print(
                    f"[MUSIC] Retrieved {len(rgs)} release-groups at offset {rg_params['offset']}"
                )

                for rg in rgs:
                    secondary_types = rg.get("secondary-types", [])
                    if secondary_types:
                        continue  # skip live, remix, compilation, EP

                    title = rg.get("title", "")
                    earliest_date = rg.get("first-release-date", "")
                    if title:
                        artist_singles.append({"title": title, "date": earliest_date})

                if len(rgs) < 100:
                    break
                rg_params["offset"] += 100

            # Sort by date descending (newest → oldest)
            artist_singles.sort(key=lambda x: x["date"] or "0000-00-00", reverse=True)
            print(f"[MUSIC] Total singles after sort: {len(artist_singles)}")
        except ApiError:
            raise
        except Exception as e:
            print(f"[MUSIC] Singles error: {e}")

    print(
        f"[MUSIC] Returning tracks={len(album_tracks)}, singles={len(artist_singles)}"
    )
    return {"album_tracks": album_tracks, "artist_singles": artist_singles, "album_title": album_title}

def get_musicbrainz_discover(page=1, query="", sort="trending", genre="", year=""):
    results = []
    
    # 1. If pure trending/popular (no search/genre/year), hit ListenBrainz for Sitewide Stats
    if not query and not genre and not year:
        try:
            offset = (page - 1) * 20
            if offset >= 100: 
                return [] # LB stats endpoint currently caps around 100
            
            # Trending = This Month. Popular = All Time.
            lb_range = "this_month" if sort == "trending" else "all_time"
            
            url = "https://api.listenbrainz.org/1/stats/sitewide/recordings"
            resp = ApiClient('listenbrainz', mb_session).get(url, params={"count": 100, "range": lb_range}, timeout=10)
            
            if resp.status_code == 200:
                recordings = resp.json().get("payload", {}).get("recordings", [])
                require_api_data(isinstance(resp.json().get('payload', {}).get('recordings'), list), 'listenbrainz')
                chunk = recordings[offset:offset+20]
                
                for rec in chunk:
                    mbid = rec.get("recording_mbid")
                    release_mbid = rec.get("release_mbid")
                    
                    poster_url = f"https://coverartarchive.org/release/{release_mbid}/front-250" if release_mbid else None
                        
                    results.append({
                        "source": "musicbrainz",
                        "id": mbid,
                        "title": rec.get("track_name", "Unknown"),
                        "poster_path": poster_url,
                        "media_type": "music",
                        "overview": rec.get("artist_name", ""),
                    })
                return results
        except Exception as e:
            print(f"ListenBrainz API error: {e}")
            pass # Fallback to MusicBrainz

    # 2. Otherwise (Filtered/Search), hit MusicBrainz Recording Search
    try:
        offset = (page - 1) * 20
        url = "https://musicbrainz.org/ws/2/recording"
        
        q_parts = []
        if query:
            terms = musicbrainz_search_terms(query)
            if not terms:
                return []
            q_parts.append(terms)
        if genre: 
            q_parts.append(f'tag:"{genre.lower()}"')
        if year: 
            q_parts.append(f'date:{year}')
        if not q_parts: 
            q_parts.append("type:album") # Fallback
        
        params = {
            "query": " AND ".join(q_parts),
            "fmt": "json",
            "limit": 20,
            "offset": offset,
        }
        
        data = fetch_musicbrainz_once(url, params=params)
        require_api_data(isinstance(data, dict) and isinstance(data.get('recordings'), list), 'musicbrainz')
        for rec in data["recordings"]:
            artist = ", ".join([a.get("name", "") for a in rec.get("artist-credit", [])])

            # Try getting Cover Art ID from the first mapped release
            poster_url = None
            releases = rec.get("releases", [])
            if releases and releases[0].get("id"):
                poster_url = f"https://coverartarchive.org/release/{releases[0].get('id')}/front-250"

            results.append({
                "source": "musicbrainz",
                "id": rec.get("id"),
                "title": rec.get("title", "Unknown"),
                "poster_path": poster_url,
                "media_type": "music",
                "overview": artist,
            })
        return results
    except ApiError:
        raise
    except Exception as e:
        raise ApiError('musicbrainz') from e


def youtube_video_id(url):
    """Extract a playable ID from a supported saved YouTube URL."""
    if not isinstance(url, str):
        return None
    url = url.strip()
    try:
        parsed = urlsplit(url)
        if not parsed.netloc and not parsed.scheme:
            parsed = urlsplit(f'https://{url}')
        if parsed.scheme not in ('', 'http', 'https') or parsed.username or parsed.password:
            return None
        host = (parsed.hostname or '').lower().rstrip('.')
    except ValueError:
        return None
    parts = parsed.path.strip('/').split('/')
    video_id = None
    if host in ('youtu.be', 'www.youtu.be') and len(parts) == 1:
        video_id = parts[0]
    elif host in ('youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com',
                  'youtube-nocookie.com', 'www.youtube-nocookie.com'):
        if parts == ['watch']:
            video_id = parse_qs(parsed.query).get('v', [None])[0]
        elif len(parts) == 2 and parts[0] in ('embed', 'v', 'shorts', 'live'):
            video_id = parts[1]
    return video_id if isinstance(video_id, str) and re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id) else None
