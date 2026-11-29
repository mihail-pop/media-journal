# Architecture

## Tech Stack

* Django on Python 3.13 for the backend
* SQLite for the local library and settings
* HTML, CSS and vanilla JavaScript for the frontend
* Firebase Realtime Database for Community posts, comments and likes

## Minimal Dependencies

`requirements.txt` pins the runtime dependencies. `requirements-dev.txt` includes those dependencies and MkDocs Material for the documentation. Ruff settings are in `pyproject.toml`.

## Production Serving

Waitress serves the app in Docker, in the Windows installer and in the manual setup guides. WhiteNoise serves the static files collected by `manage.py collectstatic`. Use Django's `runserver` for local development.

## External APIs

The provider adapters in `core/services/` fetch and format metadata before saving it locally. `core/services/g_api_errors.py` handles shared failure cases such as outages, rate limits and missing credentials. See [Where the data comes from](../app-guide/how-it-works.md#1-where-the-data-comes-from) for the providers used by each media type.

People use provider-specific routes such as `/person/tmdb/123/` or `/person/anilist/456/`. Custom people use `/person/custom/custom_.../` and characters use `/character/123/`. Legacy actor and character URLs redirect to the current routes.

## Details Page Data

On saved items, Overview uses local data. `p_details_tabs.js` fetches a shared bundle for extra tabs and caches it in session storage for up to 20 minutes, with limits of 20 items and about 2 MB. Long AniList character and staff lists load more as you scroll. Trailers embed a player only when opened.

## Recorded Activity and Year in Review

`core/services/g_activity.py` records progress changes in the same transaction as the item edit. The music player keeps pending listening sessions in browser storage and sends them when a session starts or closes.

`core/services/p_year_review.py` combines the library and recorded activity to build each review using local data.

## Video News

`core/services/p_news.py` reads recent videos from YouTube RSS feeds. `NewsChannel` holds user-added channels and `AppSettings` tracks disabled built-in channels.

## Music Player and Home Screen Installation

`/music/player/` keeps the pop-out player in a separate window during normal page navigation. The player stores its mode, position and pop-out size in browser storage.

`/manifest.webmanifest` uses relative URLs so it works at each installation's address. The installed web app still needs a connection to Media Journal.

## Windows Installer

The installer source is in `installer/windows/`. It downloads the latest stable release and runs it with its own Python environment. Release files live in `releases/` and the user's library lives in `library/`.

The GitHub Actions workflow builds `MediaJournalSetup.exe` and its SHA-256 checksum, then attaches them to published stable releases. [Installer build guide](https://github.com/mihail-pop/media-journal/blob/main/installer/windows/BUILDING.md)

## CSV Transfer

`core/views/p_transfer.py` handles upload and progress endpoints. `core/services/g_transfer.py` handles field mapping, provider matching, review and import/export jobs. See [Backups and CSV Transfer](database.md#backups-and-csv-transfer) for how staging and library writes are handled.

## File Naming Conventions

Routes are defined in `media_journal/urls.py`. Pages use views in `core/views/`, templates in `core/templates/core/` and CSS and JavaScript in `core/static/core/`. Files for the same feature share a prefix across folders.

* **`g_`** for shared code, such as `g_base.html` and `g_edit_modal.js`
* **`p_`** for specific pages, such as `p_home.html` and `p_home.js`
* **`m_`** for media item features, such as `m_lists.js` and `m_games.html`
