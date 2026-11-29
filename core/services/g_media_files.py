"""Track files created by a media operation until its database writes succeed."""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from threading import Lock
from urllib.parse import quote, unquote
from uuid import uuid4
import logging
import os

from django.apps import apps
from django.conf import settings
from django.core.files.storage import default_storage
from django.db import models, transaction
from django.db.models import Q


logger = logging.getLogger(__name__)
current_downloads = ContextVar('refresh_downloads', default=None)
SCREENSHOT_STAGING = '.media-journal-screenshot-uploads'
_backup_media_lock = Lock()
_backup_readers = 0
_deferred_media_removals = set()
STRUCTURAL_IMAGE_FIELDS = ('cast', 'seasons', 'episodes', 'related_titles')
IMAGE_UPLOAD_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.avif', '.bmp')
STORED_MEDIA_FIELDS = {
    'core.mediaitem': ('cover_url', 'banner_url', 'cast', 'seasons', 'episodes', 'related_titles'),
    'core.screenshot': ('url',),
    'core.favoriteperson': ('image_url', 'known_for', 'related_media', 'directed',
                            'produced', 'crew_credits', 'media_appearances', 'voice_actors'),
    'core.collection': ('cover_url',),
    'core.newschannel': ('avatar_url',),
}


def media_field_requested(field):
    batch = current_downloads.get()
    return batch is None or batch.fields is None or field in batch.fields


def image_upload_extension(upload):
    extension = Path(upload.name).suffix.lower()
    if extension not in IMAGE_UPLOAD_EXTENSIONS:
        raise ValueError('Choose a JPG, PNG, WebP, GIF, AVIF or BMP image.')
    return extension


def media_paths(value):
    paths = set()
    if isinstance(value, dict):
        for child in value.values():
            paths.update(media_paths(child))
    elif isinstance(value, (list, tuple)):
        for child in value:
            paths.update(media_paths(child))
    elif isinstance(value, str) and value.startswith(settings.MEDIA_URL):
        root = Path(settings.MEDIA_ROOT).resolve()
        relative = unquote(value[len(settings.MEDIA_URL):].split('?', 1)[0].split('#', 1)[0])
        candidate = (root / relative).resolve()
        if candidate.is_relative_to(root) and candidate != root:
            paths.add(candidate)
    return paths


def stored_media_paths(obj):
    return media_paths([getattr(obj, field) for field in STORED_MEDIA_FIELDS.get(obj._meta.label_lower, ())])


def remove_media_files(paths):
    try:
        root = Path(settings.MEDIA_ROOT).resolve()
    except (OSError, RuntimeError, ValueError):
        logger.warning('Could not access the media directory for cleanup.')
        return
    for path in paths:
        try:
            path = Path(path).resolve()
            if path.is_relative_to(root) and path != root:
                path.unlink(missing_ok=True)
        except (OSError, RuntimeError, ValueError):
            logger.warning('Could not remove an unused media file: %s', path)


@contextmanager
def preserve_backup_media():
    global _backup_readers
    with _backup_media_lock:
        _backup_readers += 1
    try:
        yield
    finally:
        with _backup_media_lock:
            _backup_readers -= 1
            if _backup_readers == 0:
                pending = _deferred_media_removals.copy()
                _deferred_media_removals.clear()
                try:
                    _remove_replaced_media_files(pending)
                except Exception:
                    logger.exception('Could not clean up replaced media after backup.')


def remove_replaced_media_files(paths):
    """Delete previous files after commit, retaining files shared by another record."""
    if not paths:
        return
    with _backup_media_lock:
        if _backup_readers:
            _deferred_media_removals.update(paths)
        else:
            _remove_replaced_media_files(paths)


def _remove_replaced_media_files(paths):
    candidates = set(paths)
    if not candidates:
        return
    root = Path(settings.MEDIA_ROOT).resolve()
    relative = {path: path.relative_to(root).as_posix() for path in candidates if path.is_relative_to(root)}
    candidates.intersection_update(relative)
    for label, fields in STORED_MEDIA_FIELDS.items():
        model = apps.get_model(label)
        pending = list(candidates)
        scalar = [name for name in fields if not isinstance(model._meta.get_field(name), models.JSONField)]
        nested = [name for name in fields if name not in scalar]
        for index in range(0, len(pending), 100):
            urls = {settings.MEDIA_URL + url for path in pending[index:index + 100]
                    for url in (relative[path], quote(relative[path]))}
            query = Q()
            for field in scalar:
                query |= Q(**{f'{field}__in': urls})
                if index == 0:
                    # Check suffixed URLs once per field. media_paths compares
                    # their underlying files against the entire candidate set.
                    query |= Q(**{f'{field}__startswith': settings.MEDIA_URL}) & (
                        Q(**{f'{field}__contains': '?'}) | Q(**{f'{field}__contains': '#'})
                    )
            if query:
                for values in model.objects.filter(query).values_list(*scalar).iterator(chunk_size=100):
                    candidates.difference_update(media_paths(values))
        if nested and candidates:
            rows = model.objects.all()
            if len(candidates) <= 30:
                query = Q()
                for path in candidates:
                    for url in {relative[path], quote(relative[path])}:
                        for field in nested:
                            query |= Q(**{f'{field}__icontains': settings.MEDIA_URL + url})
                rows = rows.filter(query)
            matches = rows.values_list(*nested).iterator(chunk_size=100)
            for values in matches:
                candidates.difference_update(media_paths(values))
        if not candidates:
            return
    remove_media_files(candidates)


class MediaFileBatch:
    def __init__(self, provider=None, *, strict=False, fields=None):
        self.provider = provider
        self.strict = strict
        self.fields = fields
        self.created = set()
        self.retained = set()
        self.downloaded_urls = {}
        self.committed = False
        self.failure = None

    def __enter__(self):
        self.token = current_downloads.set(self)
        return self

    def keep(self, paths):
        self.retained.update(paths)

    def keep_on_commit(self, paths):
        self.keep(paths)
        transaction.on_commit(self.mark_committed)

    def _upload_name(self, name):
        from core.services.g_utils import get_sharded_path

        path = Path(name)
        return get_sharded_path(path.with_stem(f'{path.stem}_{uuid4().hex}').as_posix())

    def save_upload(self, name, file):
        name = self._upload_name(name)
        self.created.update(media_paths(default_storage.url(name)))
        stored_url = default_storage.url(default_storage.save(name, file))
        self.created.update(media_paths(stored_url))
        return stored_url

    def move_upload(self, name, staged):
        name = self._upload_name(name)
        url = default_storage.url(name)
        target = Path(default_storage.path(name))
        target.parent.mkdir(parents=True, exist_ok=True)
        self.created.update(media_paths(url))
        os.replace(staged, target)
        permissions = settings.FILE_UPLOAD_PERMISSIONS
        if permissions is not None:
            target.chmod(permissions)
        return url

    def mark_committed(self):
        # Later cleanup errors must never delete files the database now uses.
        self.committed = True

    def __exit__(self, exc_type, exc_value, traceback):
        current_downloads.reset(self.token)
        retained = self.retained if exc_type is None or self.committed else set()
        remove_media_files(self.created - retained)


class RefreshDownloads(MediaFileBatch):
    def __init__(self, provider, *, fields=None, metadata_only=False):
        super().__init__(provider, strict=True, fields=fields)
        self.metadata_only = metadata_only
