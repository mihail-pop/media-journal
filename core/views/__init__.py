# General (g_) - Repetitive functions for multiple pages or functions that aren't specific for one page or media
from .g_api import *  # noqa: F403
from .g_lists import *  # noqa: F403
from .g_pages import *  # noqa: F403
from .g_music_tracking import record_music_plays

# Media (m_) - Logic for API integration, media data fetching and processing
from .m_anime_manga import *  # noqa: F403
from .m_books import *  # noqa: F403
from .m_games import *  # noqa: F403
from .m_items import *  # noqa: F403
from .m_movies_tvshows import *  # noqa: F403
from .m_music import *  # noqa: F403
from .m_people import *  # noqa: F403

# Pages (p_) - View functions that handle logic for specific pages
from .p_community import *  # noqa: F403
from .p_media_details import *  # noqa: F403
from .p_discover import *  # noqa: F403
from .p_favorites import *  # noqa: F403
from .p_home import *  # noqa: F403
from .p_settings import *  # noqa: F403
from .p_transfer import *  # noqa: F403
from .p_person_details import *  # noqa: F403
from .p_calendar import *  # noqa: F403
from .p_collections import *  # noqa: F403
from .p_collection import *  # noqa: F403
from .p_year_review import year_review, year_review_completed, year_review_image
from .p_news import news, news_api, news_channels

from .g_journal import journal_entries, list_journals, manage_journal_log
