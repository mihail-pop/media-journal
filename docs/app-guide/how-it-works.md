# How it works

## 1. Where the data comes from

Media Journal gets titles, descriptions, covers and other metadata from these providers.

* [TMDB](https://www.themoviedb.org/) for movies, TV shows and people
* [AniList](https://anilist.co/) for anime, manga, characters and staff, including voice actors and original creators
* [IGDB](https://www.igdb.com/) for games
* [Open Library](https://openlibrary.org/) for books
* [MusicBrainz](https://musicbrainz.org/) for music

Media Journal searches YouTube separately for videos to play with MusicBrainz tracks.

## 2. Local Storage

Saved items and app settings live in `data/db.sqlite3`. Images live in `media/`. The Windows installer keeps both under `library/`. View modes and player position are saved in your browser.

On saved items, Overview uses your library data. Extra details tabs fetch more information when you open them. News loads recent videos from YouTube channel feeds, and Community stores its posts, comments and likes in Firebase.

## 3. Longevity and API Reliability

Your saved library stays available when a provider goes offline or shuts down. Features that need fresh data from that provider, such as search, Discover and metadata refresh, depend on the API being available.
