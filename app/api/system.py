from flask import Blueprint,request,jsonify,Response,stream_with_context
import csv,datetime,io,json,os
from database import checkdb,get_connection,export_video_rows,export_subscribed_channels,export_subscribed_playlists,export_pl2vid,export_tombstones,export_row_counts,export_collections,export_collection_items
from sponsorblock import get_segments,chapters_from_segments
from sources import label as source_label
import cookie_store
from transcoder import cache_stats
from sentinel import export_sentinel_data
from .common import logger,parse_response,api_success,api_error

api_bp = Blueprint('api_system',__name__)

@api_bp.route("/stats/video/count")
def get_video_count():
    try:
        logger.debug('Called Get_Video_Count')
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute("select count(*) from videos;")
        count = cur.fetchone()[0]
        cur.close()
        con.close()
        return str(count)
    except Exception as e:
        logger.error("API Video Count Failed: %s"%e)
        return api_error(str(e), 500)

@api_bp.route('/search/<string:searchtxt>/<string:page>')
def api_search(searchtxt,page):
    try:
        logger.debug("Called Search %s %s"%(searchtxt,page))
        con = get_connection(logger)
        cur = con.cursor()
        try:
            offset = int(page)
        except (ValueError, TypeError):
            offset = 0
        # Case-insensitive substring search over title + description. The
        # videos table is utf8mb4_bin (needed for case-sensitive YouTube IDs),
        # which makes both LIKE and FULLTEXT case-sensitive on these columns —
        # so "masters" never matched "Masters of the Air". Lowercasing both the
        # columns and the term sidesteps the binary collation. Escape LIKE
        # wildcards in the user input so % and _ are treated literally.
        term = searchtxt.lower().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        like = "%" + term + "%"
        cur.execute(
            "SELECT * FROM videos "
            "WHERE LOWER(title) LIKE %s OR LOWER(description) LIKE %s "
            "ORDER BY PublishedAt DESC LIMIT 40 OFFSET %s;",
            (like, like, offset)
        )
        return parse_response(cur,con)
    except Exception as e:
        logger.error("API Search Failed: %s"%e)
        return api_error(str(e), 500)

@api_bp.route("/checkdb")
def api_checkdb():
    return str(checkdb())

@api_bp.route("/health")
def api_health():
    """Liveness probe for the Docker HEALTHCHECK: one pooled SELECT 1
    (checkdb is too heavy to run every probe interval)."""
    try:
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute("SELECT 1")
        cur.fetchone()
        cur.close()
        con.close()
        return api_success({
            "revision": os.environ.get("VAULTTUBE_REVISION", "unknown"),
        })
    except Exception as e:
        logger.error("Health check failed: %s" % e)
        return api_error("unhealthy: %s" % e, 503)

def _cookie_token_ok():
    """Optional shared secret for the cookie endpoints (VAULTTUBE_COOKIE_TOKEN)."""
    token = os.environ.get('VAULTTUBE_COOKIE_TOKEN')
    if not token:
        return True
    return request.headers.get('Authorization', '') == 'Bearer ' + token


@api_bp.route('/cookies/youtube', methods=['GET'])
def youtube_cookie_status():
    """Age and sign-in state of the stored YouTube cookies (never values)."""
    if not _cookie_token_ok():
        return api_error('Invalid or missing token', 401)
    return jsonify({'success': True, 'data': cookie_store.youtube_cookie_status()})


@api_bp.route('/cookies/youtube', methods=['POST'])
def youtube_cookie_upload():
    """Replace the stored YouTube cookies with a Netscape cookies.txt, sent as
    the raw request body or a multipart ``cookies`` file. Cookies for other
    sites are discarded; takes effect on the next download, no restart."""
    if not _cookie_token_ok():
        return api_error('Invalid or missing token', 401)
    if (request.content_length or 0) > cookie_store.MAX_COOKIE_BYTES:
        return api_error('Cookie file too large', 413)
    upload = request.files.get('cookies')
    raw = upload.read() if upload else request.get_data()
    if len(raw) > cookie_store.MAX_COOKIE_BYTES:
        return api_error('Cookie file too large', 413)
    try:
        stats = cookie_store.save_youtube_cookies(raw.decode('utf-8', errors='replace'))
    except cookie_store.CookieFileError as e:
        return api_error(str(e), 400)
    except OSError as e:
        logger.error("Saving YouTube cookies failed: %s" % e)
        return api_error('Could not write cookie file: %s' % e, 500)
    return jsonify({'success': True, 'data': stats})

