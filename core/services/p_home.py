import logging
import time
import threading
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.conf import settings
from django.db import close_old_connections
from django.urls import reverse
from django.utils import timezone
from django.utils.timesince import timeuntil

from core.models import CalendarEvent, MediaItem
from core.services.g_api_errors import ApiError
from core.services.g_media_files import MediaFileBatch
from core.services.g_calendar_dates import (
    all_day_datetime,
    calendar_iso_datetime,
    calendar_now,
    display_calendar_datetime,
    is_all_day_event,
    parse_media_types,
    media_filter_label,
)
from core.services.m_anime_manga import update_anilist_anime_manga
from core.services.m_movies_tvshows import update_tmdb_seasons


logger = logging.getLogger(__name__)


def get_home_upcoming(media_types=None):
    """Build the same Upcoming content for the initial page and later refreshes."""
    if media_types is not None and not isinstance(media_types, str):
        media_types = ','.join(media_types) if media_types else '-'
    selected_types = parse_media_types(media_types)
    now = calendar_now()
    today_date = now.date()
    cal_start_date = today_date - timedelta(days=7)
    cal_end_date = today_date + timedelta(days=7)

    calendar_events = CalendarEvent.objects.filter(
        date__gte=all_day_datetime(cal_start_date),
        date__lt=all_day_datetime(cal_end_date + timedelta(days=1)),
        item__media_type__in=selected_types,
    ).select_related('item').only(
        'date', 'title', 'is_custom', 'item__title', 'item__media_type', 'item__cover_url',
        'item__source', 'item__provider_ids',
    ).order_by('date')

    events_by_date = defaultdict(list)
    for e in calendar_events:
        if e.title == "__API_SYNC__":
            continue
        events_by_date[display_calendar_datetime(e.date).date()].append(e)

    upcoming_tiles = []
    for i in range(15):
        d = cal_start_date + timedelta(days=i)
        if d == today_date:
            day_label = "Today"
        else:
            day_label = d.strftime("%A")

        day_events = []
        for e in events_by_date.get(d, []):
            event_date = display_calendar_datetime(e.date)
            time_str = ""
            if not is_all_day_event(e):
                time_str = event_date.strftime("%H:%M")

            day_events.append({
                "title": e.item.title,
                "event_title": e.title,
                "time_str": time_str,
                "media_type": e.item.media_type,
                "cover_url": e.item.cover_url or "/static/core/img/placeholder.png",
            })

        upcoming_tiles.append({
            "date_str": d.strftime("%Y-%m-%d"),
            "display_date": d.strftime("%d %b"),
            "day_label": day_label,
            "is_today": d == today_date,
            "events": day_events
        })

    future_events = CalendarEvent.objects.filter(
        date__gte=all_day_datetime(today_date),
        item__media_type__in=selected_types,
    ).exclude(title="__API_SYNC__").select_related('item').only(
        'date', 'title', 'is_custom', 'item__title', 'item__media_type', 'item__cover_url',
        'item__source', 'item__provider_ids',
    ).order_by('date', 'id')

    upcoming_list = []
    for e in future_events.iterator(chunk_size=50):
        event_date = display_calendar_datetime(e.date)
        all_day = is_all_day_event(e)
        if not all_day and event_date < now:
            continue
        url = "#"
        if e.item.source == "tmdb" and e.item.media_type in ["movie", "tv"]:
            if "_s" in str(e.item.source_id):
                show_id = str(e.item.source_id).split("_s")[0]
                season_number = str(e.item.source_id).split("_s")[1]
                url = reverse("tmdb_season_detail", args=[show_id, season_number])
            else:
                url = reverse("tmdb_detail", args=[e.item.media_type, e.item.source_id])
        elif e.item.media_type in ["anime", "manga"]:
            url = reverse("anilist_detail", args=[e.item.source, e.item.media_type, e.item.source_id])
        elif e.item.source == "igdb" and e.item.media_type == "game":
            url = reverse("igdb_detail", args=[e.item.source_id])
        elif e.item.source == "openlib" and e.item.media_type == "book":
            url = reverse("openlib_detail", args=[e.item.source_id])
        elif e.item.source == "musicbrainz" and e.item.media_type == "music":
            url = reverse("musicbrainz_detail", args=[e.item.source_id])

        seconds_until = max(1, int((event_date - now).total_seconds()))
        if all_day:
            time_until = timeuntil(event_date, all_day_datetime(today_date)).split(',')[0]
        elif seconds_until < 60:
            time_until = f"{seconds_until} second{'s' if seconds_until != 1 else ''}"
        else:
            time_until = timeuntil(event_date, now).split(',')[0]

        if e.title and e.title not in ["Global Release", "Release Date", "Game Release"]:
            action = f"{e.item.title} {e.title}"
        else:
            action = f"{e.item.title}"

        time_str_list = ""
        if not all_day:
            time_str_list = f" ({event_date.strftime('%H:%M')})"

        upcoming_list.append({
            "message_main": action,
            "message_time": "Today" if all_day and event_date.date() == today_date else f"in {time_until}{time_str_list}",
            "date_str": event_date.date().isoformat(),
            "datetime": calendar_iso_datetime(e.date),
            "all_day": all_day,
            "time_suffix": time_str_list,
            "media_type": e.item.media_type,
            "cover_url": e.item.cover_url or "/static/core/img/placeholder.png",
            "url": url,
        })
        if len(upcoming_list) == 12:
            break

    return {
        "upcoming_tiles": upcoming_tiles,
        "upcoming_list": upcoming_list,
        "upcoming_today": today_date.isoformat(),
        "upcoming_now": calendar_iso_datetime(now),
        "upcoming_midnight": calendar_iso_datetime(all_day_datetime(today_date + timedelta(days=1))),
        "upcoming_media_types": ','.join(selected_types) if selected_types else '-',
        "calendar_filter_label": media_filter_label(selected_types),
    }


