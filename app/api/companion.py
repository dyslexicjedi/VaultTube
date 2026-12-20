from flask import Blueprint,current_app,send_file,Response,abort,stream_with_context,request,jsonify
import math,os
import requests
from urllib.parse import urlparse
from werkzeug.exceptions import HTTPException
from database import get_connection, get_companion_link, save_companion_link, delete_companion_link
from jellyfin import JellyfinConfigError, JellyfinProxyError
from composite import CompositeBusyError, CompositeError
from .common import logger,api_success,api_error,_segment_wait_timeout
import api as _api_pkg


def profile_summaries(*args, **kwargs):
    return _api_pkg.profile_summaries(*args, **kwargs)


def get_config(*args, **kwargs):
    return _api_pkg.get_config(*args, **kwargs)


def library_items(*args, **kwargs):
    return _api_pkg.library_items(*args, **kwargs)


def validate_item_id(*args, **kwargs):
    return _api_pkg.validate_item_id(*args, **kwargs)


def upstream_get(*args, **kwargs):
    return _api_pkg.upstream_get(*args, **kwargs)


def decode_asset_url(*args, **kwargs):
    return _api_pkg.decode_asset_url(*args, **kwargs)


def manifest_url(*args, **kwargs):
    return _api_pkg.manifest_url(*args, **kwargs)


def manifest_params(*args, **kwargs):
    return _api_pkg.manifest_params(*args, **kwargs)


def rewrite_manifest(*args, **kwargs):
    return _api_pkg.rewrite_manifest(*args, **kwargs)


def item_info(*args, **kwargs):
    return _api_pkg.item_info(*args, **kwargs)


def report_playback(*args, **kwargs):
    return _api_pkg.report_playback(*args, **kwargs)


def composite_cache_dir(*args, **kwargs):
    return _api_pkg.composite_cache_dir(*args, **kwargs)


def create_composite_session(*args, **kwargs):
    return _api_pkg.create_composite_session(*args, **kwargs)


def ensure_composite_running(*args, **kwargs):
    return _api_pkg.ensure_composite_running(*args, **kwargs)


def load_composite_session(*args, **kwargs):
    return _api_pkg.load_composite_session(*args, **kwargs)


def wait_for_composite_segment(*args, **kwargs):
    return _api_pkg.wait_for_composite_segment(*args, **kwargs)


def build_vod_playlist(*args, **kwargs):
    return _api_pkg.build_vod_playlist(*args, **kwargs)


def segment_count_for_duration(*args, **kwargs):
    return _api_pkg.segment_count_for_duration(*args, **kwargs)


api_bp = Blueprint('api_companion',__name__)

def _jellyfin_response(upstream, item_id, config):
    """Translate a Jellyfin response into a same-origin streaming response."""
    content_type = upstream.headers.get('Content-Type', 'application/octet-stream')
    is_manifest = 'mpegurl' in content_type.lower() or urlparse(upstream.url).path.lower().endswith('.m3u8')
    if is_manifest:
        try:
            body = rewrite_manifest(config, item_id, upstream.text, upstream.url)
        finally:
            upstream.close()
        return current_app.response_class(
            body, status=upstream.status_code,
            mimetype='application/vnd.apple.mpegurl')

    def generate():
        try:
            for chunk in upstream.iter_content(chunk_size=64 * 1024):
                if chunk:
                    yield chunk
        finally:
            upstream.close()

    response = Response(
        stream_with_context(generate()), status=upstream.status_code,
        content_type=content_type)
    for header in ('Content-Length', 'Content-Range', 'Accept-Ranges', 'Cache-Control', 'ETag'):
        if header in upstream.headers:
            response.headers[header] = upstream.headers[header]
    return response

@api_bp.route('/jellyfin/phase1/status')
def jellyfin_phase1_status():
    """Report whether the optional companion playback spike is configured."""
    try:
        profiles = profile_summaries()
        return api_success({'configured': bool(profiles), 'profiles': profiles})
    except JellyfinConfigError as e:
        return api_error(str(e), 500, code='jellyfin_configuration')


@api_bp.route('/jellyfin/library/<string:kind>')
def jellyfin_library(kind):
    """Expose sanitized library metadata without exposing Jellyfin credentials."""
    try:
        rows = library_items(
            get_config(request.args.get('profile', 'default')), kind,
            parent_id=request.args.get('parent_id'),
            search=request.args.get('search'),
            limit=request.args.get('limit', 200),
        )
        return api_success(rows)
    except (JellyfinConfigError, JellyfinProxyError) as e:
        return api_error(str(e), 400, code='jellyfin_request')
    except requests.RequestException as e:
        logger.warning('Jellyfin library request failed for %s: %s', kind, e)
        return api_error(
            'Jellyfin is unavailable', 502,
            code='jellyfin_unavailable', retryable=True,
        )