@api_bp.route("/segments/<string:vid>")
def api_segments(vid):
    """SponsorBlock skip segments for a YouTube video, plus any SponsorBlock
    community chapters. Fetched on first request and cached; see
    ``sponsorblock.get_segments``. Always returns lists (empty for
    non-YouTube or unknown videos)."""
    try:
        segments = get_segments(vid)
    except Exception as e:
        logger.error("API Segments Failed: %s" % e)
        segments = []
    return jsonify({
        "segments": [s for s in segments if s['action_type'] != 'chapter'],
        "chapters": chapters_from_segments(segments),
    })


@api_bp.route("/sources")
def api_sources():
    """Every source in the vault with its display label and video count,
    for the source filters (YouTube/Patreon/Reddit plus any-site sources)."""
    try:
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute(
            "select s, sum(n) from ("
            " select source as s, count(*) as n from videos group by source"
            " union all"
            " select source as s, 0 as n from channels where source is not null"
            ") x where s is not null group by s order by sum(n) desc, s")
        rows = cur.fetchall()
        cur.close()
        con.close()
        return jsonify([
            {"source": s, "label": source_label(s), "videos": int(n or 0)}
            for s, n in rows
        ])
    except Exception as e:
        logger.error("API Sources Failed: %s" % e)
        return api_error(str(e), 500)

@api_bp.route("/stats")
def api_stats():
    """Dashboard data."""
    try:
        data = {}
        con = get_connection(logger)
        cur = con.cursor()

        cur.execute("select count(*), coalesce(sum(watched=1),0), coalesce(sum(TIME_TO_SEC(`length`)),0), coalesce(round(avg(TIME_TO_SEC(`length`))),0) from videos")
        total, watched, total_seconds, avg_seconds = cur.fetchone()
        cur.execute("select count(*) from channels")
        channels = cur.fetchone()[0]
        cur.execute("select count(*) from playlists")
        playlists = cur.fetchone()[0]
        data['totals'] = {
            'videos': int(total), 'watched': int(watched), 'unwatched': int(total - watched),
            'total_seconds': int(total_seconds), 'avg_seconds': int(avg_seconds),
            'channels': int(channels), 'playlists': int(playlists),
        }

        # Deleted-at-source is only tracked for YouTube
        cur.execute("select coalesce(sum(isDeleted=1),0), count(*) from videos where source='youtube'")
        deleted, yt_total = cur.fetchone()
        data['deleted'] = {'deleted': int(deleted), 'youtube_total': int(yt_total)}

        cur.execute("select coalesce(source,'unknown'), count(*) from videos group by source order by count(*) desc")
        data['by_source'] = [[r[0], int(r[1])] for r in cur.fetchall()]

        cur.execute("select coalesce(c.channelname, v.channelId), count(*) as total, coalesce(sum(v.watched=0),0) from videos v left outer join channels c on v.channelId = c.channelid group by v.channelId order by total desc limit 10")
        data['top_channels'] = [[r[0], int(r[1]), int(r[2])] for r in cur.fetchall()]

        # Vault growth: videos added per week for the last 26 weeks, zero-filled
        cur.execute("select date(date_sub(AddedAt, interval weekday(AddedAt) day)) as wk, count(*) from videos where AddedAt >= date_sub(curdate(), interval 26 week) group by wk order by wk")
        weekly = {str(r[0]): int(r[1]) for r in cur.fetchall()}
        monday = datetime.date.today() - datetime.timedelta(days=datetime.date.today().weekday())
        data['added_per_week'] = [
            [str(monday - datetime.timedelta(weeks=i)), weekly.get(str(monday - datetime.timedelta(weeks=i)), 0)]
            for i in range(25, -1, -1)
        ]

        cur.execute("select case when TIME_TO_SEC(`length`) < 300 then 0 when TIME_TO_SEC(`length`) < 600 then 1 when TIME_TO_SEC(`length`) < 1800 then 2 when TIME_TO_SEC(`length`) < 3600 then 3 else 4 end as bucket, count(*) from videos where TIME_TO_SEC(`length`) > 0 group by bucket")
        buckets = {int(r[0]): int(r[1]) for r in cur.fetchall()}
        labels = ['Under 5 min', '5–10 min', '10–30 min', '30–60 min', 'Over 60 min']
        data['duration_buckets'] = [[labels[i], buckets.get(i, 0)] for i in range(5)]

        cur.close()
        con.close()
        return json.dumps(data, default=str)
    except Exception as e:
        logger.error("API Stats Error: %s"%e)
        return api_error(str(e), 500)

