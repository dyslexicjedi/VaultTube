from flask import Blueprint,request,jsonify
import json,os
from database import get_connection
from sources import SOURCE_RE,channel_source_sql
from .common import logger,parse_response,api_error,ALLOWED_SORT_COLUMNS,ALLOWED_DIRECTIONS,build_content_condition

api_bp = Blueprint('api_channels',__name__)

@api_bp.route('/channel/<string:channelid>/<string:page>')
def api_channel_videos(channelid, page):
    """Paged videos for a single channel, using the same row shape as
    /api/getvids so clients can reuse VTVideo decoding.

    Query parameters (all optional):
      - status:   all | unwatched | watched   (default: all)
      - sort:     any column allowed by getvids (default: PublishedAt)
      - direction: asc | desc                (default: desc)
    """
    try:
        logger.debug("Called Channel Videos %s %s", channelid, page)
        con = get_connection(logger)
        cur = con.cursor()
        page_num = int(page) if page.isdigit() else 0

        status = request.args.get('status', 'all').lower()
        if status == "unwatched":
            status_cond = "v.watched = 0"
        elif status == "watched":
            status_cond = "v.watched = 1"
        else:
            status_cond = ""

        safe_opt = request.args.get('sort', 'PublishedAt')
        safe_opt = safe_opt if safe_opt in ALLOWED_SORT_COLUMNS else 'PublishedAt'
        safe_direction = request.args.get('direction', 'desc')
        safe_direction = safe_direction if safe_direction in ALLOWED_DIRECTIONS else 'desc'

        where_clauses = ["v.channelId = %s"]
        if status_cond:
            where_clauses.append(status_cond)

        where_clause = "where " + " AND ".join(where_clauses)
        sql = f"select v.id,c.channelname as channel_name,v.channelId,v.json,v.filepath,v.AddedAt,v.PublishedAt,v.watched,v.`timestamp`,v.`length`,v.lastScanned,v.isDeleted,v.source,v.title,v.vcodec,v.acodec,v.container from {os.environ['VAULTTUBE_DBNAME']}.videos v left outer join {os.environ['VAULTTUBE_DBNAME']}.channels c on v.channelId = c.channelid {where_clause} order by {safe_opt} {safe_direction} limit 40 offset %s"

        cur.execute(sql, (channelid, page_num))
        return parse_response(cur, con)
    except Exception as e:
        logger.error("API Channel Videos Failed: %s" % e)
        return api_error(str(e), 500)

@api_bp.route('/channels/<string:page>')
def channels(page):
    try:
        logger.debug("Called Channels %s"%(page,))
        con = get_connection(logger)
        cur = con.cursor()
        page_num = int(page) if page.isdigit() else 0
        # order=activity sorts by most recent video (used by the home page rails)
        order_by = (
            "lastvidtime desc, channels.channelId"
            if request.args.get('order') == 'activity'
            else "channelname"
        )
        content_condition, content_params = build_content_condition(
            request.args.get('content', '').lower()
        )
        if content_condition:
            videos_join = (
                f"left outer join (select v.* from {os.environ['VAULTTUBE_DBNAME']}.videos v "
                f"where {content_condition}) videos "
                "on channels.channelId = videos.channelId"
            )
            having_clauses = ["coalesce(sum(videos.watched = 0),0) > 0"]
            params = list(content_params)
        else:
            # Keep the historical unfiltered join and aggregates for existing
            # callers when content is absent or invalid.
            videos_join = (
                "left outer join videos "
                "on channels.channelId = videos.channelId"
            )
            having_clauses = []
            params = []

        src = request.args.get('source')
        if src and SOURCE_RE.match(src):
            # Empty channels have no videos.source; fall back to the
            # channel's own source, then its ID shape (see sources.py)
            having_clauses.append("source = %s")
            params.append(src)
        having = (
            " having " + " AND ".join(having_clauses)
            if having_clauses
            else ""
        )
        cur.execute(
            f"select channels.channelid,channels.channelname,channels.json,channels.subscribed,count(videos.id) as vidcount,max(PublishedAt) as lastvidtime,coalesce(sum(videos.watched = 0),0) as unwatched,coalesce(max(videos.source), {channel_source_sql()}) as source from channels {videos_join} group by channels.channelId{having} order by {order_by} limit 40 offset %s;",
            (*params, page_num),
        )
        return parse_response(cur,con)
    except Exception as e:
        logger.error("API Channel Failed: %s"%e)
        return api_error(str(e), 500)

