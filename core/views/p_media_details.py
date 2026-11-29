from core.services.g_api_errors import api_errors, provider_for_request
import os
import json
import re
from contextlib import nullcontext
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.db import DatabaseError, transaction
from django.db.models import F, Max
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from core.models import MediaItem, MusicVideo, Screenshot
from core.services.g_api import serialize_game_screenshot
from core.services.g_utils import download_image
from core.services.g_media_files import MediaFileBatch, media_paths, remove_replaced_media_files
from core.services.g_details_sections import fetch_sections
from core.services.g_screenshot_uploads import cancel_screenshot_upload, finish_screenshot_upload, stage_screenshots


@ensure_csrf_cookie
@require_POST
def upload_banner(request):
    return _upload_item_image(request, 'banner', 'banners')


@ensure_csrf_cookie
@require_POST
def upload_cover(request):
    return _upload_item_image(request, 'cover', 'posters')


def _upload_item_image(request, kind, folder):
    upload = request.FILES.get(kind)
    source = request.POST.get('source')
    source_id = request.POST.get('id')
    media_type = request.POST.get('media_type')
    if not upload or source not in ('tmdb', 'anilist', 'mal', 'igdb', 'openlib', 'musicbrainz') or not source_id:
        return JsonResponse({'error': 'Missing or invalid item information.'}, status=400)

    extension = os.path.splitext(upload.name)[1].lower()
    if extension not in ('.jpg', '.jpeg', '.png', '.webp', '.gif'):
        return JsonResponse({'error': 'Unsupported file type.'}, status=400)

    lookup = {f'provider_ids__{source}': str(source_id)}
    if media_type and source in ('tmdb', 'mal', 'anilist'):
        lookup['media_type'] = media_type
    field = f'{kind}_url'
    try:
        item_id = MediaItem.objects.values_list('pk', flat=True).get(**lookup)
        with MediaFileBatch() as files:
            url = files.save_upload(f'{folder}/item_{item_id}{extension}', upload)
            with transaction.atomic():
                item = MediaItem.objects.select_for_update().get(pk=item_id)
                previous = media_paths(getattr(item, field))
                setattr(item, field, url)
                item.save(update_fields=[field])
                files.keep_on_commit(media_paths(url))
                transaction.on_commit(lambda: remove_replaced_media_files(previous), robust=True)
    except MediaItem.DoesNotExist:
        return JsonResponse({'error': 'Item not found.'}, status=404)
    except MediaItem.MultipleObjectsReturned:
        return JsonResponse({'error': 'More than one item matches this provider ID.'}, status=409)
    except (OSError, DatabaseError):
        return JsonResponse({'error': f'Could not save the new {kind}. The previous image was kept.'}, status=500)
    return JsonResponse({'success': True, 'url': url})


@api_errors(provider_for_request)
@require_GET
def get_extra_info(request):
    try:
        page = int(request.GET.get('page', '1'))
        if not 1 <= page <= 200:
            raise ValueError('Invalid page.')
        data = fetch_sections(request.GET.get('media_type'), request.GET.get('item_id'),
                              request.GET.get('source', 'mal'),
                              section=request.GET.get('section') or None, page=page,
                              artist_id=request.GET.get('artist_id', ''), album_id=request.GET.get('album_id', ''))
    except (ValueError, TypeError) as error:
        return JsonResponse({'error': str(error) or 'Invalid request.'}, status=400)
    return JsonResponse(data)


@require_POST
def favorite_game_screenshot(request):
    favorite = request.POST.get("is_favorite")
    if favorite not in ("true", "false"):
        return JsonResponse({"success": False, "message": "Invalid favorite value."}, status=400)
    try:
        item = MediaItem.objects.get(media_type="game", provider_ids__igdb=str(request.POST.get("igdb_id", "")))
        shot = item.game_screenshots.get(pk=request.POST.get("screenshot_id"))
    except (MediaItem.DoesNotExist, Screenshot.DoesNotExist, ValueError, TypeError):
        return JsonResponse({"success": False, "message": "Screenshot not found."}, status=404)
    shot.is_favorite = favorite == "true"
    shot.save(update_fields=["is_favorite"])
    return JsonResponse({"success": True, "screenshot": serialize_game_screenshot(shot)})


