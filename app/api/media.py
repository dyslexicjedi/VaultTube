from flask import Blueprint,current_app,send_file,abort
import io,os,subprocess,tempfile,threading
import requests
from werkzeug.exceptions import HTTPException
from database import get_connection
from .common import logger,api_error,_segment_wait_timeout
import api as _api_pkg


def source_path_for(*args, **kwargs):
    return _api_pkg.source_path_for(*args, **kwargs)


def generate_hls(*args, **kwargs):
    return _api_pkg.generate_hls(*args, **kwargs)


def touch_cache_access(*args, **kwargs):
    return _api_pkg.touch_cache_access(*args, **kwargs)


def note_segment_request(*args, **kwargs):
    return _api_pkg.note_segment_request(*args, **kwargs)


def get_transcode_cache_dir(*args, **kwargs):
    return _api_pkg.get_transcode_cache_dir(*args, **kwargs)


def get_duration(*args, **kwargs):
    return _api_pkg.get_duration(*args, **kwargs)


def build_vod_playlist(*args, **kwargs):
    return _api_pkg.build_vod_playlist(*args, **kwargs)


def segment_count_for_duration(*args, **kwargs):
    return _api_pkg.segment_count_for_duration(*args, **kwargs)


def wait_for_segment(*args, **kwargs):
    return _api_pkg.wait_for_segment(*args, **kwargs)


def transcode_key(*args, **kwargs):
    return _api_pkg.transcode_key(*args, **kwargs)


api_bp = Blueprint('api_media',__name__)

_thumbnail_inflight = set()
_thumbnail_inflight_lock = threading.Lock()

def _fetch_and_store_thumbnail(video_id):
    """On cache-miss: fetch the thumbnail from the appropriate source and persist it.
    Returns image bytes on success, None on failure (caller retries next request).
    An in-flight guard collapses concurrent requests for the same video to one fetch."""
    with _thumbnail_inflight_lock:
        if video_id in _thumbnail_inflight:
            return None
        _thumbnail_inflight.add(video_id)
    try:
        try:
            con = get_connection(logger)
            cur = con.cursor()
            cur.execute("SELECT source, filepath FROM videos WHERE id = %s", (video_id,))
            row = cur.fetchone()
            cur.close()
            con.close()
        except Exception as e:
            logger.error("Thumbnail lookup failed for %s: %s" % (video_id, e))
            return None

        if not row:
            return None

        source, filepath = row
        img = None

        if source == 'youtube':
            for quality in ('hqdefault', 'sddefault'):
                url = 'https://img.youtube.com/vi/%s/%s.jpg' % (video_id, quality)
                try:
                    r = requests.get(url, timeout=5)
                    # YouTube serves a tiny grey placeholder for missing/private videos
                    if r.status_code == 200 and len(r.content) > 5000:
                        img = r.content
                        break
                except Exception as e:
                    logger.debug("Thumbnail CDN miss %s/%s: %s" % (video_id, quality, e))
        elif filepath:
            fpath = os.path.join(os.environ['VAULTTUBE_VAULTDIR'], filepath.lstrip('/'))
            if os.path.exists(fpath):
                fd, out = tempfile.mkstemp(suffix='.jpg')
                os.close(fd)
                try:
                    rc = subprocess.call(
                        ['ffmpeg', '-y', '-i', fpath, '-ss', '00:00:01.000', '-vframes', '1', out],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                    )
                    if rc == 0 and os.path.exists(out):
                        with open(out, 'rb') as f:
                            img = f.read()
                except Exception as e:
                    logger.error("ffmpeg thumbnail failed for %s: %s" % (video_id, e))
                finally:
                    try:
                        os.unlink(out)
                    except OSError:
                        pass
            else:
                logger.debug("Thumbnail: no file on disk for %s (%s)" % (video_id, fpath))
        else:
            logger.debug("Thumbnail: no filepath in DB for %s" % video_id)

        if img:
            try:
                con = get_connection(logger)
                cur = con.cursor()
                # COALESCE ensures a racing NULL result never overwrites real bytes
                cur.execute(
                    "INSERT INTO images(id, image) VALUES(%s, %s) "
                    "ON DUPLICATE KEY UPDATE image = COALESCE(VALUES(image), image)",
                    (video_id, img)
                )
                con.commit()
                cur.close()
                con.close()
            except Exception as e:
                logger.error("Thumbnail store failed for %s: %s" % (video_id, e))

        return img
    finally:
        with _thumbnail_inflight_lock:
            _thumbnail_inflight.discard(video_id)

