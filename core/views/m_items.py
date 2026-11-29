import os
import json
import uuid
import datetime
import datetime as dt
from core.services.g_api_errors import ApiError, api_errors, provider_for_request

from django.apps import apps
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.db import DatabaseError, transaction
from django.db.models import Max, F
from django.views.decorators.http import require_GET, require_POST

from core.models import MediaItem, Collection, AppSettings
from core.services.g_activity import item_activity_state, record_item_activity
from core.services.g_collections import collection_ids, set_media_collections
from core.services.g_item_save import provider_items
from core.services.g_media_files import MediaFileBatch, media_paths, remove_replaced_media_files, stored_media_paths
from core.services.g_utils import display_to_rating, rating_to_display, rating_from_edit
from core.services.m_books import save_openlib_item
from core.services.m_games import save_igdb_item
from core.services.m_music import save_musicbrainz_item
from core.services.m_anime_manga import save_anilist_item
from core.services.m_movies_tvshows import save_tmdb_item, save_tmdb_season


@ensure_csrf_cookie
@require_POST
@api_errors(provider_for_request)
def add_to_list(request):
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    if not isinstance(data, dict):
        return JsonResponse({"error": "Invalid item data"}, status=400)
    initial_status = data.get('status', 'planned')
    if not isinstance(initial_status, str) or initial_status not in dict(MediaItem.STATUS_CHOICES):
        return JsonResponse({"error": "Invalid status"}, status=400)

    required_fields = ["source", "source_id", "media_type"]
    if not all(data.get(field) for field in required_fields):
        return JsonResponse({"error": "Missing required fields"}, status=400)

    source = data["source"]
    source_id = str(data["source_id"])
    media_type = data["media_type"]

    supported = {'tmdb': ('movie', 'tv'), 'anilist': ('anime', 'manga'), 'mal': ('anime', 'manga'),
                 'igdb': ('game',), 'openlib': ('book',), 'musicbrainz': ('music',)}
    if not isinstance(source, str) or media_type not in supported.get(source, ()):
        return JsonResponse({'error': 'Unsupported source or media type.'}, status=400)
    if provider_items(media_type, {source: source_id}).exists():
        raise ApiError(source, 'already_saved')

    with MediaFileBatch(source):
        if source == 'tmdb':
            return save_tmdb_item(media_type, source_id, initial_status=initial_status)
        if source in ('anilist', 'mal'):
            identity_field = 'anilist_id' if source == 'anilist' else 'mal_id'
            return save_anilist_item(media_type, initial_status=initial_status, **{identity_field: source_id})
        save_item = {'igdb': save_igdb_item, 'openlib': save_openlib_item, 'musicbrainz': save_musicbrainz_item}[source]
        return save_item(source_id, initial_status=initial_status)


@ensure_csrf_cookie
@require_POST
@api_errors('tmdb')
def add_season_to_list(request):
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            return JsonResponse({"error": "Invalid item data"}, status=400)
        initial_status = data.get('status', 'planned')
        if not isinstance(initial_status, str) or initial_status not in dict(MediaItem.STATUS_CHOICES):
            return JsonResponse({"error": "Invalid status"}, status=400)
        tmdb_id = data.get("tmdb_id")
        season_number = data.get("season_number")

        if not str(tmdb_id).isdecimal() or not str(season_number).isdecimal():
            return JsonResponse(
                {"error": "Missing tmdb_id or season_number"}, status=400
            )

        tmdb_id, season_number = int(tmdb_id), int(season_number)
        if provider_items('tv', {'tmdb': f'{tmdb_id}_s{season_number}'}).exists():
            raise ApiError('tmdb', 'already_saved')
        with MediaFileBatch('tmdb'):
            return save_tmdb_season(tmdb_id, season_number, initial_status=initial_status)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'Invalid season selection.'}, status=400)

@ensure_csrf_cookie
@require_POST
def create_custom_item(request):
    with MediaFileBatch() as files:
        return _create_custom_item(request, files)