@require_GET
def game_screenshot_image(request):
    # Relay only IGDB's public raster images for browser downloads/canvas crops.
    url = request.GET.get("url", "")
    try:
        parsed = urlsplit(url)
    except ValueError:
        return JsonResponse({"error": "Invalid screenshot URL."}, status=400)
    if not (
        parsed.scheme == "https"
        and parsed.netloc == "images.igdb.com"
        and not parsed.query
        and not parsed.fragment
        and re.fullmatch(r"/igdb/image/upload/t_[a-z0-9_]+/[A-Za-z0-9_-]+\.(?:jpg|jpeg|png|webp)", parsed.path)
    ):
        return JsonResponse({"error": "Invalid screenshot URL."}, status=400)

    try:
        response = requests.get(url, timeout=20, allow_redirects=False)
        content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if response.status_code != 200 or content_type not in ("image/jpeg", "image/png", "image/webp"):
            return JsonResponse({"error": "Could not retrieve the screenshot."}, status=502)
        return HttpResponse(response.content, content_type=content_type)
    except requests.RequestException:
        return JsonResponse({"error": "Could not retrieve the screenshot."}, status=502)


@ensure_csrf_cookie
@require_POST
def upload_game_screenshots(request):
    igdb_id = request.POST.get('igdb_id')
    if not igdb_id:
        return JsonResponse({'success': False, 'message': 'Missing igdb_id.'}, status=400)

    action = request.headers.get('X-Action', 'replace')
    if action not in ('add', 'replace', 'delete', 'stage_replace', 'finish_replace', 'cancel_replace'):
        return JsonResponse({'success': False, 'message': 'Invalid action.'}, status=400)
    try:
        limit = max(1, int(request.POST['limit'])) if 'limit' in request.POST else None
    except ValueError:
        return JsonResponse({'success': False, 'message': 'Invalid screenshot limit.'}, status=400)

    uploads = []
    if action == 'delete':
        screenshot_urls = request.POST.getlist('screenshot_urls[]') or [request.POST.get('screenshot_url')]
        screenshot_urls = {url for url in screenshot_urls if url}
        if not screenshot_urls:
            return JsonResponse({'success': False, 'message': 'Missing screenshot_url.'}, status=400)
    elif action in ('add', 'replace', 'stage_replace'):
        uploads = [(file, os.path.splitext(file.name)[1].lower())
                   for file in request.FILES.getlist('screenshots[]')]
        supported = ('.jpg', '.jpeg', '.png')
        if action != 'add' and any(extension not in supported for _, extension in uploads):
            return JsonResponse({'success': False, 'message': 'Choose only JPG or PNG screenshots.'}, status=400)
        uploads = [(file, extension) for file, extension in uploads if extension in supported]
        if not uploads:
            return JsonResponse({'success': False, 'message': 'No supported screenshots uploaded.'}, status=400)

    try:
        item_id = MediaItem.objects.values_list('pk', flat=True).get(media_type='game', provider_ids__igdb=str(igdb_id))
        upload_id = request.POST.get('upload_id')
        if action == 'stage_replace':
            upload_id = stage_screenshots(item_id, upload_id, int(request.POST.get('offset', 0)), uploads)
            return JsonResponse({'success': True, 'upload_id': upload_id})
        if action == 'cancel_replace':
            cancel_screenshot_upload(item_id, upload_id)
            return JsonResponse({'success': True})
        staged = (finish_screenshot_upload(item_id, upload_id, int(request.POST.get('total', 0)))
                  if action == 'finish_replace' else nullcontext([]))
        with staged as staged_files, MediaFileBatch() as files:
            new_urls = [files.save_upload(f'screenshots/game_{item_id}{extension}', file)
                        for file, extension in uploads]
            new_urls.extend(files.move_upload(f'screenshots/game_{item_id}{file.suffix}', file) for file in staged_files)
            with transaction.atomic():
                # Acquire the SQLite write lock before reading the current set or its positions.
                if not MediaItem.objects.filter(pk=item_id).update(last_updated=F('last_updated')):
                    raise MediaItem.DoesNotExist
                shots = Screenshot.objects.filter(item_id=item_id)
                removed = shots.none()
                if action in ('replace', 'finish_replace'):
                    removed = shots
                elif action == 'delete':
                    removed = shots.filter(url__in=screenshot_urls)
                    if set(removed.values_list('url', flat=True)) != screenshot_urls:
                        return JsonResponse({
                            'success': False,
                            'message': 'One or more screenshots no longer belong to this game. Refresh the page and try again.',
                        }, status=404)
                previous = media_paths(list(removed.values_list('url', flat=True)))
                removed.delete()
                if new_urls:
                    start = (shots.aggregate(last=Max('position'))['last'] or 0) + 1
                    Screenshot.objects.bulk_create([
                        Screenshot(item_id=item_id, url=url, is_full_url=False, position=position)
                        for position, url in enumerate(new_urls, start)
                    ])
                    files.keep_on_commit(media_paths(new_urls))
                transaction.on_commit(lambda: remove_replaced_media_files(previous), robust=True)
    except MediaItem.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'Game not found.'}, status=404)
    except MediaItem.MultipleObjectsReturned:
        return JsonResponse({'success': False, 'message': 'More than one saved game has this provider ID.'}, status=409)
    except ValueError as error:
        return JsonResponse({'success': False, 'message': str(error)}, status=400)
    except (OSError, DatabaseError):
        return JsonResponse({'success': False, 'message': 'Could not update the screenshots.'}, status=500)

    if action != 'delete':
        return JsonResponse({'success': True, 'message': 'Screenshots updated.', 'uploaded': len(new_urls)})

    shots = Screenshot.objects.filter(item_id=item_id).order_by('position', 'date_added', 'pk')
    if request.POST.get('favorites_only') == 'true':
        shots = shots.filter(is_favorite=True)
    total = shots.count()
    rows = shots[:limit] if limit is not None else shots
    screenshots = [serialize_game_screenshot(shot) for shot in rows]
    return JsonResponse({'success': True, 'message': 'Screenshots deleted.',
                         'screenshots': screenshots, 'total': total, 'has_more': total > len(screenshots)})


