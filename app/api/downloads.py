from flask import Blueprint,current_app,Response,request,jsonify
import json,os,queue as _queue,datetime
from providers.base import get_dl_status, get_cur_videoID, get_cur_videoTitle, get_status_copy, subscribe_sse, unsubscribe_sse, get_alerts
from backend import save_uploaded_video_metadata
from database import get_download_errors,clear_download_errors,delete_download_error
from QueueObject import QueueObject
from queue_utils import enqueue, queue_snapshot
import providers
from providers import generic
from .common import logger,api_success,api_error

api_bp = Blueprint('api_downloads',__name__)

@api_bp.route("/download/single", methods=["POST"])
def api_download():
    try:
        url = request.get_json(force=True).get('url', '').strip()
        if not url:
            return api_error("Missing URL", 400)
        source = "youtube"
        if len(url) == 11 and not url.startswith('http'):
            source = "youtube"
        elif url.startswith(('PL', 'LL', 'UL')):
            source = "youtube"
        elif url.startswith('UC'):
            source = "youtube"
        elif 'youtube.com' in url or 'youtu.be' in url:
            source = "youtube"
        elif providers.get_provider(url) is None and generic.claims(url):
            source = "generic"
        i = QueueObject(url, "", source, 0, "")
        enqueue(i, current_app.config["queue"])
        return api_success()
    except Exception as e:
        logger.error("API Download Failed: %s" % e)
        return api_error(str(e), 500)

@api_bp.route('/status/queue/')
def queue_status():
    data = {}
    data['dl_status'] = get_dl_status()
    data['queue_size'] = current_app.config['queue'].qsize()
    data['queue_value'] = [
        {'url': q.url}
        for q in queue_snapshot(current_app.config['queue'])
    ]
    data['cur_id'] = get_cur_videoID()
    data['cur_title'] = get_cur_videoTitle()

    # Add active or all current download statuses for youtube and optionally patreon
    status_copy = get_status_copy()
    data['active'] = [
        {'id': k, **v} for k, v in status_copy.items()
    ]

    return json.dumps(data, indent=4, sort_keys=True, default=str)

@api_bp.route('/status/alerts')
def status_alerts():
    """Current sticky alerts (e.g. expired YouTube cookies). Polled on page
    load so a freshly opened tab sees problems that occurred before it
    connected to the SSE stream. Live updates also arrive via /status/stream
    as ``{"type": "alert", ...}`` / ``{"type": "alert_clear", "id": ...}``."""
    return jsonify({'success': True, 'data': get_alerts()})

@api_bp.route('/status/stream')
def status_stream():
    """Server-Sent Events endpoint that pushes real-time download progress to clients.

    Events are JSON objects with a ``type`` field:
      - ``{"type": "progress", "id": "...", "title": "...", "progress": "50%", ...}``
      - ``{"type": "complete", "id": "..."}``

    A keepalive comment (``: keepalive``) is sent every 30 s so proxies and
    load-balancers do not terminate idle connections.
    """
    def generate():
        q = subscribe_sse()
        try:
            while True:
                try:
                    event = q.get(timeout=30)
                    yield f"data: {json.dumps(event)}\n\n"
                except _queue.Empty:
                    # SSE comment – ignored by clients, keeps the connection alive
                    yield ": keepalive\n\n"
        finally:
            unsubscribe_sse(q)

    return Response(
        generate(),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',   # prevent nginx from buffering the stream
        },
    )

@api_bp.route('/downloads/errors/')
def get_download_errors_api():
    try:
        errors = get_download_errors(50)
        data = []
        for err in errors:
            data.append({
                'id': err[0],
                'url': err[1],
                'error_type': err[2],
                'error_message': err[3],
                'created_at': str(err[4])
            })
        return json.dumps(data, indent=4, sort_keys=True, default=str)
    except Exception as e:
        logger.error("API Get Download Errors Failed: %s" % e)
        return json.dumps([])

@api_bp.route('/downloads/retry', methods=['POST'])
def retry_download_api():
    """Re-enqueue a failed URL. Optional 'id' removes the download_errors row
    once the URL is back in the queue."""
    try:
        body = request.get_json(force=True)
        url = (body.get('url') or '').strip()
        if not url:
            return api_error("Missing URL", 400)
        qo = QueueObject(url, "", body.get('source') or 'youtube', 0, "")
        enqueued = enqueue(qo, current_app.config["queue"])
        if body.get('id') is not None:
            delete_download_error(body["id"])
        return api_success({"enqueued": enqueued})
    except Exception as e:
        logger.error("API Retry Download Failed: %s" % e)
        return api_error(str(e), 500)

@api_bp.route('/downloads/errors/', methods=['DELETE'])
def clear_download_errors_api():
    try:
        clear_download_errors()
        return api_success()
    except Exception as e:
        logger.error("API Clear Download Errors Failed: %s" % e)
        return api_error(str(e), 500)

@api_bp.route("/upload/video", methods=["POST"])
def api_upload_video():
    try:
        video_file = request.files.get('videoFile')
        video_id = request.form.get('videoId', '').strip()
        title = request.form.get('title', '').strip()
        channel_id = request.form.get('channelId', '').strip()
        published_at_str = request.form.get('publishedAt', '').strip()
        source = request.form.get('source', 'youtube').strip().lower()

        if not video_file or not video_id or not title or not channel_id or not published_at_str:
            return "Missing required fields", 400

        # Both IDs become path components under the vault
        for component in (video_id, channel_id):
            if '/' in component or '\\' in component or component in ('.', '..'):
                return "Invalid videoId or channelId", 400

        try:
            published_at = datetime.datetime.strptime(published_at_str, "%Y-%m-%d")
        except Exception:
            return "Invalid published date format", 400

        # Save to vault directory
        vault_dir = os.environ['VAULTTUBE_VAULTDIR']
        file_path = os.path.join(vault_dir,channel_id, f"{video_id}.mp4")
        os.makedirs(os.path.dirname(file_path), exist_ok=True)

        # Ensure no overwrite, skip if exists
        if not os.path.exists(file_path):
            video_file.save(file_path)

        db_path = os.path.join(channel_id, f"{video_id}.mp4")
        # Save metadata & insert into DB via backend helper
        save_uploaded_video_metadata(video_id, file_path, title, channel_id, published_at,db_path,source)

        return "Upload successful", 200
    except Exception as e:
        logger.error(f"API Upload Video Failed: {e}")
        return "Internal server error", 500
