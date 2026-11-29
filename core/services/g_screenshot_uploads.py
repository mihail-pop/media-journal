"""Stage the entire screenshot selection before changing a saved gallery."""

from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import time
from uuid import uuid4

from django.conf import settings

from core.services.g_media_files import SCREENSHOT_STAGING


def _staging_root():
    root = Path(settings.MEDIA_ROOT).resolve() / SCREENSHOT_STAGING
    if root.is_symlink():
        raise OSError('Invalid screenshot staging folder.')
    return root


def _upload_folder(item_id, upload_id):
    if not re.fullmatch(r'[0-9a-f]{32}', upload_id or ''):
        raise ValueError('Invalid screenshot upload.')
    folder = _staging_root() / f'{item_id}-{upload_id}'
    if folder.is_symlink():
        raise ValueError('Invalid screenshot upload.')
    return folder


def stage_screenshots(item_id, upload_id, offset, uploads):
    if not upload_id:
        if offset:
            raise ValueError('Start with the first screenshot batch.')
        root = _staging_root()
        root.mkdir(parents=True, exist_ok=True)
        cutoff = time.time() - 86400
        for candidate in root.iterdir():
            try:
                if (re.fullmatch(r'(?:final-)?\d+-[0-9a-f]{32}', candidate.name) and not candidate.is_symlink()
                        and candidate.is_dir() and candidate.stat().st_mtime < cutoff):
                    shutil.rmtree(candidate, ignore_errors=True)
            except FileNotFoundError:
                continue
        upload_id = uuid4().hex
        _upload_folder(item_id, upload_id).mkdir()

    folder = _upload_folder(item_id, upload_id)
    if not folder.is_dir():
        raise ValueError('This screenshot upload has expired. Please try again.')
    if offset < 0:
        raise ValueError('Invalid screenshot batch offset.')
    try:
        for index, (file, extension) in enumerate(uploads, offset):
            with (folder / f'{index:08d}{extension}').open('xb') as output:
                for chunk in file.chunks():
                    output.write(chunk)
        os.utime(folder, None)
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return upload_id


def cancel_screenshot_upload(item_id, upload_id):
    shutil.rmtree(_upload_folder(item_id, upload_id), ignore_errors=True)


@contextmanager
def finish_screenshot_upload(item_id, upload_id, total):
    folder = _upload_folder(item_id, upload_id)
    claimed = folder.with_name(f'final-{folder.name}')
    if not folder.is_dir() or claimed.exists() or claimed.is_symlink():
        raise ValueError('This screenshot upload is no longer available.')
    folder.rename(claimed)
    try:
        files = sorted(claimed.iterdir())
        if total < 1 or len(files) != total or any(path.is_symlink() or not path.is_file()
                                                   or path.stem != f'{index:08d}' for index, path in enumerate(files)):
            raise ValueError('A screenshot batch is missing. Please try again.')
        yield files
    finally:
        shutil.rmtree(claimed, ignore_errors=True)