def _create_custom_item(request, files):
    try:
        selected_collections = collection_ids({'collections': request.POST.getlist('collections')}, 'collections')

        # 1. Base Variables & Normalization
        media_type_raw = request.POST.get("media_type", "movie").lower()
        
        # Map frontend plurals to strict database singulars
        type_map = {
            "movies": "movie",
            "movie": "movie",
            "tvshows": "tv",
            "tv": "tv",
            "anime": "anime",
            "manga": "manga",
            "games": "game",
            "game": "game",
            "books": "book",
            "book": "book",
            "music": "music"
        }
        # Fallback to "movie" if somehow unmatched
        media_type = type_map.get(media_type_raw, "movie")
            
        title = request.POST.get("title", "Untitled")
        
        # Determine strict source mapping for the app
        source_map = {
            "movie": "tmdb",
            "tv": "tmdb",
            "anime": "anilist",
            "manga": "anilist",
            "game": "igdb",
            "book": "openlib",
            "music": "musicbrainz"
        }
        source = source_map.get(media_type, "tmdb")
        
        # 2. Assign Custom ID
        custom_id = f"custom_{uuid.uuid4().hex}"
        provider_ids = {source: custom_id}

        def save_custom_image(field, folder):
            upload = request.FILES.get(field)
            if not upload:
                return ""
            extension = os.path.splitext(upload.name)[1] or '.jpg'
            return files.save_upload(f'{folder}/{source}_{media_type}_{custom_id}{extension}', upload)

        cover_url = save_custom_image('cover_image', 'posters')
        banner_url = save_custom_image('banner_image', 'banners')

        # 4. Handle Formatting numbers
        def parse_int(val):
            try:
                return int(val)
            except (TypeError, ValueError):
                return None

        personal_rating_input = request.POST.get("personal_rating")
        rating_val = None
        if personal_rating_input:
            AppSettings = apps.get_model("core", "AppSettings")
            try:
                app_settings = AppSettings.objects.first()
                rating_mode = app_settings.rating_mode if app_settings else "faces"
            except Exception:
                rating_mode = "faces"
                
            display_value_int = parse_int(personal_rating_input)
            if display_value_int is not None:
                rating_val = display_to_rating(display_value_int, rating_mode)

        # Handle genres and creators
        genres = request.POST.get("genres", "")
        genres_list =[g.strip() for g in genres.split(",") if g.strip()]
        
        creators = request.POST.get("creators", "")
        creators_list =[c.strip() for c in creators.split(",") if c.strip()]

        if media_type == "movie" and ("length_hours" in request.POST or "length_minutes" in request.POST):
            h_str = request.POST.get("length_hours", "").strip()
            m_str = request.POST.get("length_minutes", "").strip()
            if not h_str and not m_str:
                total_main = None
            else:
                total_main = (parse_int(h_str) or 0) * 60 + (parse_int(m_str) or 0)
        else:
            total_main = parse_int(request.POST.get("total_main"))

        total_secondary = parse_int(request.POST.get("total_secondary"))
        progress_main = parse_int(request.POST.get("progress_main")) or 0
        progress_secondary = parse_int(request.POST.get("progress_secondary")) or 0
        
        # Calculate favorite position if checked
        is_favorite = request.POST.get("favorite") in ["true", "on", True]
        fav_position = None
        if is_favorite:
            max_pos = MediaItem.objects.filter(favorite=True).aggregate(Max('favorite_position'))['favorite_position__max']
            fav_position = (max_pos or 0) + 1

        date_added_input = request.POST.get("date_added", "")
        if date_added_input:
            try:
                parsed_date = dt.datetime.strptime(date_added_input, "%Y-%m-%d").date()
                date_added = timezone.now().replace(
                    year=parsed_date.year, 
                    month=parsed_date.month, 
                    day=parsed_date.day
                )
            except ValueError:
                date_added = timezone.now()
        else:
            date_added = timezone.now()

        # 5. Create Item
        with transaction.atomic():
            new_item = MediaItem.objects.create(
                title=title,
                media_type=media_type, # Now guaranteed to be "movie", "tv", "game", etc.
                source=source,
                provider_ids=provider_ids,
                cover_url=cover_url,
                banner_url=banner_url,
                release_date=request.POST.get("release_date", ""),
                overview=request.POST.get("overview", ""),
                status=request.POST.get("status", "planned"),
                genres=genres_list,
                creators=creators_list,

                progress_main=progress_main,
                total_main=total_main,
                progress_secondary=progress_secondary,
                total_secondary=total_secondary,

                personal_rating=rating_val,
                favorite=is_favorite,
                favorite_position=fav_position,
                notes=request.POST.get("c-notes", ""),
                date_added=date_added
            )

            if selected_collections:
                set_media_collections(new_item, selected_collections)

            files.keep_on_commit(media_paths([cover_url, banner_url]))

        # 6. Format Display Rating for frontend
        try:
            settings_obj = apps.get_model("core", "AppSettings").objects.first()
            rating_mode = settings_obj.rating_mode if settings_obj else "faces"
        except Exception:
            rating_mode = "faces"
            
        display_rating = rating_to_display(new_item.personal_rating, rating_mode)

        # 7. Return Data
        return JsonResponse({
            "success": True,
            "item": {
                "id": new_item.id,
                "title": new_item.title,
                "media_type": new_item.media_type,
                "source": new_item.source,
                "source_id": custom_id,
                "status": new_item.status,
                "personal_rating": display_rating,
                "personal_rating_raw": new_item.personal_rating,
                "notes": new_item.notes,
                "progress_main": new_item.progress_main,
                "total_main": new_item.total_main,
                "progress_secondary": new_item.progress_secondary,
                "total_secondary": new_item.total_secondary,
                "favorite": new_item.favorite,
                "repeats": new_item.repeats,
                "date_added": new_item.date_added.isoformat(),
                "cover_url": new_item.cover_url,
                "banner_url": new_item.banner_url,
            }
        })

    except Exception as e:
        import traceback
        traceback.print_exc()
        return JsonResponse({"success": False, "error": str(e)}, status=400)