@api_bp.route("/storage")
def api_storage():
    """Disk-usage dashboard data: vault bytes by source/channel/week + transcode cache status."""
    try:
        data = {}
        con = get_connection(logger)
        cur = con.cursor()

        # Total vault bytes + video count
        cur.execute("select coalesce(sum(filesize),0), count(*) from videos")
        total_bytes, total_count = cur.fetchone()
        data['totals'] = {'bytes': int(total_bytes or 0), 'videos': int(total_count)}

        # Per-source breakdown (bytes + count), biggest source first
        cur.execute("select coalesce(source,'unknown'), coalesce(sum(filesize),0), count(*) from videos group by source order by sum(filesize) desc")
        data['by_source'] = [[r[0], int(r[1] or 0), int(r[2])] for r in cur.fetchall()]

        # Top channels by bytes (limit 10); join channels for display name.
        # 4th element is the channelId (for creator-page links), distinct from
        # the display name which may be the channelname or fall back to the ID.
        cur.execute("select coalesce(c.channelname, v.channelId), coalesce(sum(v.filesize),0), count(*), v.channelId from videos v left outer join channels c on v.channelId = c.channelid group by v.channelId order by sum(v.filesize) desc limit 10")
        data['top_channels'] = [[r[0], int(r[1] or 0), int(r[2]), r[3]] for r in cur.fetchall()]

        # Vault growth by bytes per week, last 26 weeks, zero-filled (mirrors api_stats added_per_week)
        cur.execute("select date(date_sub(AddedAt, interval weekday(AddedAt) day)) as wk, coalesce(sum(filesize),0) from videos where AddedAt >= date_sub(curdate(), interval 26 week) group by wk order by wk")
        weekly = {str(r[0]): int(r[1] or 0) for r in cur.fetchall()}
        monday = datetime.date.today() - datetime.timedelta(days=datetime.date.today().weekday())
        data['added_per_week_bytes'] = [
            [str(monday - datetime.timedelta(weeks=i)), weekly.get(str(monday - datetime.timedelta(weeks=i)), 0)]
            for i in range(25, -1, -1)
        ]

        cur.close()
        con.close()

        # Transcode cache (filesystem, not DB)
        cache = cache_stats()
        cache['cap_gb'] = round(cache['cap_bytes'] / (1024 ** 3), 1)
        data['cache'] = cache

        return json.dumps(data, default=str)
    except Exception as e:
        logger.error("API Storage Error: %s"%e)
        return api_error(str(e), 500)

@api_bp.route("/stats/video/unwatched")
def get_video_unwatched_count():
    try:
        logger.debug('Called Get_Video_Unwatched_Count')
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute("select count(*) from videos where watched = 0;")
        count = cur.fetchone()[0]
        cur.close()
        con.close()
        return str(count)
    except Exception as e:
        logger.error("API Unwatched Count Failed: %s"%e)
        return api_error(str(e), 500)

