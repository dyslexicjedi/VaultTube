"""VaultTube API package.

Route domains live in per-domain modules; this package re-exports shared
helpers and third-party/backend symbols so existing imports and test
monkeypatches that target the ``api`` module namespace continue to work.
"""

from .common import (
    ALLOWED_DIRECTIONS,
    ALLOWED_SORT_COLUMNS,
    NSFW_CONTENT_REGEX,
    NSFW_HASHTAG_PATTERNS,
    NSFW_TERM_PATTERNS,
    api_error,
    api_success,
    build_content_condition,
    build_duration_condition,
    logger,
    parse_duration_to_seconds,
    parse_response,
)
from .videos import api_bp as api_videos_bp
from .channels import api_bp as api_channels_bp
from .collections import api_bp as api_collections_bp
from .playlists import api_bp as api_playlists_bp
from .downloads import api_bp as api_downloads_bp
from .subscriptions import api_bp as api_subscriptions_bp, get_playlist_info
from .reddit import api_bp as api_reddit_bp
from .media import api_bp as api_media_bp
from .companion import api_bp as api_companion_bp
from .system import api_bp as api_system_bp

from jellyfin import (
    JellyfinConfigError, JellyfinProxyError, decode_asset_url, get_config,
    item_info, library_items, manifest_params, manifest_url,
    profile_summaries, report_playback, rewrite_manifest, upstream_get,
    validate_item_id,
)
from composite import (
    CompositeBusyError, CompositeError, cache_dir_for as composite_cache_dir,
    create_session as create_composite_session,
    ensure_running as ensure_composite_running,
    load_session as load_composite_session,
    wait_for_segment as wait_for_composite_segment,
)
from transcoder import (
    build_vod_playlist, cache_stats, generate_hls, get_codec_info,
    get_container_from_ext, get_duration, get_transcode_cache_dir,
    is_apple_direct, note_segment_request, segment_count_for_duration,
    source_path_for, touch_cache_access, transcode_key, wait_for_segment,
)

API_BLUEPRINTS = (
    api_videos_bp,
    api_channels_bp,
    api_collections_bp,
    api_playlists_bp,
    api_downloads_bp,
    api_subscriptions_bp,
    api_reddit_bp,
    api_media_bp,
    api_companion_bp,
    api_system_bp,
)
