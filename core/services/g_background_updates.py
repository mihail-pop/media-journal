"""Apply background metadata without saving an old copy of a whole item."""

from django.db.models import Q

from core.models import MediaItem
from core.services.g_media_files import current_downloads, media_paths


PROVIDER_PAUSE_ERRORS = {'unavailable', 'rate_limited'}


def update_background_metadata(item, **changes):
    """Update an existing row only if its relevant metadata is still unchanged.

    Keep the supplied item unmodified: it is the snapshot from before the API
    call. Personal edits are preserved because only the supplied fields are
    written. A conditional UPDATE cannot recreate a deleted item.
    """
    if item.pk is None:
        return False

    guard_fields = {'source', 'provider_ids', 'media_type', 'last_updated'}
    guard_fields.update(changes.keys() - {'last_updated', 'notification'})
    condition = Q(pk=item.pk)
    for field in guard_fields:
        value = getattr(item, field)
        match = Q(**{field: value})
        if value is None:
            # Nullable JSON fields can contain SQL NULL or JSON null.
            match |= Q(**{f'{field}__isnull': True})
        condition &= match

    saved = bool(MediaItem.objects.filter(condition).update(**changes))
    files = current_downloads.get()
    if saved and files is not None:
        files.keep_on_commit(media_paths(changes))
    return saved