def _channel_description(jdata, channelid):
    """Best-effort channel description from stored channel JSON."""
    if not jdata:
        return None
    try:
        data = json.loads(jdata)
    except Exception:
        return None
    # YouTube channel JSON from the Data API
    try:
        desc = data['items'][0]['snippet']['description']
        if desc:
            return desc
    except Exception:
        pass
    # Patreon campaign JSON
    for key in ('creation_name', 'summary', 'name'):
        try:
            val = data['data']['attributes'][key]
            if val:
                return val
        except Exception:
            pass
    return None


def _channel_thumbnail_url(jdata, channelid):
    """Best-effort channel thumbnail URL from stored channel JSON."""
    if not jdata:
        return None
    try:
        data = json.loads(jdata)
    except Exception:
        return None
    # YouTube channel thumbnails
    try:
        thumbs = data['items'][0]['snippet']['thumbnails']
        for quality in ('high', 'medium', 'default'):
            if quality in thumbs and thumbs[quality].get('url'):
                return thumbs[quality]['url']
    except Exception:
        pass
    # Patreon campaign avatar / image
    try:
        attrs = data['data']['attributes']
        for key in ('avatar_photo_url', 'image_url', 'image_small_url'):
            if attrs.get(key):
                return attrs[key]
    except Exception:
        pass
    return None

@api_bp.route('/channel/<string:channelid>')
def api_channel(channelid):
    """Single channel row plus a derived link to the creator's page at the
    source (YouTube by UC-prefixed ID, Patreon from the stored campaign json,
    Reddit by author name)."""
    try:
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute("select channelname, subscribed, json, source, source_url from channels where channelid = %s;", (channelid,))
        row = cur.fetchone()
        name, subscribed, jdata, channel_source, subscribed_url = row if row else (None, None, None, None, None)

        source_url = None
        if channel_source:
            # Any-site channel: the subscribed URL, else the URL yt-dlp gave
            source_url = subscribed_url
            if not source_url:
                try:
                    source_url = json.loads(jdata).get('url')
                except Exception:
                    pass
        elif channelid.startswith('UC'):
            source_url = 'https://www.youtube.com/channel/' + channelid
        elif channelid.isdigit():
            try:
                url = json.loads(jdata)['data']['attributes']['url']
                if url:
                    source_url = url if url.startswith('http') else 'https://www.patreon.com' + url
            except Exception:
                pass
        elif channelid != 'unknown':
            cur.execute("select source from videos where channelId = %s order by AddedAt desc limit 1;", (channelid,))
            vrow = cur.fetchone()
            if vrow and vrow[0] == 'reddit':
                source_url = 'https://www.reddit.com/user/' + channelid

        cur.execute("select count(*) from videos where channelId = %s;", (channelid,))
        vidcount = cur.fetchone()[0]

        cur.close()
        con.close()
        return json.dumps({
            'channelid': channelid,
            'channelname': name,
            'subscribed': subscribed,
            'source_url': source_url,
            'source': channel_source,
            'description': _channel_description(jdata, channelid),
            'thumbnail_url': _channel_thumbnail_url(jdata, channelid),
            'video_count': int(vidcount),
        }, default=str)
    except Exception as e:
        logger.error("API Channel Info Failed: %s" % e)
        return api_error(str(e), 500)

@api_bp.route('/creator/<string:creator>/<string:page>')
def api_creator(creator,page):
    try:
        logger.debug("Called Creator %s %s"%(creator,page))
        con = get_connection(logger)
        cur = con.cursor()
        # Raw row offset, pre-multiplied by the caller like every other endpoint
        offset = int(page) if page.isdigit() else 0
        cur.execute(f"select v.id,c.channelname as channel_name,v.channelId,v.json,v.filepath,v.AddedAt,v.PublishedAt,v.watched,v.`timestamp`,v.`length`,v.lastScanned,v.isDeleted,v.source,v.title,v.vcodec,v.acodec,v.container from {os.environ['VAULTTUBE_DBNAME']}.videos v left outer join {os.environ['VAULTTUBE_DBNAME']}.channels c on v.channelId = c.channelid where v.channelId = %s order by v.PublishedAt desc limit 40 offset %s;", (creator, offset))
        return parse_response(cur,con)
    except Exception as e:
        logger.error("API Creator Failed: %s"%e)
        return api_error(str(e), 500)

@api_bp.route('/creator/count/<string:creator>')
def api_creator_count(creator):
    try:
        logger.debug("Called Creator Count %s"%(creator,))
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute("select count(*) from videos where channelId = %s;", (creator,))
        count = cur.fetchone()[0]
        cur.close()
        con.close()
        return jsonify({'count': count})
    except Exception as e:
        logger.error("API Creator Count Failed: %s"%e)
        return jsonify({'count': 0})
