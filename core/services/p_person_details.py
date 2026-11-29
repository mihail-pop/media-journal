from pathlib import PurePosixPath
from urllib.parse import urlsplit

from django.db import transaction

from core.models import FavoritePerson
from core.services.g_media_files import MediaFileBatch, media_paths, remove_replaced_media_files
from core.services.g_utils import download_image
from core.services.m_people import fetch_actor_data, fetch_character_data

def refresh_favorite_person(person_id, refresh_mode="data"):
    try:
        person = FavoritePerson.objects.get(id=person_id)
    except FavoritePerson.DoesNotExist:
        return False
    if person.resolved_source == 'custom' or not person.person_id:
        return False

    if person.type == 'actor':
        data = fetch_actor_data(person.person_id, source=person.resolved_source, force_refresh=True)
        fields = ['age', 'biography', 'known_for', 'related_media', 'directed', 'produced', 'crew_credits']
    else:
        data = fetch_character_data(person.person_id, force_refresh=True)
        fields = ['description', 'age', 'media_appearances', 'voice_actors']
    if not data:
        return False

    updates = {field: data.get(field) for field in fields}
    if person.type == 'actor':
        updates['birthday'] = data.get('birthday_raw') or data.get('birthday')
        updates['deathday'] = data.get('deathday_raw') or data.get('deathday')

    with MediaFileBatch() as files:
        fresh_image = data.get('image')
        if refresh_mode == 'all' and fresh_image:
            extension = PurePosixPath(urlsplit(fresh_image).path).suffix.lower()
            if extension not in ('.jpg', '.jpeg', '.png', '.webp', '.gif'):
                extension = '.jpg'
            url = download_image(fresh_image, f'favorites/{person.type}s/person_{person.pk}{extension}')
            if url:
                updates['image_url'] = url

        # A newer manual upload takes precedence over a pending refresh.
        with transaction.atomic():
            query = FavoritePerson.objects.filter(pk=person.pk)
            current = query.select_for_update().first()
            if current is None:
                return False
            if not current.role:
                updates['role'] = data.get('role')
            if current.image_url != person.image_url:
                updates.pop('image_url', None)
            if not query.update(**updates):
                return False
            if 'image_url' in updates:
                previous = media_paths(current.image_url)
                files.keep_on_commit(media_paths(updates['image_url']))
                transaction.on_commit(lambda: remove_replaced_media_files(previous), robust=True)
    return True
