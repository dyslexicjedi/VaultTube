# VaultTube CodeMap

## Project Overview
VaultTube is a **video archive and player application** built with Python/Flask and a vanilla-JS frontend (no Bootstrap/jQuery; `theme.css` is the single stylesheet/design system). It downloads and manages YouTube/Patreon/Reddit content with a web interface for browsing, watching, and organizing videos.

## Core Architecture

### Entry Point
- `app/main.py` - Flask app startup, logging, environment validation, background thread initialization

### Key Components

| Component | File | Purpose |
|-----------|------|---------|
| **API Layer** | `app/api.py` | REST endpoints for videos, channels, playlists, downloads, search, stats, HLS transcode |
| **Backend** | `app/backend.py` | File scanning, video metadata fetching, channel processing, deletion checks |
| **Scanner** | `app/scanner.py` | Periodic subscription scanning (channels/playlists) |
| **Downloader** | `app/downloader.py` | Download queue processor |
| **Transcoder** | `app/transcoder.py` | HLS transcode cache, FFmpeg lifecycle, reaper/cleanup threads |
| **Database** | `app/database.py` | DB connection/pool, `checkdb()` Alembic bootstrap, CRUD operations for videos/channels/playlists/collections/queue |
| **Migrations** | `alembic.ini`, `migrations/` | Alembic environment + schema revisions (SQLAlchemy only used here) |
| **Providers** | `app/providers/` | Download logic for YouTube (`youtube.py`), Patreon (`patreon.py`), Reddit/RedGifs (`reddit.py`), and generic yt-dlp sites (`generic.py`) |
| **Sentinel** | `app/sentinel*.py` | Source-availability event ledger, risk scoring, remote inventory census, Filmot import, Wayback archaeology, rescue previews/sessions |
| **Companion / Jellyfin** | `app/jellyfin.py`, `app/composite.py` | Optional Jellyfin library proxy, durable reaction↔Jellyfin item pairing, side-by-side composite HLS transcodes |
| **Helpers** | `app/chapters.py`, `app/sponsorblock.py`, `app/sources.py`, `app/cookie_store.py`, `app/vault_paths.py`, `app/queue_utils.py` | Chapter parsing, SponsorBlock cache, source display names, YouTube cookie store, vault path sanitization, priority queue wrapper |

### Providers
- `providers/__init__.py` - Auto-loads every module in `providers/` (except `base`) that implements the contract
- `providers/base.py` - Shared state (`dl_status_map`) for download progress tracking + SSE pub/sub for live progress events
- `providers/youtube.py` - YouTube download via yt-dlp
- `providers/patreon.py` - Patreon download with screenshot capture (URL normalization + browser impersonation for Cloudflare)
- `providers/reddit.py` - Reddit/RedGifs download via praw + yt-dlp
- `providers/generic.py` - Any other site yt-dlp supports (claims no domains; the downloader falls back to it). IDs namespaced `{site}-{id}`; also handles URL subscriptions

**Provider contract** (required to be picked up by the loader):
```python
provider_domains() -> list[str]   # substring-matched against the queued URL
download(q, logger) -> bool       # q is a QueueObject (q.url, q.source, ...)
```
`download()` returns `True` on success; returning `False` or raising logs the
failure to the `download_errors` table. Dispatch is by URL domain first, then
by `q.source` as a fallback (see `downloader.py`).

### Data Models