@ensure_csrf_cookie
def edit_metadata(request, item_id):
    with MediaFileBatch() as files:
        return _edit_metadata(request, item_id, files)


def _edit_metadata(request, item_id, files):
    if request.method == "POST":
        try:
            item = MediaItem.objects.get(id=item_id)

            item.title = request.POST.get("title", item.title)
            item.release_date = request.POST.get("release_date", item.release_date)
            item.overview = request.POST.get("overview", item.overview)

            genres = request.POST.get("genres", "")
            item.genres =[g.strip() for g in genres.split(",") if g.strip()]

            creators = request.POST.get("creators", "")
            item.creators =[c.strip() for c in creators.split(",") if c.strip()]

            def parse_int(val):
                try:
                    return int(val)
                except (TypeError, ValueError):
                    return None

            if "progress_main" in request.POST:
                item.progress_main = parse_int(request.POST.get("progress_main")) or 0
            if "total_main" in request.POST:
                if item.media_type != "movie":
                    item.total_main = parse_int(request.POST.get("total_main"))
            
            # Format and convert Length properly for movies
            if item.media_type == "movie" and ("length_hours" in request.POST or "length_minutes" in request.POST):
                h_str = request.POST.get("length_hours", "").strip()
                m_str = request.POST.get("length_minutes", "").strip()
                if not h_str and not m_str:
                    item.total_main = None
                else:
                    item.total_main = (parse_int(h_str) or 0) * 60 + (parse_int(m_str) or 0)

            if "progress_secondary" in request.POST:
                item.progress_secondary = parse_int(request.POST.get("progress_secondary")) or 0
            if "total_secondary" in request.POST:
                item.total_secondary = parse_int(request.POST.get("total_secondary"))

            for upload_name, field, folder in (
                ('cover_image', 'cover_url', 'posters'),
                ('banner_image', 'banner_url', 'banners'),
            ):
                upload = request.FILES.get(upload_name)
                if upload:
                    extension = os.path.splitext(upload.name)[1] or '.jpg'
                    setattr(item, field, files.save_upload(f'{folder}/item_{item_id}{extension}', upload))

            update_fields = [field for field in ('title', 'release_date', 'overview', 'genres', 'creators')
                             if field in request.POST]
            update_fields.extend(field for field in ('progress_main', 'progress_secondary', 'total_secondary') if field in request.POST)
            if ((item.media_type != 'movie' and 'total_main' in request.POST)
                    or (item.media_type == 'movie' and ('length_hours' in request.POST or 'length_minutes' in request.POST))):
                update_fields.append('total_main')
            image_fields = [field for field, upload in (('cover_url', 'cover_image'), ('banner_url', 'banner_image')) if upload in request.FILES]
            update_fields.extend(image_fields)

            # Uploads finish before this short transaction. Fetch the live
            # baseline again and leave unrelated personal fields untouched.
            with transaction.atomic():
                current = MediaItem.objects.select_for_update().get(id=item_id)
                activity_before = item_activity_state(current)
                old_images = media_paths([getattr(current, field) for field in image_fields])
                for field in update_fields:
                    setattr(current, field, getattr(item, field))
                current.save(update_fields=update_fields)
                record_item_activity(current, activity_before, origin='metadata')

                files.keep_on_commit(stored_media_paths(current))
                transaction.on_commit(lambda: remove_replaced_media_files(old_images), robust=True)
            return JsonResponse({"success": True})
        except Exception as e:
            import traceback
            traceback.print_exc()
            return JsonResponse({"success": False, "error": str(e)})

    return JsonResponse({"success": False, "error": "Invalid request"})