def _build_export_config():
    env = os.environ
    return {
        'vault_dir': env.get('VAULTTUBE_VAULTDIR'),
        'port': env.get('VAULTTUBE_PORT', '5000'),
        'dl_delay': env.get('VAULTTUBE_DL_DELAY', '30'),
        'dbpool': env.get('VAULTTUBE_DBPOOL', '8'),
        'transcode_cache_dir': env.get('VAULTTUBE_TRANSCODE_CACHE_DIR'),
        'transcode_ttl': env.get('VAULTTUBE_TRANSCODE_TTL', '86400'),
        'transcode_max_cache_gb': env.get('VAULTTUBE_TRANSCODE_MAX_CACHE_GB', '50'),
        'transcode_preset': env.get('VAULTTUBE_TRANSCODE_PRESET', 'veryfast'),
        'transcode_crf': env.get('VAULTTUBE_TRANSCODE_CRF', '23'),
        'max_concurrent_transcodes': env.get('VAULTTUBE_MAX_CONCURRENT_TRANSCODES', '1'),
        'transcode_segment_timeout': env.get('VAULTTUBE_TRANSCODE_SEGMENT_TIMEOUT', '30'),
        'proxy': env.get('VAULTTUBE_PROXY'),
        'deno_path': env.get('VAULTTUBE_DENOPATH'),
        'providers': {
            'youtube': {
                'api_key_configured': bool(env.get('VAULTTUBE_YTKEY')),
                'cookie_path': cookie_store.youtube_cookie_path(),
            },
            'patreon': {
                'cookie_path': env.get('VAULTTUBE_PATREONCOOKIE'),
            },
            'reddit': {
                'configured': all(env.get(k) for k in [
                    'VAULTTUBE_REDDIT_CLIENT_ID',
                    'VAULTTUBE_REDDIT_CLIENT_SECRET',
                    'VAULTTUBE_REDDIT_USERNAME',
                    'VAULTTUBE_REDDIT_PASSWORD',
                    'VAULTTUBE_REDDIT_USER_AGENT',
                ]),
            },
        },
    }


@api_bp.route('/export')
def api_export():
    include_json = request.args.get('include_json', '0') == '1'
    fmt = request.args.get('format', 'json').lower()

    ts = datetime.datetime.utcnow().strftime('%Y%m%d_%H%M%S')

    if fmt == 'csv':
        def generate_csv():
            buf = io.StringIO()
            writer = csv.writer(buf)
            cols = ['id', 'title', 'channelId', 'channelName', 'source',
                    'AddedAt', 'PublishedAt', 'watched', 'timestamp', 'length',
                    'filepath', 'vcodec', 'acodec', 'container', 'filesize',
                    'isDeleted', 'description']
            writer.writerow(cols)
            yield buf.getvalue()
            for row in export_video_rows(include_json=False):
                buf.seek(0)
                buf.truncate()
                writer.writerow([row.get(c) for c in cols])
                yield buf.getvalue()
        return Response(
            stream_with_context(generate_csv()),
            mimetype='text/csv',
            headers={'Content-Disposition': 'attachment; filename="vaulttube_export_%s.csv"' % ts},
        )

    def generate_json():
        counts = export_row_counts()
        meta = {
            'exported_at': datetime.datetime.utcnow().isoformat() + 'Z',
            'include_json': include_json,
            'counts': counts,
        }
        yield '{"meta":' + json.dumps(meta, default=str) + ',"catalog":['
        first = True
        for row in export_video_rows(include_json):
            if not first:
                yield ','
            yield json.dumps(row, default=str)
            first = False
        channels = export_subscribed_channels()
        playlists = export_subscribed_playlists()
        yield '],"subscriptions":' + json.dumps({'channels': channels, 'playlists': playlists}, default=str)
        yield ',"mappings":' + json.dumps(export_pl2vid(), default=str)
        yield ',"collections":' + json.dumps({
            'collections': export_collections(),
            'items': export_collection_items(),
        }, default=str)
        yield ',"tombstones":' + json.dumps(export_tombstones(), default=str)
        yield ',"sentinel":' + json.dumps(export_sentinel_data(), default=str)
        yield ',"config":' + json.dumps(_build_export_config(), default=str) + '}'

    return Response(
        stream_with_context(generate_json()),
        mimetype='application/json',
        headers={'Content-Disposition': 'attachment; filename="vaulttube_export_%s.json"' % ts},
    )