**Database Tables** (schema is defined only in `migrations/`; see "Database migrations"):
- `videos` - Video metadata, filepath, watched status, timestamps, codec/container (`vcodec`, `acodec`, `container`), `filesize`, `description`, FULLTEXT `ft_search(title, description)`
- `channels` - Channel info, subscription status; any-site rows also carry `source`, `source_url` (URL subscription), `scan_state` (last listing) and `last_scanned_at`
- `playlists` - Playlist metadata, subscription status
- `pl2vid` - Playlist-to-video mappings (no FKs; remote playlist mirror)
- `images` - Thumbnail blobs
- `IgnoreVid` - Ignored videos + not-found tombstones (videos gone from the source; these used to be fake `channel_name='404'` rows in `videos`)
- `collections` - Local user lists (`id`, `name`, `is_system`, `sort_key`, `created_at`); seeded system rows `1='Watch Later'`, `2='Favorites'`
- `collection2vid` - Collection memberships (`collection_id`, `video_id`, `position`, `added_at`) with FKs cascading on video/collection delete
- `companion_links` - Durable pairing of one VaultTube reaction video to a Jellyfin item (`server_profile_id`, `jellyfin_item_id`, `sync_offset`, `reaction_position`, `synced`); FK to `videos`
- `queue` - Persisted download queue (status, attempts, `priority`, `origin`, `rescue_session_id`, `target_item_id`, `last_error`); done/failed rows auto-pruned after 7 days
- `download_errors` - Download error logging; pruned after 7 days
- `watched_subreddits` - Subreddits the scanner checks for new posts (`name`, `last_seen_utc` = newest post creation time already handled, `last_scanned_at`)
- `skip_segments` / `sponsorblock_fetch` - Cached SponsorBlock segments per YouTube video and when they were last fetched (`app/sponsorblock.py`); FKs cascade from `videos`
- `sentinel_scan_runs` - Durable Sentinel scan evidence rows (`provider`, `scan_type`, `source_type`, `source_id`, status, item/request counts)
- `sentinel_video_state` - Current availability state per video (`state`, `consecutive_negative_checks`, last scan/check timestamps); FK to `sentinel_scan_runs`
- `sentinel_events` - Append-only event ledger (`entity_type`, `entity_id`, `event_type`, from/to state, evidence JSON, `dedupe_key` unique, `source_type`/`source_id`); FK to `sentinel_scan_runs`
- `sentinel_inventory_runs` - Remote inventory (census) run state per source/collection, continuation token/history, page/item/request counts, `failure_class`
- `sentinel_inventory` - Completeness-gated inventory items observed in a run (`scan_run_id`, `entity_id`, position, `remote_published_at`); FK to `sentinel_inventory_runs`
- `sentinel_archaeology_candidates` - Historical/unarchived candidate IDs with Wayback search/import/recovery status (`wayback_*`, `metadata_imported_at`, `recovered_at`)
- `sentinel_sources` - Per-source availability state, terminal check count, risk score/level/reasons/facts; FK to `sentinel_scan_runs`
- `sentinel_rescue_previews` - Saved deterministic rescue plans (`request_json`, `summary_json`) tied to an inventory run
- `sentinel_rescue_preview_items` - Ordered candidate items inside a rescue preview with size/duration estimates
- `rescue_sessions` - Explicitly approved rescue sessions (limits, delay, failure threshold, status, timestamps); FK to previews
- `rescue_items` - Per-item rescue state (`entity_id`, rank, status, estimates, `queue_id`); FKs to `rescue_sessions` and `queue`

## Directory Structure