@ensure_csrf_cookie
@transaction.atomic
def edit_item(request, item_id):
    if request.method == "POST":
        try:
            data = json.loads(request.body)
            item = MediaItem.objects.select_for_update().get(id=item_id)
            activity_before = item_activity_state(item)
            editable_fields = ('status', 'personal_rating', 'date_added', 'notes', 'progress_main',
                               'progress_secondary', 'total_main', 'total_secondary', 'repeats',
                               'favorite', 'favorite_position')
            previous = {field: getattr(item, field) for field in editable_fields}

            old_status = item.status
            quick_complete = False
            if 'increment_progress' in data:
                action = data['increment_progress']
                if old_status != 'ongoing':
                    return JsonResponse({'success': False, 'error': 'Progress shortcuts are only available for active items.'}, status=409)
                episodic = item.media_type in ('tv', 'anime', 'manga')
                if not episodic and action == 'complete':
                    # 0/1 is a status shortcut, not minutes, hours or pages.
                    quick_complete = True
                    data = {'status': 'completed'}
                elif episodic and (action == 'main' or (action == 'secondary' and item.media_type == 'tv')):
                    progress_field = 'progress_main' if action == 'main' else 'progress_secondary'
                    total = item.total_main if action == 'main' else item.total_secondary
                    progress = (getattr(item, progress_field) or 0) + 1
                    if total is not None and total > 0:
                        progress = min(progress, total)
                    data = {progress_field: progress}
                    if total is not None and total > 0 and progress >= total:
                        data['status'] = 'completed'
                else:
                    return JsonResponse({'success': False, 'error': 'Invalid progress shortcut.'}, status=400)

            # Update totals if present
            if "total_main" in data and data["total_main"] not in [None, ""]:
                item.total_main = int(data["total_main"])
            if "total_secondary" in data and data["total_secondary"] not in [None, ""]:
                item.total_secondary = int(data["total_secondary"])

            # Always define new_status to avoid UnboundLocalError
            new_status = old_status

            # Update status if present
            if "status" in data and data["status"] != "":
                new_status = data["status"]
                item.status = new_status

            AppSettings = apps.get_model("core", "AppSettings")
            try:
                app_settings = AppSettings.objects.first()
            except Exception:
                app_settings = None

            # --- Handle personal_rating FIRST to know if it changed ---
            rating_changed = False
            if "personal_rating" in data:
                rating_mode = app_settings.rating_mode if app_settings else "faces"

                try:
                    new_rating = rating_from_edit(data["personal_rating"], rating_mode, item.personal_rating)
                except (ValueError, TypeError):
                    new_rating = None
                
                if item.personal_rating != new_rating:
                    rating_changed = True
                    item.personal_rating = new_rating

            # --- Handle date_added ---
            status_changed = new_status != old_status
            
            activity_date_mode = app_settings.activity_date_mode if app_settings else 'combined'
            # Manual dates still take priority below. Both edit-modal changes
            # and progress shortcuts use this same automatic update decision.
            auto_update_date = status_changed and (
                activity_date_mode == 'status'
                or (activity_date_mode in ('status_score', 'combined') and rating_changed)
                or (
                    activity_date_mode == 'combined' and old_status == 'ongoing'
                    and new_status in ('completed', 'dropped', 'on_hold')
                )
            )

            user_date = data.get("date_added")

            if user_date:
                try:
                    year, month, day = map(int, user_date.split("-"))
                    user_date_obj = datetime.date(year, month, day)
                    current_date = item.date_added.date() if item.date_added else None

                    if current_date and current_date != user_date_obj:
                        # User changed date manually - this always takes priority
                        now = dt.datetime.now()
                        item.date_added = dt.datetime.combine(user_date_obj, now.time())
                    elif auto_update_date:
                        item.date_added = dt.datetime.now()
                except Exception:
                    if auto_update_date:
                        item.date_added = dt.datetime.now()
            elif auto_update_date:
                item.date_added = dt.datetime.now()

            # Update progress fields if present (manual input)
            if item.media_type in ('movie', 'music'):
                # Their totals are runtimes, not user progress. Also clear values
                # previously copied from runtime when marking an item completed.
                item.progress_main = 0
            elif "progress_main" in data:
                if data["progress_main"] in [None, ""]:
                    item.progress_main = 0
                else:
                    progress_main = int(data["progress_main"])
                    if item.media_type != "book" and item.total_main is not None and item.total_main > 0 and progress_main > item.total_main:
                        progress_main = item.total_main
                    item.progress_main = progress_main

            if "progress_secondary" in data:
                if data["progress_secondary"] in [None, ""]:
                    item.progress_secondary = 0
                else:
                    progress_secondary = int(data["progress_secondary"])
                    if (
                        item.total_secondary is not None
                        and item.total_secondary > 0
                        and progress_secondary > item.total_secondary
                    ):
                        progress_secondary = item.total_secondary
                    item.progress_secondary = progress_secondary

            # If status changed TO "completed", override progress with totals
            if (
                old_status != "completed" and new_status == "completed"
                and not quick_complete and item.media_type not in ('movie', 'music')
            ):
                if item.total_main is not None and item.progress_main < item.total_main:
                    item.progress_main = item.total_main
                if item.total_secondary is not None:
                    item.progress_secondary = item.total_secondary

            if "repeats" in data:
                show_repeats = app_settings.show_repeats_field if app_settings else False

                if show_repeats:
                    try:
                        item.repeats = max(0, int(data["repeats"]))
                    except (ValueError, TypeError):
                        item.repeats = 0

            if "notes" in data:
                item.notes = data["notes"]

            if "favorite" in data:
                new_favorite_status = data["favorite"] in ["true", "on", True]
                
                # Only run logic if the favorite status actually changed
                if item.favorite != new_favorite_status:
                    if new_favorite_status:
                        # Adding to favorites: put at the end
                        max_pos = MediaItem.objects.filter(favorite=True).aggregate(Max('favorite_position'))['favorite_position__max']
                        item.favorite_position = (max_pos or 0) + 1
                    else:
                        # Removing from favorites: clear position and reorder the rest
                        old_pos = item.favorite_position
                        item.favorite_position = None
                        
                        if old_pos is not None:
                            # Shift all items that were AFTER this one down by 1 to close the gap
                            MediaItem.objects.filter(
                                favorite=True, 
                                favorite_position__gt=old_pos
                            ).update(favorite_position=F('favorite_position') - 1)
                            
                item.favorite = new_favorite_status

            if app_settings and app_settings.show_collections_field:
                if 'collections' in data:
                    set_media_collections(item, collection_ids(data, 'collections'))
                elif 'collections_added' in data or 'collections_removed' in data:
                    current = set(item.collections.values_list('pk', flat=True))
                    added = set(collection_ids(data, 'collections_added'))
                    removed = set(collection_ids(data, 'collections_removed'))
                    set_media_collections(item, (current - removed) | added)

            changed_fields = [field for field in editable_fields if getattr(item, field) != previous[field]]
            item.save(update_fields=changed_fields)

            record_item_activity(item, activity_before)

            # Build a minimal serialized item to return to the client for UI updates
            rating_mode = app_settings.rating_mode if app_settings else "faces"

            display_rating = rating_to_display(item.personal_rating, rating_mode)

            return JsonResponse(
                {
                    "success": True,
                    "item": {
                        "id": item.id,
                        "title": item.title,
                        "media_type": item.media_type,
                        "source": item.source,
                        "source_id": item.source_id,
                        "status": item.status,
                        "personal_rating": display_rating,
                        "personal_rating_raw": item.personal_rating,
                        "notes": item.notes,
                        "list_position_unchanged": set(changed_fields) <= {'notes', 'repeats', 'favorite', 'favorite_position'}
                        and not {'collections', 'collections_added', 'collections_removed'}.intersection(data),
                        "progress_main": item.progress_main
                        if item.progress_main
                        else None,
                        "total_main": item.total_main,
                        "progress_secondary": item.progress_secondary,
                        "total_secondary": item.total_secondary,
                        "favorite": item.favorite,
                        "repeats": item.repeats or 0,
                        "date_added": item.date_added.isoformat()
                        if item.date_added
                        else None,
                        "cover_url": getattr(item, "cover_url", None),
                        "banner_url": getattr(item, "banner_url", None),
                    },
                }
            )

        except Exception as e:
            transaction.set_rollback(True)
            return JsonResponse({"success": False, "error": str(e)})

    return JsonResponse({"success": False, "error": "Invalid request"})


