from core.services.g_api_errors import api_errors, provider_for_request
import json
import uuid

from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from core.models import FavoritePerson
from core.services.g_media_files import MediaFileBatch, image_upload_extension, media_paths, remove_replaced_media_files
from core.services.m_people import (
    favorite_person_queryset,
    resolve_person_identity,
    actor_search,
    character_search,
    anilist_staff_search,
    save_favorite_actor_character,
    delete_favorite_person_and_reorder,
)


@ensure_csrf_cookie
@api_errors('anilist')
def character_search_view(request):
    query = request.GET.get("q", "")
    results = character_search(query) if query else []
    return JsonResponse(results, safe=False)


@ensure_csrf_cookie
@api_errors('tmdb')
def actor_search_view(request):
    query = request.GET.get("q", "")
    results = actor_search(query) if query else []
    return JsonResponse(results, safe=False)


@ensure_csrf_cookie
@require_GET
@api_errors('anilist')
def anilist_staff_search_view(request):
    query = request.GET.get('q', '').strip()
    return JsonResponse(anilist_staff_search(query) if query else [], safe=False)


def check_favorite_person_view(request):
    name = request.GET.get("name")
    person_type = request.GET.get("type")

    if 'ids' in request.GET:
        identities = request.GET['ids'].split(',')
        if not person_type or not identities or len(identities) > 500 or any(not value.isascii() or not value.isdecimal() for value in identities):
            return JsonResponse({'error': 'Invalid person IDs.'}, status=400)
        try:
            matches = favorite_person_queryset(person_type, source=request.GET.get('source'), person_ids=identities)
            return JsonResponse({'favorites': list(matches.values_list('person_id', flat=True))})
        except ValueError as error:
            return JsonResponse({'error': str(error)}, status=400)

    if not name or not person_type:
        return JsonResponse({"error": "Missing parameters"}, status=400)

    try:
        is_favorited = favorite_person_queryset(
            person_type, request.GET.get('person_id'), request.GET.get('source'), name,
        ).exists()
    except ValueError as error:
        return JsonResponse({'error': str(error)}, status=400)
    return JsonResponse({"is_favorited": is_favorited})


@ensure_csrf_cookie
@api_errors(provider_for_request)
def toggle_favorite_person_view(request):
    if request.method != "POST":
        return JsonResponse({"error": "POST request required."}, status=400)

    data = json.loads(request.body)
    name = data.get("name")
    image_url = data.get("image_url")
    person_type = data.get("type")
    person_id = data.get("person_id")  # New parameter for ID
    desired_favorite = data.get("favorite")
    if "favorite" in data and not isinstance(desired_favorite, bool):
        return JsonResponse({"error": "Invalid favorite choice."}, status=400)

    # Check if already favorited
    try:
        person_type, source = resolve_person_identity(person_type, person_id, data.get('source'))
    except ValueError as error:
        return JsonResponse({'error': str(error)}, status=400)
    existing = favorite_person_queryset(person_type, person_id, source, name).first()
    if existing:
        if desired_favorite is True:
            return JsonResponse({"status": "added"})
        # Delete favorite and reorder positions
        delete_favorite_person_and_reorder(existing.id)
        return JsonResponse({"status": "removed"})
    else:
        if desired_favorite is False:
            return JsonResponse({"status": "removed"})
        save_favorite_actor_character(name, image_url, person_type, person_id, source=source)
        return JsonResponse({"status": "added"})


def _custom_person_details(request):
    name = request.POST.get('name', '').strip()
    person_type = request.POST.get('person_type')
    if not name or person_type not in ('actor', 'character'):
        raise ValueError('Name and type are required.')
    role = request.POST.get('role') or ('Person' if person_type == 'actor' else 'Character')
    overview = request.POST.get('overview')
    fields = {'name': name, 'role': role}
    if person_type == 'actor':
        fields.update(biography=overview, birthday=request.POST.get('birthday') or None,
                      deathday=request.POST.get('deathday') or None)
    else:
        fields['description'] = overview
    return person_type, fields


def _upload_custom_person_image(files, person_type, identity, upload):
    extension = image_upload_extension(upload)
    return files.save_upload(f'favorites/{person_type}s/{identity}{extension}', upload)


@ensure_csrf_cookie
@require_POST
def create_custom_person(request):
    try:
        person_type, fields = _custom_person_details(request)
        custom_id = f'custom_{uuid.uuid4().hex}'
        with MediaFileBatch() as files:
            upload = request.FILES.get('image')
            image_url = _upload_custom_person_image(files, person_type, custom_id, upload) if upload else None
            with transaction.atomic():
                position = FavoritePerson.objects.filter(type=person_type).count() + 1
                person = FavoritePerson.objects.create(
                    type=person_type, person_id=custom_id, source='custom',
                    position=position, image_url=image_url, **fields,
                )
                files.keep_on_commit(media_paths(image_url))
        return JsonResponse({'success': True, 'person': {'id': person.pk, 'name': person.name}})
    except ValueError as error:
        return JsonResponse({'error': str(error)}, status=400)
    except (OSError, DatabaseError):
        return JsonResponse({'error': 'Could not save this person.'}, status=500)


@ensure_csrf_cookie
@require_POST
def edit_custom_person(request):
    identity = request.POST.get('person_id')
    try:
        if not identity or not identity.startswith('custom_'):
            raise ValueError('Choose a custom person or character.')
        person_type, fields = _custom_person_details(request)
        query = favorite_person_queryset(person_type, identity, 'custom')
        with MediaFileBatch() as files:
            upload = request.FILES.get('image')
            if upload:
                fields['image_url'] = _upload_custom_person_image(files, person_type, uuid.uuid4().hex, upload)
            with transaction.atomic():
                person = query.select_for_update().first()
                if person is None:
                    return JsonResponse({'error': 'Person not found.'}, status=404)
                if not request.POST.get('role') and person.role:
                    fields['role'] = person.role
                previous = media_paths(person.image_url) if upload else set()
                query.filter(pk=person.pk).update(**fields)
                if upload:
                    files.keep_on_commit(media_paths(fields['image_url']))
                    transaction.on_commit(lambda: remove_replaced_media_files(previous), robust=True)
        return JsonResponse({'success': True})
    except ValueError as error:
        return JsonResponse({'error': str(error)}, status=400)
    except (OSError, DatabaseError):
        return JsonResponse({'error': 'Could not save this person.'}, status=500)