def _lock_music_video_order(item_id):
    # SQLite requires a write before reading the order that will be changed.
    if not MediaItem.objects.filter(pk=item_id).update(last_updated=F('last_updated')):
        raise MediaItem.DoesNotExist


@require_POST
def add_music_video(request):
    try:
        data = json.loads(request.body)
        source_id = data.get("source_id")
        url = data.get("url")

        if not source_id or not url:
            return JsonResponse({"success": False, "error": "Missing data"})

        # Validate YouTube URL
        if "youtube.com/watch?v=" not in url and "youtu.be/" not in url:
            return JsonResponse({"success": False, "error": "Invalid YouTube URL"})

        # Normalize URL to standard format
        if "youtu.be/" in url:
            video_id = url.split("youtu.be/")[1].split("?")[0]
            url = f"https://www.youtube.com/watch?v={video_id}"
        
        item = MediaItem.objects.only('pk').get(provider_ids__musicbrainz=str(source_id), media_type='music')
        with transaction.atomic():
            _lock_music_video_order(item.pk)
            max_position = item.music_videos.aggregate(last=Max('position'))['last'] or 0
            MusicVideo.objects.create(item=item, url=url, position=max_position + 1)

        return JsonResponse({"success": True})
    except MediaItem.DoesNotExist:
        return JsonResponse({"success": False, "error": "Item not found"})
    except Exception as e:
        return JsonResponse({"success": False, "error": str(e)})


@require_POST
def delete_music_video(request):
    try:
        data = json.loads(request.body)
        source_id = data.get("source_id")
        position = data.get("position")
        video_id = data.get('video_id')

        if not source_id or (video_id is None and position is None):
            return JsonResponse({"success": False, "error": "Missing data"})

        item = MediaItem.objects.get(provider_ids__musicbrainz=str(source_id), media_type="music")

        with transaction.atomic():
            _lock_music_video_order(item.pk)
            selected = MusicVideo.objects.filter(item=item)
            selected = selected.filter(pk=video_id) if video_id is not None else selected.filter(position=position)
            deleted, _ = selected.delete()
            if not deleted:
                return JsonResponse({'success': False, 'error': 'This video is no longer available. Reload the page.'}, status=404)
            remaining = list(item.music_videos.only('id', 'position').order_by('position', 'pk'))
            for i, video in enumerate(remaining, start=1):
                video.position = i
            MusicVideo.objects.bulk_update(remaining, ['position'])

        return JsonResponse({"success": True})
    except MediaItem.DoesNotExist:
        return JsonResponse({"success": False, "error": "Item not found"})
    except Exception as e:
        return JsonResponse({"success": False, "error": str(e)})