@ensure_csrf_cookie
@require_POST
def delete_item(request, item_id):
    try:
        with transaction.atomic():
            item = MediaItem.objects.select_for_update().get(pk=item_id)
            paths = stored_media_paths(item) | media_paths(
                list(item.game_screenshots.values_list('url', flat=True))
            )
            if item.favorite and item.favorite_position is not None:
                MediaItem.objects.filter(
                    favorite=True, favorite_position__gt=item.favorite_position,
                ).update(favorite_position=F('favorite_position') - 1)
            item.delete()
            transaction.on_commit(lambda: remove_replaced_media_files(paths), robust=True)
        return JsonResponse({'success': True})
    except MediaItem.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Item not found'}, status=404)
    except DatabaseError:
        return JsonResponse({'success': False, 'error': 'Could not delete this item. Please try again.'}, status=503)


@ensure_csrf_cookie
@require_POST
@api_errors(provider_for_request)
def refresh_item(request):
    from core.services.g_media_files import RefreshDownloads
    from core.services.g_refresh import METADATA_FIELDS, RefreshConflict, apply_refresh, prepare_full_refresh

    try:
        data = json.loads(request.body)
        item_id = data.get('id')
        refresh_type = data.get('refresh_type', 'all')
        if not item_id or refresh_type not in ('all', 'data', 'cover', 'banner'):
            return JsonResponse({'error': 'Invalid refresh request.'}, status=400)
    except (ValueError, AttributeError):
        return JsonResponse({'error': 'Invalid refresh request.'}, status=400)
    try:
        item = MediaItem.objects.get(pk=item_id)
    except MediaItem.DoesNotExist:
        return JsonResponse({'error': 'Item not found.'}, status=404)
    if str(item.source_id).startswith('custom_'):
        return JsonResponse({'error': 'Custom items do not have API metadata to refresh.'}, status=400)

    fields = list(METADATA_FIELDS) if refresh_type in ('all', 'data') else []
    if refresh_type in ('all', 'cover'):
        fields.append('cover_url')
    if refresh_type in ('all', 'banner'):
        fields.append('banner_url')
    try:
        with RefreshDownloads(item.source, fields=fields, metadata_only=refresh_type == 'data') as downloads:
            prepared = prepare_full_refresh(item)
            apply_refresh(item, prepared, fields, downloads,
                          refresh_runtime=refresh_type in ('all', 'data'))
    except RefreshConflict as error:
        return JsonResponse({'error': str(error), 'error_code': 'refresh_conflict'}, status=409)
    return JsonResponse({'message': 'Item refreshed successfully.'})


