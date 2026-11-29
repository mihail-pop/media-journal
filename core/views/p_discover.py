from collections import defaultdict

from django.http import JsonResponse
from django.views.decorators.http import require_GET
from django.db.models import Q

from core.models import MediaItem

DISCOVER_SOURCES = {
    'movie': ('tmdb',), 'tv': ('tmdb',), 'anime': ('anilist', 'mal'), 'manga': ('anilist', 'mal'),
    'game': ('igdb',), 'book': ('openlib',), 'music': ('musicbrainz',),
}


def add_saved_discover_state(media_type, results):
    sources = DISCOVER_SOURCES.get(media_type, ())
    requested = defaultdict(set)
    for result in results:
        source = result.get('source') or (sources[0] if sources else None)
        if source in sources and result.get('id') is not None:
            requested[source].add(str(result['id']))
        if 'mal' in sources and result.get('mal_id'):
            requested['mal'].add(str(result['mal_id']))

    match = Q()
    for source, ids in requested.items():
        values = list(ids)
        if source in ('tmdb', 'anilist', 'mal', 'igdb'):
            values += [int(value) for value in ids if value.isdecimal()]
        match |= Q(**{f'provider_ids__{source}__in': values})

    saved = defaultdict(set)
    legacy_mal = set()
    if match:
        rows = MediaItem.objects.filter(media_type=media_type).filter(match).values_list('provider_ids', flat=True)
        for ids in rows:
            for source in requested:
                if ids.get(source) is not None:
                    saved[source].add(str(ids[source]))
            if ids.get('mal') and not ids.get('anilist'):
                legacy_mal.add(str(ids['mal']))

    for result in results:
        source = result.get('source') or (sources[0] if sources else None)
        result['in_list'] = (str(result.get('id')) in saved[source]
                             or source == 'anilist' and str(result.get('mal_id')) in legacy_mal)


@require_GET
def check_in_list(request):
    source = request.GET.get("source")
    source_id = request.GET.get("source_id")
    mal_id = request.GET.get("mal_id")
    media_type = request.GET.get('media_type')

    if source not in {source for sources in DISCOVER_SOURCES.values() for source in sources} or not source_id:
        return JsonResponse({"error": "Missing parameters"}, status=400)

    if media_type in DISCOVER_SOURCES and source in DISCOVER_SOURCES[media_type]:
        result = {'source': source, 'id': source_id, 'mal_id': mal_id}
        add_saved_discover_state(media_type, [result])
        return JsonResponse({'in_list': result['in_list']})

    base_query = Q(**{f"provider_ids__{source}": str(source_id)})

    if source in ["anilist", "mal"] and mal_id:
        exists = MediaItem.objects.filter(
            Q(media_type__in=["anime", "manga"]),
            base_query | Q(provider_ids__mal=str(mal_id))
        ).exists()
    else:
        exists = MediaItem.objects.filter(base_query).exists()
        
    return JsonResponse({"in_list": exists})