```
VaultTube/
├── alembic.ini              # Alembic config (URL built at runtime in env.py)
├── migrations/
│   ├── env.py               # Builds mariadb+mariadbconnector URL from VAULTTUBE_DB*
│   ├── script.py.mako
│   └── versions/
│       └── 0001_baseline.py # Full pre-Alembic schema + seeded collections
├── app/
│   ├── main.py              # Flask entry point
│   ├── pages.py             # Page-rendering blueprint (no prefix)
│   ├── api/
│   │   ├── __init__.py      # Aggregates/re-exports helpers, blueprints, and patched symbols
│   │   ├── common.py        # Shared API helpers (parse_response, api_success/api_error, sort/content filters)
│   │   ├── videos.py        # api_videos blueprint (getvids, video, watched, up_next, chapters, random, delete)
│   │   ├── channels.py      # api_channels blueprint (channels, channel, creator)
│   │   ├── collections.py   # api_collections blueprint (collections + membership)
│   │   ├── playlists.py     # api_playlists blueprint
│   │   ├── downloads.py     # api_downloads blueprint (download, upload, queue status/SSE, errors/retry)
│   │   ├── subscriptions.py # api_subscriptions blueprint (subscribe/unsubscribe/sub_status)
│   │   ├── reddit.py        # api_reddit blueprint (saved posts, watched subreddits)
│   │   ├── media.py         # api_media blueprint (images, HLS transcode)
│   │   ├── companion.py     # api_companion blueprint (Jellyfin library/manifest, companion state/composite)
│   │   └── system.py        # api_system blueprint (health, checkdb, stats, storage, sources, export, cookies, search, segments)
│   ├── backend.py           # File scanning & metadata
│   ├── scanner.py           # Subscription scanning
│   ├── downloader.py        # Download queue processor
│   ├── transcoder.py        # HLS transcode cache, FFmpeg lifecycle, reaper/cleanup threads
│   ├── database.py          # DB pool, checkdb()/Alembic bootstrap, raw-SQL CRUD
│   ├── QueueObject.py       # Download queue item
│   ├── queue_utils.py       # PriorityDownloadQueue + enqueue() helper
│   ├── chapters.py          # YouTube chapter parsing from descriptions
│   ├── sponsorblock.py      # SponsorBlock segment fetch/cache + chapters
│   ├── sources.py           # Source display-name registry
│   ├── cookie_store.py      # YouTube cookies.txt store + rotation
│   ├── vault_paths.py       # Vault-relative path sanitization
│   ├── jellyfin.py          # Jellyfin client, profiles, library proxy, playback reporting
│   ├── composite.py         # Ephemeral side-by-side companion HLS transcodes
│   ├── sentinel.py          # Sentinel scan runs, video state, event ledger
│   ├── sentinel_risk.py     # Deterministic source risk scoring + alerts
│   ├── sentinel_inventory.py# Remote inventory census loop + manual census
│   ├── sentinel_import.py   # Filmot historical export parsing/comparison
│   ├── sentinel_wayback.py  # Wayback archaeology search/import
│   ├── sentinel_rescue.py   # Rescue previews/sessions/queue disposition
│   ├── sentinel_api.py      # /api/sentinel blueprint
│   ├── providers/
│   │   ├── __init__.py      # Provider loader
│   │   ├── base.py          # Shared download state + alerts
│   │   ├── youtube.py       # YouTube provider
│   │   ├── patreon.py       # Patreon provider
│   │   ├── reddit.py        # Reddit/RedGifs provider
│   │   └── generic.py       # Any yt-dlp site + URL subscriptions
│   ├── static/              # css/theme.css, js/cards.js, js/shell.js, js/observatory.js, js/video.min.js, fonts, imgs
│   └── templates/           # HTML templates
│       ├── base.html        # Shell: sidebar, topbar search, Add modal
│       ├── index.html       # Home (hero + rails)
│       ├── browse.html      # Paginated grid, filters, deleted view
│       ├── player.html      # Video player with Up Next + companion sync
│       ├── queue.html       # Download queue + failed downloads
│       ├── channels.html    # Channel browser
│       ├── playlists.html   # Playlist browser
│       ├── playlist.html    # Single playlist view
│       ├── collections.html # Local collections browser
│       ├── collection.html  # Single collection view
│       ├── search.html      # Search results
│       ├── storage.html     # Storage/statistics dashboard
│       ├── observatory.html # Sentinel overview UI
│       ├── random.html      # Random video
│       └── creator.html     # Creator page
│       (old /download.html and /upload.html 301 to /queue.html; /stats.html 301 to /storage.html)
├── tests/
│   ├── conftest.py          # pytest fixtures (spin up MariaDB testcontainer)
│   ├── __init__.py          # Package init
│   ├── test_project.py      # Project tests
│   ├── test_pages.py        # Page-route smoke tests
│   ├── test_cookies.py
│   ├── test_generic.py
│   ├── test_reddit.py
│   ├── test_sentinel.py
│   └── test_sponsorblock.py
├── requirements.txt         # Python dependencies
└── Dockerfile               # Copies repo root to /app; entrypoint runs /app/app/main.py
```

## Key Environment Variables

Required at startup (validated in `main.py`):
- `VAULTTUBE_VAULTDIR` - Video storage path
- `VAULTTUBE_DBHOST/DBUSER/DBPASS/DBNAME/DBPORT` - Database credentials
- `VAULTTUBE_YTKEY` - YouTube API key (used by `deleted_check` and `get_playlist_info`; no longer used for subscription scanning)