def _finite_companion_number(value, name, minimum=None, maximum=86400.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError('%s must be a number' % name)
    if not math.isfinite(number):
        raise ValueError('%s must be finite' % name)
    if minimum is not None and number < minimum:
        raise ValueError('%s must be at least %s' % (name, minimum))
    if maximum is not None and number > maximum:
        raise ValueError('%s is out of range' % name)
    return number


@api_bp.route('/companion/state/<string:reaction_id>', methods=['GET', 'POST', 'PUT', 'DELETE'])
def companion_state(reaction_id):
    """Read or mutate the durable Jellyfin pairing for one reaction."""
    if not reaction_id or len(reaction_id) > 50:
        return api_error('Invalid reaction video ID', 400)
    if request.method == 'GET':
        return api_success(get_companion_link(reaction_id))
    if request.method == 'DELETE':
        return api_success({'deleted': delete_companion_link(reaction_id)})

    try:
        payload = request.get_json(silent=True) or {}
        existing = get_companion_link(reaction_id)
        profile_id = payload.get('server_profile_id') or (
            existing and existing['server_profile_id']
        ) or 'default'
        item_id = payload.get('jellyfin_item_id') or (
            existing and existing['jellyfin_item_id']
        )
        if not item_id:
            return api_error('jellyfin_item_id is required', 400)
        validate_item_id(item_id)
        offset = _finite_companion_number(
            payload.get('sync_offset', existing and existing['sync_offset'] or 0),
            'sync_offset', minimum=-86400.0,
        )
        position = _finite_companion_number(
            payload.get(
                'reaction_position',
                existing and existing['reaction_position'] or 0,
            ),
            'reaction_position', minimum=0,
        )
        synced = payload.get('synced', existing['synced'] if existing else True)
        if not isinstance(synced, bool):
            return api_error('synced must be a boolean', 400)
        playback_event = payload.get('playback_event')
        if playback_event not in (None, 'progress', 'pause', 'stop', 'ended'):
            return api_error('Invalid Jellyfin playback event', 400)
        jellyfin_watched = payload.get('jellyfin_watched', False)
        if not isinstance(jellyfin_watched, bool):
            return api_error('jellyfin_watched must be a boolean', 400)

        con = get_connection()
        cur = con.cursor()
        try:
            cur.execute('SELECT 1 FROM videos WHERE id=%s', (reaction_id,))
            if not cur.fetchone():
                return api_error('Reaction video not found', 404)
        finally:
            cur.close()
            con.close()

        # Metadata validation is needed when a pairing is first created or its
        # item changes, but not for every coalesced progress update.
        config = get_config(profile_id)
        if (not existing or existing['jellyfin_item_id'] != item_id
                or existing['server_profile_id'] != profile_id):
            item_info(config, item_id)
        saved = save_companion_link(
            reaction_id, item_id, offset, position, synced,
            server_profile_id=profile_id,
        )
        if playback_event:
            try:
                report_playback(
                    config, item_id, max(0, position + offset),
                    watched=jellyfin_watched,
                )
            except (JellyfinProxyError, requests.RequestException) as e:
                # Jellyfin history is optional; never lose canonical VaultTube
                # progress because its secondary reporting endpoint is down.
                logger.warning(
                    'Optional Jellyfin progress report failed for %s: %s',
                    reaction_id, e,
                )
        return api_success(saved)
    except (ValueError, JellyfinConfigError, JellyfinProxyError) as e:
        return api_error(str(e), 400, code='jellyfin_request')
    except requests.RequestException as e:
        logger.warning('Companion item validation failed for %s: %s', reaction_id, e)
        return api_error(
            'Jellyfin is unavailable', 502,
            code='jellyfin_unavailable', retryable=True,
        )


@api_bp.route('/jellyfin/phase1/<string:item_id>/manifest.m3u8')
def jellyfin_phase1_manifest(item_id):
    """Relay an iPad-friendly Jellyfin HLS manifest without exposing its token."""
    upstream = None
    try:
        validate_item_id(item_id)
        config = get_config(request.args.get('profile', 'default'))
        upstream = upstream_get(
            config, manifest_url(config, item_id),
            params=manifest_params(config, item_id))
        return _jellyfin_response(upstream, item_id, config)
    except (JellyfinConfigError, JellyfinProxyError) as e:
        if upstream is not None:
            upstream.close()
        return api_error(str(e), 400, code='jellyfin_request')
    except requests.RequestException as e:
        if upstream is not None:
            upstream.close()
        logger.warning('Jellyfin manifest request failed for %s: %s', item_id, e)
        return api_error(
            'Jellyfin is unavailable', 502,
            code='jellyfin_unavailable', retryable=True,
        )


@api_bp.route('/jellyfin/phase1/<string:item_id>/asset/<string:encoded>')
def jellyfin_phase1_asset(item_id, encoded):
    """Relay an HLS child manifest or segment referenced by the master."""
    upstream = None
    try:
        validate_item_id(item_id)
        config = get_config(request.args.get('profile', 'default'))
        upstream_url = decode_asset_url(config, item_id, encoded)
        upstream = upstream_get(
            config, upstream_url,
            range_header=request.headers.get('Range'))
        return _jellyfin_response(upstream, item_id, config)
    except (JellyfinConfigError, JellyfinProxyError) as e:
        if upstream is not None:
            upstream.close()
        return api_error(str(e), 400, code='jellyfin_request')
    except requests.RequestException as e:
        if upstream is not None:
            upstream.close()
        logger.warning('Jellyfin asset request failed for %s: %s', item_id, e)
        return api_error(
            'Jellyfin is unavailable', 502,
            code='jellyfin_unavailable', retryable=True,
        )


@api_bp.route('/companion/composite', methods=['POST'])
def companion_composite_create():
    """Create an ephemeral side-by-side HLS session from captured positions."""
    try:
        payload = request.get_json(silent=True) or {}
        session_id, metadata = create_composite_session(
            payload.get('reaction_id'),
            payload.get('jellyfin_item_id'),
            payload.get('reaction_start'),
            payload.get('companion_start'),
            payload.get('server_profile_id', 'default'),
        )
        ensure_composite_running(session_id)
        return api_success({
            'session_id': session_id,
            'duration': metadata['duration'],
            'width': metadata['width'],
            'height': metadata['height'],
            'playlist': '/api/companion/composite/%s/playlist.m3u8' % session_id,
        })
    except CompositeBusyError as e:
        response, status = api_error(
            str(e), e.status, code=e.code, retryable=e.retryable,
        )
        response.headers['Retry-After'] = '5'
        return response, status
    except CompositeError as e:
        return api_error(
            str(e), e.status, code=e.code, retryable=e.retryable,
        )
    except (JellyfinConfigError, JellyfinProxyError) as e:
        return api_error(str(e), 400, code='jellyfin_request')
    except requests.RequestException as e:
        logger.warning('Composite Jellyfin metadata request failed: %s', e)
        return api_error(
            'Jellyfin is unavailable', 502,
            code='jellyfin_unavailable', retryable=True,
        )
    except Exception as e:
        logger.exception('Composite session creation failed')
        return api_error(str(e), 500, code='composite_internal')


@api_bp.route('/companion/composite/<string:session_id>/playlist.m3u8')
def companion_composite_playlist(session_id):
    try:
        metadata = ensure_composite_running(session_id)
        body = build_vod_playlist(metadata['duration'])
        if body is None:
            abort(404)
        return current_app.response_class(
            body, mimetype='application/vnd.apple.mpegurl')
    except HTTPException:
        raise
    except CompositeError as e:
        return api_error(
            str(e), e.status, code=e.code, retryable=e.retryable,
        )
    except Exception as e:
        logger.exception('Composite playlist failed for %s', session_id)
        return api_error(str(e), 500, code='composite_internal')


@api_bp.route('/companion/composite/<string:session_id>/seg_<string:segment>.ts')
def companion_composite_segment(session_id, segment):
    try:
        if not segment.isdigit():
            abort(404)
        index = int(segment)
        metadata = load_composite_session(session_id)
        total = segment_count_for_duration(metadata['duration'])
        if index < 0 or (total and index >= total):
            abort(404)
        path, _ = wait_for_composite_segment(
            session_id, index, timeout=_segment_wait_timeout())
        if not path:
            logger.warning('Composite segment %s unavailable for %s', index, session_id)
            return api_error(
                'Composite segment is not available', 503,
                code='composite_segment_unavailable', retryable=True,
            )
        cache_dir = os.path.realpath(composite_cache_dir(session_id))
        real_path = os.path.realpath(path)
        if not real_path.startswith(cache_dir + os.sep):
            abort(404)
        response = send_file(real_path, mimetype='video/MP2T', conditional=True)
        response.headers['Accept-Ranges'] = 'bytes'
        return response
    except HTTPException:
        raise
    except CompositeError as e:
        return api_error(
            str(e), e.status, code=e.code, retryable=e.retryable,
        )
    except Exception as e:
        logger.exception('Composite segment failed for %s/%s', session_id, segment)
        return api_error(str(e), 500, code='composite_internal')
