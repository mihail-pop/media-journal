import os
import hashlib
import unicodedata
from pathlib import Path

import requests
from django.conf import settings

from core.models import AppSettings, NavItem


def adult_content_allowed():
    """Only external search/discovery callers use this preference, never ID lookups."""
    enabled = AppSettings.objects.values_list('allow_adult_content', flat=True).first()
    return enabled if enabled is not None else True


def apply_initial_item_status(item_data, status):
    """Set initial progress before creation, without recording it as new activity."""
    item_data['status'] = status
    if status == 'completed' and item_data['media_type'] not in ('movie', 'music'):
        for progress, total in (('progress_main', 'total_main'), ('progress_secondary', 'total_secondary')):
            if item_data.get(total) is not None:
                item_data[progress] = item_data[total]


def normalize_search_text(text):
    """
    Normalizes text for robust foreign-language searching.
    1. Casefolds the string (stronger than lower(), handles foreign cases like German ß).
    2. Decomposes characters (NFD) to separate base letters from accents.
    3. Drops combining diacritical marks (Mn) to remove the accents safely.
    """
    if not text:
        return ""
    text = str(text).casefold()
    text = unicodedata.normalize('NFD', text)
    return ''.join(c for c in text if unicodedata.category(c) != 'Mn')

def get_sharded_path(original_path):
    """
    Takes 'posters/tmdb_123.jpg'
    Returns 'posters/e4/tmdb_123.jpg'
    """
    directory, filename = os.path.split(original_path)
    hash_str = hashlib.md5(filename.encode('utf-8')).hexdigest()
    shard_folder = hash_str[:2]  # 256 possible folders
    
    # If the parent folder is ALREADY named the hash, do nothing!
    if os.path.basename(directory) == shard_folder:
        return original_path.replace('\\', '/')

    # Combine back and force forward slashes for URLs
    return os.path.join(directory, shard_folder, filename).replace('\\', '/')


def download_image(url, relative_path, *, timeout=10):
    from stat import S_IMODE
    from uuid import uuid4
    from core.services.g_api_errors import as_api_error
    from core.services.g_media_files import STRUCTURAL_IMAGE_FIELDS, current_downloads, media_field_requested, remove_media_files
    
    batch = current_downloads.get()
    if batch is not None:
        path = Path(relative_path)
        image_field = {
            'posters': 'cover_url', 'banners': 'banner_url', 'cast': 'cast',
            'seasons': 'seasons', 'episodes': 'episodes', 'related': 'related_titles',
            'screenshots': 'screenshots',
        }.get(path.parts[0])
        if not media_field_requested(image_field):
            return ""
        if getattr(batch, 'metadata_only', False) and image_field in STRUCTURAL_IMAGE_FIELDS:
            return url
        if url in batch.downloaded_urls:
            return batch.downloaded_urls[url]
        relative_path = path.with_stem(f'{path.stem}_{uuid4().hex}').as_posix()
    temporary_path = None
    try:
        sharded_relative_path = get_sharded_path(relative_path)
        root = Path(settings.MEDIA_ROOT).resolve()
        local_path = (root / sharded_relative_path).resolve()
        if not local_path.is_relative_to(root) or local_path == root:
            raise ValueError('Invalid media path.')
        local_path.parent.mkdir(parents=True, exist_ok=True)
        response = requests.get(url, timeout=timeout)
        response.raise_for_status()
        if not response.content or response.headers.get('Content-Type', '').split(';')[0] in ('text/html', 'application/json'):
            raise ValueError('Invalid image response.')
        existed = local_path.exists()
        permissions = S_IMODE(local_path.stat().st_mode) if existed else settings.FILE_UPLOAD_PERMISSIONS
        temporary_path = local_path.parent / f'.{uuid4().hex}.tmp'
        # Unlike NamedTemporaryFile, normal creation respects the process umask.
        with temporary_path.open('xb') as output:
            output.write(response.content)
        if permissions is not None:
            os.chmod(temporary_path, permissions)
        os.replace(temporary_path, local_path)
        temporary_path = None
        stored_url = settings.MEDIA_URL + sharded_relative_path
        if batch is not None:
            if not existed:
                batch.created.add(local_path)
            batch.downloaded_urls[url] = stored_url
        return stored_url
    except Exception as e:
        if batch is not None and batch.strict:
            batch.failure = as_api_error(e, batch.provider)
            if batch.failure.code == 'not_found':
                from core.services.g_api_errors import ApiError
                batch.failure = ApiError(batch.provider)
            raise batch.failure from e
        print("Image download failed:", e)
    finally:
        if temporary_path is not None:
            remove_media_files({temporary_path})
    return ""


def rating_to_display(rating_value: int | None, rating_mode: str) -> int | None:
    """
    Convert internal rating (1-100) to display rating according to rating_mode.
    Returns None if no rating.
    """
    if rating_value is None:
        return None

    if rating_mode == "faces":
        # The same boundaries as in m_lists.js
        if rating_value <= 33:
            return 1
        elif rating_value <= 66:
            return 50
        else:
            return 100

    elif rating_mode == "stars_5":
        # Always divide by 20. int(val + 0.5) perfectly mimics JS Math.round()
        result = int((rating_value / 20) + 0.5)
        # Prevent 0 stars if they gave a low 1-100 rating (like 3)
        if rating_value > 0 and result < 1:
            return 1
        return result

    elif rating_mode == "scale_10":
        # Always divide by 10. 
        result = int((rating_value / 10) + 0.5)
        # Prevent 0 if they gave a low 1-100 rating (like 3)
        if rating_value > 0 and result < 1:
            return 1
        return result

    elif rating_mode == "scale_100":
        # Use value directly (1-100)
        return rating_value

    return None


def display_to_rating(display_value: int | None, rating_mode: str) -> int | None:
    """
    Convert display rating back to internal 1-100 rating to save.
    Returns None if no rating.
    """
    if display_value is None:
        return None

    if rating_mode == "faces":
        if display_value <= 1:
            return 1
        elif display_value <= 50:
            return 50
        else:
            return 100

    elif rating_mode == "stars_5":
        return display_value * 20

    elif rating_mode == "scale_10":
        return display_value * 10

    elif rating_mode == "scale_100":
        return display_value

    return None


def submitted_rating_mode(value, fallback):
    if value is None:
        return fallback
    if value not in ('faces', 'stars_5', 'scale_10', 'scale_100'):
        raise ValueError('Choose a valid scoring scale.')
    return value


def rating_from_edit(display_value, rating_mode, current_rating):
    """Preserve the stored score when an edit submits its unchanged display value."""
    value = None if display_value in (None, '', 'null') else int(display_value)
    if value == rating_to_display(current_rating, rating_mode):
        return current_rating
    return display_to_rating(value, rating_mode)


def get_ordered_types():
    nav_items = NavItem.objects.all().order_by("position")
    
    mapping = {
        'movies': {'data_type': 'movie', 'label': 'Movies'},
        'tvshows': {'data_type': 'tv', 'label': 'TV Shows'},
        'anime': {'data_type': 'anime', 'label': 'Anime'},
        'games': {'data_type': 'game', 'label': 'Games'},
        'manga': {'data_type': 'manga', 'label': 'Manga'},
        'books': {'data_type': 'book', 'label': 'Books'},
        'music': {'data_type': 'music', 'label': 'Music'},
    }
    
    ordered = []
    for item in nav_items:
        if item.name in mapping:
            ordered.append(mapping[item.name])
            
    # Add any missing types just in case they were not in NavItems
    for name, data in mapping.items():
        if data not in ordered:
            ordered.append(data)
            
    return ordered