Optional:
- `VAULTTUBE_YTCOOKIE` - YouTube cookies file (Netscape cookies.txt path; default `<VAULTDIR>/.cookies/youtube.txt`). Written by `/api/cookies/youtube` uploads and by downloads (refreshed cookies), see `app/cookie_store.py`
- `VAULTTUBE_COOKIE_TOKEN` - Optional bearer token required by `/api/cookies/youtube`
- `VAULTTUBE_PROXY` - Optional HTTP/HTTPS/SOCKS proxy URL for yt-dlp to use when YouTube returns a "blocked in your country" error
- `VAULTTUBE_PATREONCOOKIE` - Patreon cookies file (Netscape cookies.txt path)
- `VAULTTUBE_DENOPATH` - Deno binary path for yt-dlp's JS runtime (`/root/.deno/bin/deno` in the Docker image)
- `VAULTTUBE_REDDIT_CLIENT_ID` - Reddit API client ID
- `VAULTTUBE_REDDIT_CLIENT_SECRET` - Reddit API client secret
- `VAULTTUBE_REDDIT_USERNAME` - Reddit account username
- `VAULTTUBE_REDDIT_PASSWORD` - Reddit account password
- `VAULTTUBE_REDDIT_USER_AGENT` - User agent for the Reddit API (required if the other Reddit vars are set)
- `VAULTTUBE_PORT` - Flask listen port (default 5000)
- `VAULTTUBE_DEBUG` - Enable Flask debug mode
- `VAULTTUBE_DISABLEBACK` - Set to anything but "False" to skip starting background threads
- `VAULTTUBE_DL_DELAY` - Seconds to wait between queued downloads (default 30; single adds skip the delay)
- `VAULTTUBE_DBPOOL` - DB connection pool size (default 8; overflow falls back to direct connections)
- `VAULTTUBE_TRANSCODE_CACHE_DIR` - HLS segment cache directory (default `<VAULTTUBE_VAULTDIR>/.transcode_cache`)
- `VAULTTUBE_TRANSCODE_TTL` - Idle cache lifetime in seconds before pruning (default 86400)
- `VAULTTUBE_TRANSCODE_MAX_CACHE_GB` - Hard cache cap in GB; oldest idle caches evicted first (default 50)
- `VAULTTUBE_TRANSCODE_PRESET` - libx264 preset for HLS transcodes (default `veryfast`)
- `VAULTTUBE_TRANSCODE_CRF` - libx264 quality for HLS transcodes (default 23)
- `VAULTTUBE_MAX_CONCURRENT_TRANSCODES` - Maximum simultaneous HLS encodes (default 1)
- `VAULTTUBE_JELLYFIN_URL/TOKEN/USER_ID/VERIFY_TLS` - Backward-compatible `default` Jellyfin companion profile
- `VAULTTUBE_JELLYFIN_NAME` - Display name for the default Jellyfin profile
- `VAULTTUBE_JELLYFIN_REPORT_PLAYBACK` - Opt in to Jellyfin resume/watched reporting for the default profile
- `VAULTTUBE_JELLYFIN_PROFILES` - JSON object of named server profiles (`name`, `url`, `token`, `user_id`, `verify_tls`, `report_playback`)
- `VAULTTUBE_MAX_CONCURRENT_COMPOSITES` - Maximum simultaneous companion composite encodes (default 1)
- `VAULTTUBE_COMPOSITE_MAX_SESSIONS` - Maximum retained inactive composite session caches (default 50)
- `VAULTTUBE_SPONSORBLOCK` - Set to `false` to stop SponsorBlock lookups (cached segments still served)
- `VAULTTUBE_SPONSORBLOCK_URL` - SponsorBlock API base URL (default `https://sponsor.ajay.app`, for mirrors)
- `VAULTTUBE_COOKIES_DIR` - Per-site cookies for the any-site provider (`<host>.txt`, parent domains tried)
- `VAULTTUBE_GENERIC_SCAN_HOURS` - Any-site subscription scan interval in hours (default 6)
- `VAULTTUBE_GENERIC_ALLOW_ANY` - Let yt-dlp's catch-all page scraper handle URLs no extractor claims (default off)
- `VAULTTUBE_REVISION` - Image revision string reported by `/api/health` (set by Dockerfile build arg)
- `VAULTTUBE_TRANSCODE_SEGMENT_TIMEOUT` - Max seconds to wait for an HLS segment (default 30)
- `VAULTTUBE_YT_SCAN_BUDGET` - YouTube API request budget per hourly scanner pass (default 250)
- `VAULTTUBE_SENTINEL_CENSUS_INTERVAL` - Seconds between Sentinel inventory censuses for completed sources (default 7 days)
- `VAULTTUBE_SENTINEL_CENSUS_BUDGET` - YouTube API request budget per census pass (default 500)
- `VAULTTUBE_SENTINEL_CENSUS_MAX_PAGES` - Max playlist pages per census source (default 2000)
- `VAULTTUBE_SENTINEL_MANUAL_CENSUS_BUDGET` - Request budget for a manual Sentinel census (default 2000)
- `VAULTTUBE_WAYBACK_MAX_BYTES` - Max bytes for a Wayback media import (default 20 GiB)
- `VAULTTUBE_WAYBACK_CONNECT_TIMEOUT` / `VAULTTUBE_WAYBACK_READ_TIMEOUT` / `VAULTTUBE_WAYBACK_MEDIA_TIMEOUT` - Wayback HTTP timeouts in seconds (defaults 10 / 90 / 300)
- `VAULTTUBE_COMPOSITE_LOUDNESS` / `VAULTTUBE_COMPOSITE_LOUDNESS_RANGE` / `VAULTTUBE_COMPOSITE_TRUE_PEAK` - Loudness normalisation targets for composite audio (defaults -16.0 / 11.0 / -1.5)
- `VAULTTUBE_COMPOSITE_REACTION_GAIN_DB` / `VAULTTUBE_COMPOSITE_COMPANION_GAIN_DB` - Per-pane audio gain in dB for composites (defaults 12.0 / -8.0)

