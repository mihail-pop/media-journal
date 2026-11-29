"""Backup snapshots and merge restores, independent of page/refresh logic."""

import hashlib
import json
import math
import ntpath
import os
import re
import shutil
import tempfile
import threading
import time
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone as datetime_timezone
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.serializers import deserialize
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, models, transaction
from django.db.models import Q
from django.utils import timezone

from core.services.g_backup_store import RecordStore, iter_json_records
from core.services.g_item_save import provider_items
from core.services.g_media_files import SCREENSHOT_STAGING, STORED_MEDIA_FIELDS, media_paths


BACKUP_LOCK = threading.Lock()
DATA_FILE = 'backup_data.json'
MANIFEST_FILE = 'backup_manifest.json'
STAGING_PREFIX = '.media-journal-restore-'
CHILD_IDENTITIES = {
    'core.collection': ('date_created', 'title'),
    # Media and people use separate ID spaces; both nullable targets identify a membership.
    'core.collectionitem': ('collection', 'item', 'person'),
    'core.mediapersonlink': ('item', 'person', 'media_role'),
    'core.screenshot': ('item', 'url', 'date_added'),
    'core.musicvideo': ('item', 'url', 'date_added'),
    'core.mediaitemlog': ('item', 'date_added'),
    # Activity records keep their identity even when restore remaps item IDs.
    'core.mediaitemactivity': ('event_id',),
    'core.musicplay': ('event_id',),
    'core.calendarevent': ('item', 'date_added'),
    # Source names, avatars and enabled states can change without making a new source.
    'core.newschannel': ('media_type', 'channel_id'),
}


class BackupCancelled(Exception):
    pass


class BackupJSONEncoder(DjangoJSONEncoder):
    def default(self, value):
        if isinstance(value, datetime):
            # Django's default encoder truncates datetimes to milliseconds.
            encoded = value.isoformat()
            return encoded[:-6] + 'Z' if encoded.endswith('+00:00') else encoded
        return super().default(value)


