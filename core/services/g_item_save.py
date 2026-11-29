"""Write a provider item and its related rows together."""
from django.db import transaction
from django.db.models import F, Q

from core.models import MediaItem, MusicVideo, Screenshot
from core.services.g_api_errors import ApiError
from core.services.g_media_files import current_downloads, media_paths, stored_media_paths
from core.services.g_utils import apply_initial_item_status


def provider_items(media_type, identities):
    """Match a saved provider identity, including IDs from older backups."""
    candidates = MediaItem.objects.filter(media_type=media_type)
    match = Q()
    for provider, identity in identities.items():
        if not identity:
            continue
        key = f'provider_ids__{provider}'
        identity = str(identity)
        same_id = Q(**{key: identity})
        if provider in ('tmdb', 'anilist', 'mal', 'igdb') and identity.isdecimal():
            same_id |= Q(**{key: int(identity)})
        if provider == 'mal' and identities.get('anilist'):
            # Two distinct AniList entries can share a MAL ID. Use MAL here
            # only to find older rows without the authoritative AniList ID.
            same_id &= (Q(provider_ids__anilist__isnull=True)
                        | Q(provider_ids__anilist=None)
                        | Q(provider_ids__anilist=''))
        match |= same_id
    return candidates.filter(match).order_by('pk') if match else candidates.none()


def saved_provider_item(media_type, provider, identity):
    item = provider_items(media_type, {provider: identity}).first()
    if item is None:
        raise MediaItem.DoesNotExist
    return item


def lock_provider_insert():
    # SQLite has one writer. An UPDATE, even of zero rows, acquires its write
    # lock before checking identities so two inserts cannot both see a vacancy.
    MediaItem.objects.filter(pk=-1).update(last_updated=F('last_updated'))


def save_provider_item(data, status, *, screenshots=(), music_videos=()):
    apply_initial_item_status(data, status)
    with transaction.atomic():
        lock_provider_insert()
        if provider_items(data['media_type'], data['provider_ids']).exists():
            raise ApiError(data['source'], 'already_saved')
        item = MediaItem.objects.create(**data)
        Screenshot.objects.bulk_create([
            Screenshot(item=item, url=shot['url'], is_full_url=shot.get('is_full_url', False), position=position)
            for position, shot in enumerate(screenshots, 1)
        ])
        MusicVideo.objects.bulk_create([
            MusicVideo(item=item, url=video['url'], position=video.get('position', position))
            for position, video in enumerate(music_videos, 1)
        ])
        files = current_downloads.get()
        if files is not None:
            files.keep_on_commit(stored_media_paths(item) | media_paths(screenshots))
    return item