## File Naming Convention
```
/videos/{channel_id}/{video_id}.{ext}
/videos/UC_aabbbcccdddeeefffgggg/abcdefghijk.mkv
```

## Background Threads
1. **Backend thread** - Scans vault directory for new files
2. **Scanner thread** - Polls subscriptions (hourly)
3. **Sentinel census thread** - `start_census` in `sentinel_inventory.py`; recalculates source risk and runs due remote inventory censuses (retrying interrupted runs hourly)
4. **Downloader thread** - Processes download queue
5. **Deleted check thread** - Checks YouTube for source-deleted videos in batches of 50 IDs/call; found videos are tombstoned into `IgnoreVid`
6. **Transcoder reaper thread** - Kills idle HLS encodes that haven't served a segment recently
7. **Transcoder cleanup thread** - Prunes stale HLS cache entries by TTL and size cap
8. **Composite reaper thread** - Lazily started on first composite session (`composite.py`); kills composite FFmpeg processes idle for 90s (expired composite session caches are pruned by `cleanup_sessions`)

## Download Flow
1. URL enqueued via `queue_utils.enqueue()` → writes a `queue` table row + puts a `QueueObject` on the in-memory `queue.Queue` (`app.config['queue']`). URLs already pending/downloading are skipped (periodic scans don't duplicate a draining backlog)
2. `downloader.py` blocks on `q.get()` — items are picked up instantly
3. Provider-specific download (`youtube.py`/`patreon.py`/`reddit.py`); row status tracked pending → downloading → done/failed
4. Progress tracked in `dl_status_map` and broadcast to SSE subscribers
5. Transient failures (network errors, 429/throttling) retry up to 3 times with a 60s delay; permanent failures land in `download_errors`. Queued downloads are paced `VAULTTUBE_DL_DELAY` seconds apart
6. On startup, `main.py` re-enqueues any rows still pending/downloading from the last run
7. After download, `backend.py` scans and adds to DB

## Subscription Scanning (`scanner.py`, hourly)
- YouTube channels (`UC...` IDs) and playlists: enumerated via the YouTube Data API `playlistItems.list` endpoint (`scanner.py:iter_playlist_pages` and `providers/youtube.py:download_playlist`), paging 50 items at a time newest-first. Channel scans stop at the first page with a known video; playlist subscriptions archive the whole list. The API key (`VAULTTUBE_YTKEY`) is consumed here as well as by `deleted_check` and `get_playlist_info`
- Patreon campaigns (numeric IDs in `channels`): polled via the Patreon posts API with cookies + impersonation (`scan_campaign` in `providers/patreon.py`); a post is enqueued if it's a `*video*` post type OR a block-editor post with an inline video block in `content_json_string` (these report `text_only`). Posts with neither are skipped
- Patreon campaigns get their `channels` row auto-created on first download or vault scan (`ensure_channel`); subscribe via the normal `/api/subscribe/channel/<campaign_id>` endpoint
- Any-site URL subscriptions (`channels.source_url` set): listed with yt-dlp `extract_flat` every `VAULTTUBE_GENERIC_SCAN_HOURS` (`scan_url_subscriptions`), 50 newest entries per pass (whole catalogue on a backfill first scan); entries already in `videos`/`IgnoreVid` or in the last listing (`scan_state`) are skipped. Each subscription is isolated from the others and from the YouTube circuit breaker

## Sentinel (`app/sentinel*.py`, Observatory)
- `sentinel.py` owns the event ledger, scan runs, per-video availability state, and queueing unarchived IDs; `sentinel_inventory.py` maintains complete-only remote inventories and runs the periodic census; `sentinel_risk.py` computes deterministic source risk/alerts; `sentinel_import.py` compares Filmot historical exports; `sentinel_wayback.py` searches/imports Wayback captures; `sentinel_rescue.py` builds rescue previews and approved rescue sessions linked to `queue`.
- `sentinel_api.py` registers the `sentinel_bp` blueprint under `/api/sentinel`; `/observatory.html` + `static/js/observatory.js` is its UI. Sentinel treats `videos` as read-only; its composite `(provider, source_type, source_id)` keys live only in sentinel tables.

## Collections, Storage & Companion
- Collections are local user lists (`collections` / `collection2vid`) exposed by `/collections.html` and `/collection.html`; Watch Later (id 1) and Favorites (id 2) are seeded system rows that cannot be renamed or deleted.
- Storage/statistics: `/storage.html` is the disk-usage/statistics dashboard (`/api/storage`, `/api/stats`); `/stats.html` permanently redirects to it.
- Jellyfin companion: `jellyfin.py` holds server profiles (`VAULTTUBE_JELLYFIN_PROFILES` or the legacy `VAULTTUBE_JELLYFIN_*` vars) and proxies library/manifest/asset requests without leaking tokens; `composite.py` builds ephemeral side-by-side HLS sessions under `<transcode cache>/composite`. `companion_links` stores durable reaction↔Jellyfin item state.

## Database migrations
Schema management is Alembic-based; SQLAlchemy is used only in `migrations/`.
- `database.checkdb()` is still the single startup/test entry point. Using `get_connection()`, it checks for the `videos` and `alembic_version` tables:
  - no `videos` → fresh install → runs `alembic upgrade head`;
  - `videos` but no `alembic_version` → existing pre-Alembic install → stamps `0001_baseline`, then upgrades to head;
  - `alembic_version` present → runs `alembic upgrade head` (no-op when current).
- `migrations/env.py` builds the SQLAlchemy URL at runtime from `VAULTTUBE_DBHOST/DBPORT/DBUSER/DBPASS/DBNAME` using the `mariadb+mariadbconnector` dialect. `checkdb()` resolves `alembic.ini`/`migrations/` relative to `app/database.py`, not cwd.
- Never add schema changes to `checkdb()` or raw SQL DDL to app code. To change the schema, add a new revision under `migrations/versions/` (e.g. `alembic revision -m "description"`, with `VAULTTUBE_DB*` exported) and call either `op.execute(...)` or SQLAlchemy `op.*` operations; keep the baseline as the pre-Alembic schema.

## Testing & CI
- `.venv/bin/python -m pytest tests/ -q` — tests spin up an isolated MariaDB
  Docker container via `testcontainers`; no external database or `.env` needed.
- A pre-commit hook runs the full suite on every commit.
- Pushing to `dev` runs tests in GitHub Actions (with a MariaDB service
  container) and builds/pushes `dyslexicjedi/vaulttube:dev`.

## API Routes (key)
- `/api/getvids/<status>/<opt>/<direction>/<page>` - Get videos (`?deleted=1` for gone-from-source view; `?channelId=<id>` or `?channel_ids[]=<id>` to filter by channel)
- `/api/video/<id>` - Get single video
- `/api/watched/<id>` - Mark watched
- `/api/up_next/<id>` - Series-ordered unwatched list for the player
- `/api/download/single` - Download single URL
- `/api/cookies/youtube` - GET cookie age/sign-in state; POST a cookies.txt (raw body or multipart `cookies`) to replace the YouTube cookies (pushed by `scripts/vaulttube-cookies.sh`)
- `/api/downloads/retry` (POST) - Re-enqueue a failed download
- `/api/channels/<page>` - List channels (per-channel unwatched counts, `?order=activity`)
- `/api/channel/<id>` - Channel info + derived source URL, plus `description`, `thumbnail_url`, and `video_count`
- `/api/channel/<id>/<page>` - Paged videos for a single channel (`?status=unwatched|watched`, `?sort=...`, `?direction=asc|desc`)
- `/api/creator/<creator>/<page>` - Creator videos
- `/api/search/<query>/<page>` - Search
- `/api/segments/<id>` - SponsorBlock skip segments + community chapters (fetched on first play, then cached; refreshed weekly for videos under 90 days old)
- `/api/subscribe/url` (POST `{url, backfill}`) - Subscribe to a channel/playlist on any yt-dlp site
- `/api/reddit/subreddits` (GET list, POST `{name}` to watch, DELETE `/<name>` to stop) - Watched subreddits; new media posts are queued through the Reddit provider on every scanner pass
- `/api/sources` - Every source in the vault with label and video count (drives the source filters)
- `/api/stats` - Statistics dashboard data
- `/api/status/stream` - SSE: live queue/download progress
- `/api/health` - Liveness probe (one SELECT 1; used by the Docker HEALTHCHECK)
- `/api/transcode/<video_id>/playlist.m3u8` - HLS playlist for non-Apple videos
- `/api/transcode/<video_id>/seg_<n>.ts` - HLS segment
- `/api/subscribe/unsubscribe/<type>/<value>` - Manage subscriptions
- `/api/collections/<page>` (GET), `/api/collections` (POST) - List/create local collections
- `/api/collection/<id>` (PATCH rename, DELETE), `/api/collection/<id>/<page>`, `/api/collection/<id>/info`, `/api/collection/<id>/videos` (POST add), `/api/collection/<id>/videos/<vid>` (DELETE remove) - Collection membership/management
- `/api/video/<vid>/collections` - Collections containing a video
- `/api/random` - Random videos (`?include_reddit=1` to include Reddit)
- `/api/storage` - Disk-usage dashboard data (vault bytes by source/channel/week + transcode cache)
- `/api/upload/video` (POST) - Manual video upload
- `/api/reddit/saved` (POST) - Enqueue saved Reddit media
- `/api/export` - Catalog export
- `/api/sentinel/summary`, `/events`, `/sources`, `/source/<type>/<id>` - Sentinel ledger/inventory views
- `/api/sentinel/source/<type>/<id>/compare-import`, `/import-history`, `/archaeology/<vid>/wayback`, `/archaeology/<vid>/import`, `/scan`, `/queue-unarchived` - Sentinel source actions (POST)
- `/api/sentinel/source/<type>/<id>/rescue-preview` (POST), `/rescue-previews/<preview_id>`, `/rescues` (POST), `/rescues/<session_id>` (+`/pause`, `/resume`, `/cancel`) - Sentinel rescue workflow
- `/api/jellyfin/phase1/status`, `/api/jellyfin/library/<kind>`, `/api/jellyfin/phase1/<item_id>/manifest.m3u8`, `/api/jellyfin/phase1/<item_id>/asset/<encoded>` - Companion Jellyfin proxy/status
- `/api/companion/state/<reaction_id>` (GET/POST/PUT/DELETE) - Durable companion pairing + optional playback report
- `/api/companion/composite` (POST), `/api/companion/composite/<session_id>/playlist.m3u8`, `/api/companion/composite/<session_id>/seg_<n>.ts` - Side-by-side composite HLS