_started_tmdb = False
_started_anilist = False
_BACKGROUND_BATCH_PAUSE_SECONDS = 60 * 60


def _read_background_pause(path):
    try:
        return float(path.read_text(encoding='ascii'))
    except FileNotFoundError:
        return 0
    except (OSError, ValueError):
        logger.warning("Could not read background check pause from %s", path, exc_info=True)
        return 0


def _save_background_pause(path, resume_at):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with NamedTemporaryFile(mode='w', encoding='ascii', dir=path.parent, delete=False) as file:
            temporary_path = Path(file.name)
            file.write(str(resume_at))
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _run_background_update_loop(provider, get_items, update_item, *, skip_item=None):
    print(f"{provider} background update loop started")
    pause_file = Path(settings.BASE_DIR) / 'data' / 'background-checks' / f'{provider.lower()}.pause'
    resume_at = 0
    while True:
        try:
            now = timezone.now()
            resume_at = max(resume_at, _read_background_pause(pause_file))
            if now.timestamp() < resume_at:
                time.sleep(_BACKGROUND_BATCH_PAUSE_SECONDS)
                continue

            close_old_connections()
            cutoff = now - timedelta(days=7)
            attempts = 0
            for item in get_items(cutoff):
                # Another app worker may have paused this provider since the batch started.
                resume_at = max(resume_at, _read_background_pause(pause_file))
                if timezone.now().timestamp() < resume_at:
                    break
                try:
                    if skip_item is not None and skip_item(item):
                        continue
                    with MediaFileBatch(provider):
                        update_item(item)
                except ApiError as error:
                    # The item updaters pass provider-wide outages and rate limits here.
                    resume_at = (timezone.now() + timedelta(days=7)).timestamp()
                    logger.warning("%s background checks paused for 7 days: %s", provider, error)
                    try:
                        _save_background_pause(pause_file, resume_at)
                    except OSError:
                        logger.exception("Could not persist the %s background pause", provider)
                    break
                except Exception:
                    logger.exception("%s background check failed for item %s", provider, item.pk)
                    close_old_connections()

                attempts += 1
                time.sleep(30)
                if attempts >= 60:
                    break
            if now.timestamp() >= resume_at:
                print(f"{provider} check loop finished batch. Pausing for 1 hour...")
        except Exception:
            logger.exception("%s background batch failed. Will retry on the next pass.", provider)
        time.sleep(_BACKGROUND_BATCH_PAUSE_SECONDS)


def start_tmdb_background_loop():
    global _started_tmdb
    if _started_tmdb:
        return
    _started_tmdb = True

    def get_items(cutoff):
        return MediaItem.objects.filter(media_type="tv", source="tmdb", last_updated__lt=cutoff).exclude(
            provider_ids__tmdb__icontains='_s'
        ).exclude(
            provider_ids__tmdb__startswith='custom_'
        )

    threading.Thread(
        target=_run_background_update_loop,
        args=('TMDB', get_items, update_tmdb_seasons),
        daemon=True,
    ).start()


def start_anilist_background_loop():
    global _started_anilist
    if _started_anilist:
        return
    _started_anilist = True

    def get_items(cutoff):
        return MediaItem.objects.filter(
            media_type__in=["anime", "manga"], last_updated__lt=cutoff,
        ).exclude(
            provider_ids__anilist__startswith='custom_'
        ).exclude(
            provider_ids__mal__startswith='custom_'
        )

    threading.Thread(
        target=_run_background_update_loop,
        args=('AniList', get_items, update_anilist_anime_manga),
        kwargs={'skip_item': has_sequel},
        daemon=True,
    ).start()


def has_sequel(item):
    """Check if item.related_titles includes a sequel"""
    if not item.related_titles:
        return False
    for rel in item.related_entries:
        if rel.get("relation", "").lower() == "sequel":
            return True
    return False