def _identity_value(value, legacy_datetime_precision):
    if isinstance(value, datetime):
        if legacy_datetime_precision:
            value = value.replace(microsecond=value.microsecond // 1000 * 1000)
        # Equal datetimes need the same disk-index key, including UTC offsets
        # and the fold bit that Python datetime equality otherwise ignores.
        if timezone.is_aware(value):
            value = value.astimezone(datetime_timezone.utc)
        value = value.replace(fold=0)
    return value


def check_cancelled(task):
    if task._cancel_event.is_set():
        raise BackupCancelled()


def _report_progress(task, processed, total, message):
    # Polling reads these values once a second; avoid updating on every small file.
    now = time.monotonic()
    previous = getattr(task, '_last_progress_report', None)
    if previous is None or previous[0] != message or now - previous[1] >= 0.25 or processed == total:
        task.update_progress(processed, total, message)
        task._last_progress_report = (message, now)


def backup_models():
    # Include explicit through tables and future core models automatically.
    return [Group, get_user_model(), *apps.get_app_config('core').get_models()]


def _scan_error(error):
    raise error


def export_archive(task):
    from core.services.g_backup_export import export_archive as stream_export_archive
    return stream_export_archive(task)


def _archive_path(name, root):
    name = name.replace('\\', '/')
    parts = PurePosixPath(name)
    if (not name or name.startswith('/') or ntpath.splitdrive(name)[0]
            or any(part in ('', '.', '..') or ':' in part for part in name.split('/'))
            or parts.parts[0].startswith(STAGING_PREFIX) or parts.parts[0] == SCREENSHOT_STAGING):
        raise ValueError(f'Invalid backup file path: {name}')
    target = root.joinpath(*parts.parts)
    if not target.resolve().is_relative_to(root):
        raise ValueError(f'Backup file points outside the media directory: {name}')
    return parts.as_posix(), target


def _read_records(archive, registry, records, task):
    names = archive.namelist()
    data_file = DATA_FILE if DATA_FILE in names else 'media_items.json'
    if data_file not in names:
        raise ValueError('The archive does not contain backup database data.')

    manifest = None
    expected = None
    if MANIFEST_FILE in names:
        manifest = json.loads(archive.read(MANIFEST_FILE))
        if not isinstance(manifest, dict) or manifest.get('format_version') != 2:
            raise ValueError('Unsupported backup version. Please update Media Journal.')
        expected = manifest.get('models')
        if (not isinstance(expected, dict)
                or any(not isinstance(name, str) or type(count) is not int or count < 0
                       for name, count in expected.items())):
            raise ValueError('Invalid backup model counts.')
    total = sum(expected.values()) if expected is not None else None
    counts = Counter()
    _report_progress(task, 0, total or 1, 'Validating database data')
    with archive.open(data_file) as source:
        for record in iter_json_records(source, check_cancelled=lambda: check_cancelled(task)):
            check_cancelled(task)
            if (not isinstance(record, dict) or not isinstance(record.get('model'), str)
                    or record['model'] not in registry):
                raise ValueError('The backup contains an unsupported database model.')
            if not isinstance(record.get('fields'), dict) or record.get('pk') is None:
                raise ValueError('The backup contains an invalid database record.')
            # Canonicalize IDs before duplicate detection (e.g. 1 and "01").
            try:
                primary_key = registry[record['model']]._meta.pk.to_python(record['pk'])
            except Exception as error:
                raise ValueError('The backup contains an invalid database ID.') from error
            record['pk'] = primary_key if isinstance(primary_key, (int, str)) else str(primary_key)

            fields = record['fields']
            if record['model'] == 'core.mediaitem' and 'source_id' in fields:
                source_id = fields.pop('source_id')
                fields.setdefault('provider_ids', {})[fields['source']] = str(source_id)
            if record['model'] == 'core.favoriteperson':
                fields.setdefault('source', 'custom' if str(fields.get('person_id', '')).startswith('custom_')
                                  else 'anilist' if fields.get('type') == 'character' else 'tmdb')
            records.add(record)
            counts[record['model']] += 1
            processed = len(records)
            if total is not None:
                _report_progress(task, processed, max(1, total), 'Validating database data')
            elif processed % 500 == 0:
                task.details = f'{processed:,} records checked'

    if expected is not None and (
            any(counts[name] != count for name, count in expected.items()) or set(counts) - set(expected)):
        raise ValueError('The backup record counts do not match its manifest.')
    _report_progress(task, len(records), max(1, len(records)), 'Validating database data')
    return records, manifest, data_file


def _restore_order(registry):
    ordered = []
    remaining = set(registry.values())
    while remaining:
        ready = []
        for model in remaining:
            dependencies = {
                field.remote_field.model for field in model._meta.fields + model._meta.many_to_many
                if field.is_relation and field.remote_field.model != model
            }
            if not dependencies.intersection(remaining):
                ready.append(model)
        if not ready:
            raise ValueError('Cannot restore models with circular dependencies.')
        ordered.extend(sorted(ready, key=lambda model: model._meta.label_lower))
        remaining.difference_update(ready)
    return ordered


def _match_object(obj, fields, records, legacy_datetime_precision):
    model = type(obj)
    query = model.objects.all()

    def first(candidates):
        return next((row for row in candidates.order_by('pk').iterator(chunk_size=100) if not records.is_used(model._meta.label_lower, row.pk)), None)

    name = model._meta.label_lower
    if model == get_user_model():
        return first(query.filter(**{model.USERNAME_FIELD: getattr(obj, model.USERNAME_FIELD)}))
    if model == Group or name in ('core.apikey', 'core.navitem'):
        return first(query.filter(name=obj.name))
    if name == 'core.appsettings':
        return first(query)
    if name == 'core.mediaitem':
        identities = _provider_identities(obj.provider_ids)
        if identities:
            if obj.source in identities:
                direct = first(provider_items(obj.media_type, {obj.source: identities[obj.source]}).filter(source=obj.source))
                if direct is not None:
                    return direct
            match = None
            for row in provider_items(obj.media_type, identities).iterator(chunk_size=100):
                if records.is_used(name, row.pk):
                    continue
                if match is not None:
                    raise ValueError(f'More than one saved item matches the provider IDs for "{obj.title}". Review those entries before restoring.')
                match = row
            return match
        query = query.filter(source=obj.source, media_type=obj.media_type, title=obj.title)
        if legacy_datetime_precision:
            start = _identity_value(obj.date_added, True)
            return first(query.filter(date_added__gte=start, date_added__lt=start + timedelta(milliseconds=1)))
        return first(query.filter(date_added=obj.date_added))
    if name == 'core.favoriteperson':
        source = obj.resolved_source
        legacy = 'anilist' if obj.type == 'character' else 'tmdb'
        sources = Q(source=source)
        if source == legacy:
            sources |= Q(source='') & ~Q(person_id__startswith='custom_')
        elif source == 'custom':
            sources |= Q(source='', person_id__startswith='custom_')
        query = query.filter(sources, type=obj.type)
        return first(query.filter(person_id=obj.person_id)) if obj.person_id else first(query.filter(name=obj.name))

    keys = CHILD_IDENTITIES.get(name, tuple(fields))
    lookup = {}
    for key in keys:
        if key in fields:
            field = model._meta.get_field(key)
            lookup[field.attname] = getattr(obj, field.attname)
    if not lookup:
        return None
    if name in CHILD_IDENTITIES:
        # Snapshot existing identities once, on disk. Newly restored rows must
        # not become candidates for a second distinct backup record.
        keys = tuple(lookup)
        rows = (
            (row[0], *(_identity_value(value, legacy_datetime_precision) for value in row[1:]))
            for row in query.order_by('pk').values_list('pk', *keys).iterator(chunk_size=500)
        )
        records.ensure_candidates(name, keys, rows)
        identity = tuple(_identity_value(value, legacy_datetime_precision) for value in lookup.values())
        pk = records.pop_candidate(name, keys, identity)
        return query.get(pk=pk) if pk is not None else None
    return first(query.filter(**lookup))


def _provider_identities(ids):
    if not isinstance(ids, dict):
        raise ValueError('Provider IDs must be an object.')
    return {name: str(value) for name, value in ids.items()
            if re.fullmatch(r'[a-z][a-z0-9_]*', name) and '__' not in name
            and type(value) in (str, int) and value}


def _merge_provider_identifiers(incoming, existing):
    old = _provider_identities(existing.provider_ids)
    new = _provider_identities(incoming.provider_ids)
    if any(old[name] != new[name] for name in old.keys() & new.keys()):
        raise ValueError(f'Conflicting provider IDs for "{incoming.title}". Review the saved entry before restoring.')
    incoming.provider_ids = {**existing.provider_ids, **incoming.provider_ids}
    for name in old.keys() - new.keys():
        incoming.provider_ids[name] = existing.provider_ids[name]
    if {incoming.source, existing.source} <= {'mal', 'anilist'} and (old.get('anilist') or new.get('anilist')):
        incoming.source = 'anilist'
    elif existing.source in old:
        # In a merge, keep the provider the installation already uses. Both
        # identifiers remain available for a future provider change.
        incoming.source = existing.source


def _image_entry_key(entry):
    if not isinstance(entry, dict):
        return None
    identity = tuple((field, str(entry[field])) for field in (
        'id', 'tmdb_id', 'anilist_id', 'mal_id', 'season_number', 'episode_number',
    ) if entry.get(field) is not None)
    return (str(entry.get('media_type', '')), identity) if identity else None


class RestoreImages:
    def __init__(self, files):
        self.planned = {os.path.normcase(relative) for _, relative, _, _ in files}
        self.missing = set()

    def check(self, url, *, report=True):
        if not isinstance(url, str) or not url.startswith(settings.MEDIA_URL):
            return True
        path = unquote(url[len(settings.MEDIA_URL):].split('?', 1)[0].split('#', 1)[0])
        if os.path.normcase(path) in self.planned or any(file.is_file() for file in media_paths(url)):
            return True
        if report:
            self.missing.add(url.split('?', 1)[0].split('#', 1)[0])
        return False

    def repair(self, value, previous):
        if isinstance(value, dict):
            if not isinstance(previous, dict):
                previous = {'items': previous} if isinstance(previous, list) else {}
            return {key: self.repair(child, previous.get(key)) for key, child in value.items()}
        if isinstance(value, list):
            if isinstance(previous, dict):
                previous = previous.get('items')
            old_entries = {_image_entry_key(entry): entry
                           for entry in previous if _image_entry_key(entry) is not None} if isinstance(previous, list) else {}
            return [self.repair(entry, old_entries.get(_image_entry_key(entry))) for entry in value]
        if self.check(value):
            return value
        return previous if isinstance(previous, str) and self.check(previous, report=False) else ''


def _music_play_restore_values(obj, existing, fields):
    """Merge cumulative listening observations without undoing newer progress."""
    duration = fields.get('listened_seconds')
    qualified = fields.get('qualified', True)  # Old backups contain qualified plays only.
    if duration is not None and (
            type(duration) not in (int, float) or not 0 <= duration <= 2147483647
            or not math.isfinite(duration)):
        raise ValueError('Invalid music listening duration.')
    if type(qualified) is not bool:
        raise ValueError('Invalid music play qualification.')
    if not qualified and duration is None:
        raise ValueError('A short music listen must include its listening duration.')
    played_at = obj.played_at
    if existing is not None:
        if existing.item_id != obj.item_id or existing.video_id != obj.video_id:
            raise ValueError('Music play identifier belongs to a different item or video.')
        durations = [value for value in (existing.listened_seconds, duration) if value is not None]
        duration = max(durations) if durations else None
        # Qualification moves the date from the short listen's start to the
        # qualifying play. Stale/unqualified backups must not move it back.
        if existing.qualified or not qualified:
            played_at = existing.played_at
        qualified = existing.qualified or qualified
    return {'listened_seconds': duration, 'qualified': qualified, 'played_at': played_at}


def _restore_database(records, registry, task, total, images, legacy_datetime_precision=False):
    processed = 0
    _report_progress(task, 0, total, 'Restoring database')
    for model in _restore_order(registry):
        label = model._meta.label_lower
        for record in records.iter_model(label):
            check_cancelled(task)
            old_id = record['pk']
            try:
                # Deserialize by model phase, so auth natural keys can resolve.
                restored = next(deserialize('python', [record]))
                obj = restored.object
                old_id = obj.pk
                for field in model._meta.fields:
                    if not field.is_relation or field.name not in record['fields']:
                        continue
                    related_id = getattr(obj, field.attname)
                    if related_id is None:
                        continue
                    try:
                        parent_id = records.get_mapping(field.remote_field.model._meta.label_lower, related_id)
                    except KeyError as error:
                        raise ValueError(f'Missing backup parent for {field.name}: {related_id}') from error
                    setattr(obj, field.attname, parent_id)

                existing = _match_object(obj, record['fields'], records, legacy_datetime_precision)
                if label == 'core.mediaitem' and existing is not None:
                    _merge_provider_identifiers(obj, existing)
                if label == 'core.screenshot' and not images.check(obj.url):
                    # A screenshot has no displayable entry without its image.
                    # Leave any existing record alone and report the skipped file.
                    processed += 1
                    _report_progress(task, processed, total, 'Restoring database')
                    continue
                for name in STORED_MEDIA_FIELDS.get(label, ()):
                    if name in record['fields']:
                        setattr(obj, name, images.repair(getattr(obj, name), getattr(existing, name, None)))
                music_values = _music_play_restore_values(obj, existing, record['fields']) if label == 'core.musicplay' else None
                target = existing or obj
                if existing:
                    # Old backups must not reset settings/fields they never contained.
                    for field in model._meta.fields:
                        if not field.primary_key and field.name in record['fields']:
                            value = getattr(obj, field.attname)
                            current = getattr(target, field.attname)
                            if (legacy_datetime_precision and isinstance(value, datetime)
                                    and isinstance(current, datetime)
                                    and _identity_value(value, True) == _identity_value(current, True)):
                                value = current
                            setattr(target, field.attname, value)
                else:
                    target.pk = None  # Never overwrite an unrelated row with a backup ID.
                    for field in model._meta.fields:
                        if (getattr(field, 'auto_now', False) or getattr(field, 'auto_now_add', False)) and getattr(target, field.attname) is None:
                            setattr(target, field.attname, timezone.now())
                if music_values is not None:
                    for name, value in music_values.items():
                        setattr(target, name, value)
                # raw=True preserves auto_now/auto_now_add values from the backup.
                models.Model.save_base(target, raw=True, force_insert=existing is None)
                records.set_mapping(label, old_id, target.pk)
                records.mark_used(label, target.pk)
                for field_name, values in (restored.m2m_data or {}).items():
                    raw_values = record['fields'][field_name]
                    if raw_values and not isinstance(raw_values[0], (list, tuple)):
                        related_model = model._meta.get_field(field_name).remote_field.model
                        # Legacy numeric auth relationships need backed-up parents too.
                        values = [records.get_mapping(related_model._meta.label_lower, value) for value in values]
                    getattr(target, field_name).set(values)
            except BackupCancelled:
                raise
            except Exception as error:
                raise ValueError(f'Cannot restore {label} record {old_id}: {error}') from error
            processed += 1
            _report_progress(task, processed, total, 'Restoring database')
    return processed


def _same_file(first, second, task):
    # Do not use a stat/mtime cache: restored files can share metadata but differ.
    if first.stat().st_size != second.stat().st_size:
        return False
    with first.open('rb') as left, second.open('rb') as right:
        while True:
            check_cancelled(task)
            chunk = left.read(1024 * 1024)
            if chunk != right.read(1024 * 1024):
                return False
            if not chunk:
                return True


def _file_revision(path):
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def _plan_files(files, records, root, task):
    """Keep existing images when a merging backup contains a different file at the same path."""
    planned = []
    replacements = {}
    _report_progress(task, 0, len(files), 'Checking existing files')
    for index, (incoming, relative, target) in enumerate(files, 1):
        check_cancelled(task)
        revision = _file_revision(target)
        if revision is not None:
            if not target.is_file():
                raise ValueError(f'A directory blocks restored file: {relative}')
            if not _same_file(incoming, target, task):
                digest = hashlib.sha256()
                with incoming.open('rb') as source:
                    while chunk := source.read(1024 * 1024):
                        check_cancelled(task)
                        digest.update(chunk)
                original = PurePosixPath(relative)
                renamed = original.with_name(f'{original.stem}_restored_{digest.hexdigest()[:16]}{original.suffix}')
                relative, target = _archive_path(renamed.as_posix(), root)
                revision = _file_revision(target)
                if revision is not None and (not target.is_file() or not _same_file(incoming, target, task)):
                    raise ValueError(f'Conflicting restored filename: {relative}')
                old = original.as_posix()
                replacements[old] = relative
                prefix = settings.MEDIA_URL.rstrip('/') + '/'
                replacements[prefix + old] = prefix + relative
                replacements[prefix + quote(old, safe='/')] = prefix + quote(relative, safe='/')
        planned.append((incoming, relative, target, revision))
        _report_progress(task, index, len(files), 'Checking existing files')

    # Also rewrite local image URLs embedded in notes/descriptions, not just URL fields.
    local_url = re.compile(re.escape(settings.MEDIA_URL.rstrip('/') + '/') + r'''[^\s"'<>\)\?#]+''')

    def rewrite(value):
        if isinstance(value, dict):
            return {key: rewrite(child) for key, child in value.items()}
        if isinstance(value, list):
            return [rewrite(child) for child in value]
        if isinstance(value, str):
            if value in replacements:
                return replacements[value]
            return local_url.sub(lambda match: replacements.get(match[0], match[0]), value)
        return value

    if replacements:
        _report_progress(task, 0, len(records), 'Updating file references')
        updated = 0

        def rewrite_record(record):
            nonlocal updated
            record['fields'] = rewrite(record['fields'])
            updated += 1
            _report_progress(task, updated, len(records), 'Updating file references')
            return record

        records.transform(rewrite_record)
    return planned


def restore_archive(task):
    root = Path(settings.MEDIA_ROOT).resolve()
    root.mkdir(parents=True, exist_ok=True)
    registry = {model._meta.label_lower: model for model in backup_models()}
    task.message = 'Validating backup and preparing files'
    # Staging on the media volume permits atomic moves, including Docker mounts.
    stage = Path(tempfile.mkdtemp(prefix=STAGING_PREFIX, dir=root))
    installed = []
    keep_recovery_files = False
    records = None
    try:
        records = RecordStore(stage, check_cancelled=lambda: check_cancelled(task))
        with zipfile.ZipFile(task.upload_path) as archive:
            records, manifest, data_file = _read_records(archive, registry, records, task)
            files = []
            seen = set()
            file_count = sum(
                not info.is_dir() and info.filename.replace('\\', '/') not in (data_file, MANIFEST_FILE)
                for info in archive.infolist()
            )
            _report_progress(task, 0, file_count, 'Preparing files')
            for info in archive.infolist():
                check_cancelled(task)
                if info.is_dir():
                    continue
                relative, target = _archive_path(info.filename, root)
                key = os.path.normcase(relative)
                if key in seen:
                    raise ValueError(f'Duplicate backup filename: {relative}')
                seen.add(key)
                if relative in (data_file, MANIFEST_FILE):
                    continue
                incoming = stage / 'incoming' / relative
                incoming.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, incoming.open('wb') as destination:
                    while chunk := source.read(1024 * 1024):
                        check_cancelled(task)
                        destination.write(chunk)
                files.append((incoming, relative, target))
                _report_progress(task, len(files), file_count, 'Preparing files')
            expected_files = manifest.get('file_count') if manifest else file_count
            if type(expected_files) is not int or expected_files < len(files):
                raise ValueError('The backup file count does not match its manifest.')
            file_shortfall = expected_files - len(files)

        files = _plan_files(files, records, root, task)
        images = RestoreImages(files)
        total = max(1, len(records) + len(files))
        try:
            with transaction.atomic():
                legacy_precision = not manifest or manifest.get('datetime_precision') != 'microseconds'
                processed = _restore_database(records, registry, task, total, images, legacy_precision)
                connection.check_constraints(table_names=[model._meta.db_table for model in registry.values()])
                _report_progress(task, processed, total, 'Restoring media files')
                for incoming, relative, target, checked_revision in files:
                    check_cancelled(task)
                    # Recheck after staging in case a path now resolves elsewhere.
                    _archive_path(relative, root)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    revision = _file_revision(target)
                    if revision is not None:
                        if revision != checked_revision and (not target.is_file() or not _same_file(incoming, target, task)):
                            raise ValueError(f'Media file changed during restore: {relative}. Please retry.')
                    else:
                        installed.append(target)
                        os.replace(incoming, target)
                    processed += 1
                    _report_progress(task, processed, total, 'Restoring media files')
                check_cancelled(task)
            return {'missing_images': len(images.missing), 'missing_examples': sorted(images.missing)[:8],
                    'file_shortfall': file_shortfall}
        except Exception:
            # Existing files were never overwritten. Remove newly installed files
            # when database writes, file installation, cancellation or commit fail.
            recovery_errors = []
            for target in reversed(installed):
                try:
                    target.unlink(missing_ok=True)
                except OSError as error:
                    recovery_errors.append(str(error))
            if recovery_errors:
                keep_recovery_files = True
                raise RuntimeError(f'File rollback needs attention. Recovery files are kept in {stage}. '
                                   + '; '.join(recovery_errors))
            raise
    finally:
        try:
            if records is not None:
                records.close()
        finally:
            if not keep_recovery_files:
                shutil.rmtree(stage, ignore_errors=True)