# API endpoint used by edit modal (g_edit_modal.js, p_history.js, m_lists.js)
# Returns item data from DB to populate the edit form when user clicks edit button
@ensure_csrf_cookie
def get_item(request, item_id):
    try:
        item = MediaItem.objects.get(id=item_id)

        AppSettings = apps.get_model("core", "AppSettings")
        try:
            settings = AppSettings.objects.first()
            rating_mode = settings.rating_mode if settings else "faces"
        except Exception:
            rating_mode = "faces"

        display_rating = rating_to_display(item.personal_rating, rating_mode)

        return JsonResponse(
            {
                "success": True,
                "item": {
                    "id": item.id,
                    "title": item.title,
                    "media_type": item.media_type,
                    "source_id": item.source_id,
                    "status": item.status,
                    "personal_rating": display_rating,
                    "notes": item.notes,
                    "progress_main": item.progress_main if item.progress_main else None,
                    "total_main": item.total_main,
                    "progress_secondary": item.progress_secondary if item.progress_secondary else None,
                    "total_secondary": item.total_secondary,
                    "favorite": item.favorite,
                    "item_status_choices": MediaItem.STATUS_CHOICES,
                    "rating_mode": rating_mode,
                    "repeats": item.repeats if item.repeats else None,
                    "date_added": item.date_added.isoformat() if item.date_added else None,
                    "show_date_field": settings.show_date_field,
                    "show_repeats_field": settings.show_repeats_field,
                    "show_collections_field": settings.show_collections_field,
                    "all_collections": list(Collection.objects.values('id', 'title')),
                    "selected_collections": list(item.collections.values_list('id', flat=True)),
                    "cover_url": item.cover_url,
                    "banner_url": item.banner_url,
                    "overview": item.overview,
                    "release_date": item.release_date,
                    "genres": item.genres,
                    "creators": item.creators,
                },
            }
        )
    except MediaItem.DoesNotExist:
        return JsonResponse({"success": False, "error": "Item not found"})


