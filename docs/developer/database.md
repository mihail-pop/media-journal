# Database Schema

Django models are defined in `core/models.py`. The default SQLite database is `data/db.sqlite3`.

## The Unified MediaItem Model

All media types use `MediaItem`. The `media_type` field identifies the category and `provider_ids` stores IDs by provider.

Provider metadata such as cast, seasons, episodes and relations stays in JSON fields. Data that can grow over time, such as screenshots, videos and activity, uses related tables so each record can be fetched or updated separately.

## Key Models Overview

* **`MediaItem`** stores metadata and personal fields such as status, progress, favorite position, notes and score. Activity Date is stored in `date_added`.
* **`MediaItemLog`** stores manual journal entries, with their own dates, scores and optional progress ranges.
* **`MediaItemActivity`** records before and after values for progress, status and repeats. Starting totals from creations, imports, refreshes and restores serve as the baseline for future activity.
* **`Screenshot`** and **`MusicVideo`** store ordered screenshots and YouTube links for individual items.
* **`MusicPlay`** stores listening duration and whether a session qualified as a play. Its unique event ID lets retries update the same record.
* **`FavoritePerson`** stores saved people and characters. `source` identifies the provider and `person_id` holds its ID. The stored `actor` value and `media/favorites/actors/` path remain for compatibility.
* **`MediaPersonLink`** assigns a saved person or character to an item with an optional role.
* **`CalendarEvent`** stores release dates, custom events, recurrence group IDs and notification state.
* **`Collection`** and **`CollectionItem`** group media, people and characters in one order. Each entry points to exactly one item or person. Database constraints prevent duplicates.
* **`NewsChannel`** stores user-added YouTube channels by media type.
* **`APIKey`** stores provider credentials. **`NavItem`** stores navigation order and visibility.
* **`AppSettings`** holds preferences and the installation's shared Community identity.

## Backups and CSV Transfer

Full backups include the library records, settings, login accounts and local media. They include music sessions already sent to the server. Records are streamed, and restore validates the archive before applying database changes in a transaction.

CSV transfer stages rows, mappings, matches and progress in `data/transfer/state.sqlite3` so jobs can resume after a restart. The importer prepares provider data before saving each new item and its related records in a short transaction. Existing items are skipped. CSV covers media and their personal fields. Use a full backup for the whole library.
