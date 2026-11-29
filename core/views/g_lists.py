"""Look up release statuses for the explicit Planned list action."""
from functools import wraps
from threading import Lock
import time

from django.http import JsonResponse
from django.views.decorators.http import require_GET

from core.models import APIKey, MediaItem
from core.services.g_api_errors import ApiClient, ApiError, api_errors, require_api_data
from core.services.m_games import get_igdb_token


_STATUS_CHECK_LOCKS = {provider: Lock() for provider in ('tmdb', 'anilist', 'igdb')}
_STATUS_TIMEOUT = (5, 10)


def planned_status_check(provider):
    def decorate(view):
        @require_GET
        @api_errors(provider)
        @wraps(view)
        def wrapped(request):
            lock = _STATUS_CHECK_LOCKS[provider]
            if not lock.acquire(blocking=False):
                return JsonResponse({'error': 'A release status check is already running.'}, status=409)
            try:
                return view(request)
            finally:
                lock.release()
        return wrapped
    return decorate


def _check_tmdb_statuses(media_type):
    api_key = APIKey.objects.get(name='tmdb').key_1
    if not api_key:
        raise ApiError('tmdb', 'missing_key')
    items = MediaItem.objects.filter(media_type=media_type, source='tmdb', status='planned').only('provider_ids', 'source')
    identities = list(dict.fromkeys(str(item.source_id) for item in items if str(item.source_id).isdigit()))
    statuses = {}
    client = ApiClient('tmdb')
    for index, identity in enumerate(identities):
        if index:
            time.sleep(60 if index % 300 == 0 else 0.025)
        try:
            data = client.get(
                f'https://api.themoviedb.org/3/{media_type}/{identity}',
                params={'api_key': api_key}, timeout=_STATUS_TIMEOUT,
            ).json()
        except ApiError as error:
            if error.code != 'not_found':
                raise
            statuses[identity] = 'Unknown'
            continue
        require_api_data(isinstance(data, dict), 'tmdb')
        status = data.get('status') or 'Unknown'
        if media_type == 'tv' and status == 'Returning Series':
            status = 'Returning with upcoming episode' if data.get('next_episode_to_air') else 'Ended'
        statuses[identity] = status
    return JsonResponse(statuses)


@planned_status_check('tmdb')
def check_planned_movie_statuses(request):
    return _check_tmdb_statuses('movie')


@planned_status_check('tmdb')
def check_planned_tvseries_statuses(request):
    return _check_tmdb_statuses('tv')


@planned_status_check('anilist')
def check_planned_anime_manga_statuses(request):
    media_type = request.GET.get('media_type')
    if media_type not in ('anime', 'manga'):
        return JsonResponse({'error': 'Choose anime or manga.'}, status=400)

    items = MediaItem.objects.filter(media_type=media_type, status='planned').only('provider_ids', 'source')
    identities = {}
    for item in items:
        anilist_id = str(item.provider_ids.get('anilist') or '')
        mal_id = str(item.provider_ids.get('mal') or '')
        if anilist_id.isdigit():
            identities[item.source_id] = f'id: {anilist_id}'
        elif mal_id.isdigit():
            identities[item.source_id] = f'idMal: {mal_id}'

    statuses = {}
    client = ApiClient('anilist')
    status_labels = {'FINISHED': 'Finished', 'RELEASING': 'Releasing', 'NOT_YET_RELEASED': 'Not yet released'}
    identities = list(identities.items())
    for offset in range(0, len(identities), 25):
        if offset:
            time.sleep(60 if (offset // 25 + 1) % 12 == 0 else 0.1)
        batch = identities[offset:offset + 25]
        fields = ' '.join(f'i{i}: Media({parameter}, type: {media_type.upper()}) {{ status }}'
                          for i, (_, parameter) in enumerate(batch))
        try:
            data = client.post('https://graphql.anilist.co', json={'query': f'query {{ {fields} }}'},
                               timeout=_STATUS_TIMEOUT).json().get('data')
        except ApiError as error:
            if error.code != 'not_found':
                raise
            statuses.update({identity: 'Unknown' for identity, _ in batch})
            continue
        require_api_data(isinstance(data, dict), 'anilist')
        for index, (identity, _) in enumerate(batch):
            status = (data.get(f'i{index}') or {}).get('status') or 'Unknown'
            statuses[identity] = status_labels.get(status, status)
    return JsonResponse(statuses)


@planned_status_check('igdb')
def check_planned_game_statuses(request):
    items = MediaItem.objects.filter(media_type='game', source='igdb', status='planned').only('provider_ids', 'source')
    identities = list(dict.fromkeys(str(item.source_id) for item in items if str(item.source_id).isdigit()))
    if not identities:
        return JsonResponse({})
    keys = APIKey.objects.get(name='igdb')
    token = get_igdb_token()
    if not token:
        raise ApiError('igdb', 'invalid_key')
    headers = {'Client-ID': keys.key_1, 'Authorization': f'Bearer {token}'}
    status_labels = {
        0: 'Released', 2: 'Alpha', 3: 'Beta', 4: 'Early Access', 5: 'Offline',
        6: 'Cancelled', 7: 'Rumored', 8: 'Delisted',
    }
    client = ApiClient('igdb')
    statuses = {}
    now = int(time.time())
    for offset in range(0, len(identities), 100):
        if offset:
            time.sleep(0.26)
        ids = ','.join(identities[offset:offset + 100])
        data = client.post(
            'https://api.igdb.com/v4/games', headers=headers, timeout=_STATUS_TIMEOUT,
            data=f'fields id, status, first_release_date; where id = ({ids}); limit 100;',
        ).json()
        require_api_data(isinstance(data, list), 'igdb')
        for game in data:
            status = game.get('status')
            if status is None:
                date = game.get('first_release_date')
                label = 'Released' if date and date <= now else 'In development'
            else:
                label = status_labels.get(status, 'Unknown')
            statuses[str(game['id'])] = label
    return JsonResponse(statuses)
