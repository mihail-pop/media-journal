"""Stage the entire screenshot selection before changing a saved gallery."""

from contextlib import contextmanager
import logging
import os
from pathlib import Path
import re
import shutil
from threading import Lock
import time
from uuid import uuid4

from django.conf import settings

from core.services.g_media_files import SCREENSHOT_STAGING


logger = logging.getLogger(__name__)
_upload_expiry = 24 * 60 * 60
_upload_lock = Lock()
_active_uploads = set()


def _staging_root():
    root = Path(settings.MEDIA_ROOT).resolve() / SCREENSHOT_STAGING
    if root.resolve() != root:
        raise OSError('Invalid screenshot staging folder.')
    return root


def _upload_folder(item_id, upload_id):
    if not re.fullmatch(r'[0-9a-f]{32}', upload_id or ''):
        raise ValueError('Invalid screenshot upload.')
    folder = _staging_root() / f'{item_id}-{upload_id}'
    if folder.resolve() != folder:
        raise ValueError('Invalid screenshot upload.')
    return folder


def _cleanup_stale_screenshot_uploads():
    try:
        root = _staging_root()
        if not root.is_dir():
            return
        cutoff = time.time() - _upload_expiry
        for folder in root.iterdir():
            if not re.fullmatch(r'(?:(?:final-)?\d+-|expired-)[0-9a-f]{32}', folder.name):
                continue
            try:
                with _upload_lock:
                    if (folder in _active_uploads or folder.resolve() != folder
                            or not folder.is_dir() or folder.stat().st_mtime >= cutoff):
                        continue
                    # Claim it before releasing the lock, then delete outside
                    # the lock so a large cleanup cannot delay another upload.
                    expired = root / f'expired-{uuid4().hex}'
                    folder.rename(expired)
            except FileNotFoundError:
                continue
            shutil.rmtree(expired, ignore_errors=True)
    except OSError:
        logger.exception('Could not clean up abandoned screenshot uploads.')


def stage_screenshots(item_id, upload_id, offset, uploads):
    if not upload_id:
        if offset:
            raise ValueError('Start with the first screenshot batch.')
        _cleanup_stale_screenshot_uploads()
        upload_id = uuid4().hex
        _upload_folder(item_id, upload_id).mkdir(parents=True)

    folder = _upload_folder(item_id, upload_id)
    if offset < 0:
        raise ValueError('Invalid screenshot batch offset.')
    with _upload_lock:
        if not folder.is_dir():
            raise ValueError('This screenshot upload has expired. Please try again.')
        if folder in _active_uploads:
            raise ValueError('A screenshot batch is already uploading.')
        _active_uploads.add(folder)
    try:
        for index, (file, extension) in enumerate(uploads, offset):
            with (folder / f'{index:08d}{extension}').open('xb') as output:
                for chunk in file.chunks():
                    output.write(chunk)
        os.utime(folder, None)
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    finally:
        with _upload_lock:
            _active_uploads.discard(folder)
    return upload_id


def cancel_screenshot_upload(item_id, upload_id):
    shutil.rmtree(_upload_folder(item_id, upload_id), ignore_errors=True)


@contextmanager
def finish_screenshot_upload(item_id, upload_id, total):
    folder = _upload_folder(item_id, upload_id)
    claimed = folder.with_name(f'final-{folder.name}')
    with _upload_lock:
        if folder in _active_uploads:
            raise ValueError('A screenshot batch is still uploading.')
        if not folder.is_dir() or claimed.exists() or claimed.is_symlink():
            raise ValueError('This screenshot upload is no longer available.')
        folder.rename(claimed)
        _active_uploads.add(claimed)
    try:
        files = sorted(claimed.iterdir())
        if total < 1 or len(files) != total or any(path.is_symlink() or not path.is_file()
                                                   or path.stem != f'{index:08d}' for index, path in enumerate(files)):
            raise ValueError('A screenshot batch is missing. Please try again.')
        yield files
    finally:
        shutil.rmtree(claimed, ignore_errors=True)
        with _upload_lock:
            _active_uploads.discard(claimed)