@ensure_csrf_cookie
@require_POST
def reorder_music_videos(request):
    try:
        data = json.loads(request.body)
        source_id = data.get("source_id")
        by_id = 'video_ids' in data
        new_order = data.get('video_ids' if by_id else 'order')

        if not isinstance(new_order, list) or any(type(value) is not int for value in new_order):
            return JsonResponse({'success': False, 'error': 'Invalid video order.'}, status=400)
        item = MediaItem.objects.only('pk').get(provider_ids__musicbrainz=str(source_id), media_type='music')
        with transaction.atomic():
            _lock_music_video_order(item.pk)
            videos = list(item.music_videos.only('id', 'position').order_by('position', 'pk'))
            lookup = {video.pk if by_id else video.position: video for video in videos}
            if len(new_order) != len(videos) or len(lookup) != len(videos) or set(new_order) != set(lookup):
                return JsonResponse({'success': False, 'error': 'The videos changed. Reload the page before reordering.'}, status=400)
            for new_position, key in enumerate(new_order, 1):
                lookup[key].position = new_position
            MusicVideo.objects.bulk_update(videos, ['position'])

        return JsonResponse({"success": True})
    except MediaItem.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Item not found.'}, status=404)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@ensure_csrf_cookie
@require_POST
def set_video_as_cover(request):
    try:
        data = json.loads(request.body)
        source_id = data.get('source_id')
        item = MediaItem.objects.get(media_type='music', provider_ids__musicbrainz=str(source_id))
        video_id = data.get('video_id')
        video = (item.music_videos.filter(pk=video_id).first() if video_id is not None
                 else item.music_videos.filter(position=data.get('position')).first())
        youtube_id = re.search(r'youtube\.com/watch\?v=([\w-]{11})(?:&|$)', video.url) if video else None
        if not youtube_id:
            return JsonResponse({'error': 'Video not found.'}, status=404)

        thumbnail_base = f'https://img.youtube.com/vi/{youtube_id[1]}/'
        thumbnail_url = thumbnail_base + 'hqdefault.jpg'
        try:
            image = requests.head(thumbnail_base + 'maxresdefault.jpg', timeout=3)
            if image.status_code == 200 and int(image.headers.get('content-length', 0)) > 5000:
                thumbnail_url = thumbnail_base + 'maxresdefault.jpg'
        except (requests.RequestException, ValueError):
            pass

        with MediaFileBatch() as files:
            url = download_image(thumbnail_url, f'posters/musicbrainz_{item.pk}.jpg')
            if not url:
                return JsonResponse({'error': 'The YouTube preview could not be downloaded.'}, status=502)
            with transaction.atomic():
                current = MediaItem.objects.select_for_update().get(pk=item.pk)
                if (current.cover_url, current.banner_url) != (item.cover_url, item.banner_url):
                    return JsonResponse({'error': 'The images changed. Reload the page and try again.'}, status=409)
                if not current.music_videos.filter(pk=video.pk, url=video.url).exists():
                    return JsonResponse({'error': 'This video was removed.'}, status=404)
                previous = media_paths([current.cover_url, current.banner_url])
                current.cover_url = current.banner_url = url
                current.save(update_fields=['cover_url', 'banner_url'])
                files.keep_on_commit(media_paths(url))
                transaction.on_commit(lambda: remove_replaced_media_files(previous), robust=True)
        return JsonResponse({'success': True})
    except (ValueError, TypeError, AttributeError):
        return JsonResponse({'error': 'Invalid video selection.'}, status=400)
    except MediaItem.DoesNotExist:
        return JsonResponse({'error': 'Item not found.'}, status=404)
    except MediaItem.MultipleObjectsReturned:
        return JsonResponse({'error': 'More than one saved track has this provider ID.'}, status=409)
    except (OSError, DatabaseError):
        return JsonResponse({'error': 'Could not save the images.'}, status=500)