# Youtube Player favorite/unfavorite
@ensure_csrf_cookie
@require_POST
def toggle_music_favorite(request):
    try:
        data = json.loads(request.body)
        item_id = data.get("item_id")
        new_favorite_status = bool(data.get("favorite"))

        item = MediaItem.objects.get(id=item_id)
        
        if item.favorite != new_favorite_status:
            if new_favorite_status:
                max_pos = MediaItem.objects.filter(favorite=True).aggregate(Max('favorite_position'))['favorite_position__max']
                item.favorite_position = (max_pos or 0) + 1
            else:
                old_pos = item.favorite_position
                item.favorite_position = None
                
                if old_pos is not None:
                    MediaItem.objects.filter(
                        favorite=True, 
                        favorite_position__gt=old_pos
                    ).update(favorite_position=F('favorite_position') - 1)
                    
            item.favorite = new_favorite_status
            item.save(update_fields=['favorite', 'favorite_position'])

        return JsonResponse({"success": True})
    except MediaItem.DoesNotExist:
        return JsonResponse({"success": False, "error": "Item not found"}, status=404)
    except Exception as e:
        return JsonResponse({"success": False, "error": str(e)}, status=500)


# Fetching videos for the youtube player
@require_GET
def favorite_music_videos(request):
    try:
        # Get all favorited music items
        mode = request.GET.get("mode", "favorites")
        status = request.GET.get("status", "all")

        if mode == "all":
            music_items = MediaItem.objects.filter(media_type="music")
        elif mode == "status":
            if status == "all":
                music_items = MediaItem.objects.filter(media_type="music")
            else:
                music_items = MediaItem.objects.filter(
                    media_type="music", status=status
                )
        else:
            music_items = MediaItem.objects.filter(media_type="music", favorite=True)

        from core.models import MusicVideo

        rows = MusicVideo.objects.filter(item__in=music_items, position=1).order_by(
            'item_id', '-is_favorite', 'date_added', 'pk',
        ).values_list('url', 'item__title', 'item_id', 'item__favorite', 'item__source', 'item__provider_ids')
        videos = [
            {'video_id': url.split('watch?v=')[1].split('&')[0], 'title': title, 'item_id': item_id,
             'is_favorite': favorite, 'source_id': provider_ids.get(source)}
            for url, title, item_id, favorite, source, provider_ids in rows if 'youtube.com/watch?v=' in url
        ]

        return JsonResponse({"videos": videos})
    except Exception as e:
        return JsonResponse({"videos": [], "error": str(e)})