@api_bp.route('/images/<string:id>')
def imgid(id):
    try:
        logger.debug('Called Image ID: '+id)
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute("SELECT image FROM images WHERE id = %s", (id,))
        row = cur.fetchone()
        cur.close()
        con.close()

        if row is None or row[0] is None:
            # No row, or a NULL row left by a prior failed fetch — retry
            img = _fetch_and_store_thumbnail(id)
        else:
            img = row[0]

        if img:
            resp = send_file(io.BytesIO(img), mimetype='image/jpeg')
            resp.cache_control.no_cache = None
            resp.cache_control.public = True
            resp.cache_control.max_age = 30 * 86400
            resp.cache_control.immutable = True
            return resp

        # Fallback to placeholder (either fetch failed or sentinel NULL stored)
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute("SELECT image FROM images WHERE id = '-1'")
        result = cur.fetchone()
        cur.close()
        con.close()
        if not result or not result[0]:
            return "Image not found", 404
        resp = send_file(io.BytesIO(result[0]), mimetype='image/jpeg')
        resp.cache_control.no_cache = None
        resp.cache_control.public = True
        # Placeholder: keep it short so the real thumbnail shows up soon
        resp.cache_control.max_age = 300
        return resp
    except Exception as e:
        logger.error("API Image Failed: %s"%e)
        return "Image error", 500

@api_bp.route('/transcode/<string:video_id>/playlist.m3u8')
def transcode_playlist(video_id):
    """Return a stable VOD HLS playlist for video_id. Launches FFmpeg on demand.

    The playlist is synthesized from the source duration so it carries the
    full segment list, #EXT-X-PLAYLIST-TYPE:VOD and #EXT-X-ENDLIST from the
    very first request — even while the transcode is still in progress. This
    keeps HLS clients (AVPlayer) in VOD mode playing from seg_00000 instead of
    latching the live edge of an endless playlist (issue #24). Segments that
    aren't on disk yet block in the segment endpoint rather than 404-ing.
    """
    try:
        logger.debug('Called HLS playlist for: %s', video_id)
        source_path = source_path_for(video_id)
        if not source_path or not os.path.isfile(source_path):
            abort(404)

        # Kick off (or confirm) the encode so segments start being produced.
        cache_dir = generate_hls(video_id, source_path=source_path)
        if not cache_dir:
            abort(404)
        touch_cache_access(video_id)

        body = build_vod_playlist(get_duration(source_path))
        if body is not None:
            return current_app.response_class(
                body, mimetype='application/vnd.apple.mpegurl')

        # Duration unknown — fall back to FFmpeg's own (live) playlist.
        playlist_path = os.path.join(cache_dir, 'playlist.m3u8')
        if not os.path.exists(playlist_path):
            abort(404)
        return send_file(
            playlist_path,
            mimetype='application/vnd.apple.mpegurl',
            conditional=False,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error("HLS playlist failed for %s: %s", video_id, e)
        return api_error(str(e), 500)


@api_bp.route('/transcode/<string:video_id>/seg_<string:segment>.ts')
def transcode_segment(video_id, segment):
    """Serve a single HLS segment, blocking until it's produced if needed.

    The synthesized VOD playlist lists every segment up front, so clients will
    request segments the transcode hasn't reached yet. Rather than 404-ing
    instantly (which fails the AVPlayer item — issue #24), we long-poll until
    FFmpeg writes the segment, restarting the encode if it isn't running.
    A genuine out-of-range index or a timeout still 404s.
    """
    try:
        logger.debug('Called HLS segment %s for: %s', segment, video_id)
        if not segment.isdigit():
            abort(404)
        index = int(segment)
        cache_dir = get_transcode_cache_dir(video_id)
        seg_path = os.path.join(cache_dir, 'seg_%05d.ts' % index)
        real_cache = os.path.realpath(cache_dir)
        real_seg = os.path.realpath(seg_path)
        if not real_seg.startswith(real_cache + os.sep):
            abort(404)

        note_segment_request(video_id)
        touch_cache_access(video_id)

        # Fast path: already on disk.
        if not (os.path.isfile(real_seg) and os.path.getsize(real_seg) > 0):
            source_path = source_path_for(video_id)
            if not source_path or not os.path.isfile(source_path):
                abort(404)

            # Reject indices beyond the real end of the video.
            total = segment_count_for_duration(get_duration(source_path))
            if total and index >= total:
                abort(404)

            # Ensure an encode that will reach this segment is running (it may
            # have been reaped mid-session, or started past this point).
            generate_hls(video_id, source_path=source_path, start_index=index)

            timeout = _segment_wait_timeout()
            ready = wait_for_segment(
                cache_dir, index, transcode_key(video_id), timeout=timeout)
            if not ready:
                logger.warning(
                    "HLS segment %s timed out/unavailable for %s", index, video_id)
                abort(404)

        note_segment_request(video_id)
        touch_cache_access(video_id)
        resp = send_file(
            real_seg,
            mimetype='video/MP2T',
            conditional=True,
        )
        resp.headers['Accept-Ranges'] = 'bytes'
        return resp
    except HTTPException:
        raise
    except Exception as e:
        logger.error("HLS segment failed for %s/%s: %s", video_id, segment, e)
        return api_error(str(e), 500)

# Legacy transcoding endpoint removed; use /api/transcode/<id>/playlist.m3u8
@api_bp.route('/transcode/<path:videopath>')
def transcode_legacy(videopath):
    return api_error("Use /api/transcode/<video_id>/playlist.m3u8", 410)
