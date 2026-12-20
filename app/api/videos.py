from flask import Blueprint,request,jsonify
import json,os
from database import get_connection,update_video_codec_info,find_next_previous
from transcoder import get_codec_info,get_container_from_ext
from vault_paths import public_video_path,resolve_vault_path
from chapters import parse_chapters
from sponsorblock import cached_segments,chapters_from_segments
from .common import logger,parse_response,api_success,api_error,ALLOWED_SORT_COLUMNS,ALLOWED_DIRECTIONS,build_duration_condition,build_content_condition

api_bp = Blueprint('api_videos',__name__)

@api_bp.route('/getvids/<string:status>/<string:opt>/<string:direction>/<string:page>')
def getvids(status,opt,direction,page):
    try:
        logger.debug("Called Latest %s %s %s"%(opt,direction,page))
        con = get_connection(logger)
        cur = con.cursor()
        page_num = int(page) if page.isdigit() else 0
        
        if status == "unwatched":
            status_cond = "v.watched = 0"
        else:
            status_cond = ""
        
        safe_opt = opt if opt in ALLOWED_SORT_COLUMNS else 'PublishedAt'
        safe_direction = direction if direction in ALLOWED_DIRECTIONS else 'desc'
        
        where_clauses = []
        if status_cond:
            where_clauses.append(status_cond)
        
        channel_ids = request.args.getlist('channel_ids[]')
        single_channel = request.args.get('channelId', '').strip()
        if single_channel:
            channel_ids.append(single_channel)
        if channel_ids:
            channel_ids_safe = [cid for cid in channel_ids if cid]
            if channel_ids_safe:
                channel_placeholder = ','.join(['%s'] * len(channel_ids_safe))
                where_clauses.append(f"v.channelId IN ({channel_placeholder})")

        from_date = request.args.get('from_date', '').strip()
        to_date = request.args.get('to_date', '').strip()
        if from_date:
            where_clauses.append(f"v.PublishedAt >= %s")
        if to_date:
            where_clauses.append(f"v.PublishedAt <= %s")

        if request.args.get('deleted') == '1':
            where_clauses.append("v.isDeleted = 1")

        collection_id = request.args.get('collection', '').strip()
        if collection_id.isdigit():
            where_clauses.append(
                "EXISTS (SELECT 1 FROM collection2vid c2v "
                "WHERE c2v.video_id = v.id AND c2v.collection_id = %s)")

        min_duration = request.args.get('min_duration', '').strip()
        max_duration = request.args.get('max_duration', '').strip()
        min_dur_sec = int(min_duration) if min_duration and min_duration.isdigit() else None
        max_dur_sec = int(max_duration) if max_duration and max_duration.isdigit() else None
        duration_conditions = build_duration_condition(min_dur_sec, max_dur_sec)
        where_clauses.extend(duration_conditions)

        content_condition, content_params = build_content_condition(
            request.args.get('content', '').lower()
        )
        if content_condition:
            where_clauses.append(content_condition)
        
        where_clause = "where " + " AND ".join(where_clauses) if where_clauses else ""
        
        sql = f"select v.id,c.channelname as channel_name,v.channelId,v.json,v.filepath,v.AddedAt,v.PublishedAt,v.watched,v.`timestamp`,v.`length`,v.lastScanned,v.isDeleted,v.source,v.title,v.vcodec,v.acodec,v.container from {os.environ['VAULTTUBE_DBNAME']}.videos v left outer join {os.environ['VAULTTUBE_DBNAME']}.channels c on v.channelId = c.channelid {where_clause} order by {safe_opt} {safe_direction} limit 40 offset %s"
        
        params = []
        if channel_ids:
            params.extend(channel_ids_safe)
        if from_date:
            params.append(from_date)
        if to_date:
            params.append(to_date)
        if collection_id.isdigit():
            params.append(int(collection_id))
        params.extend(content_params)
        params.append(page_num)
        
        logger.debug("SQL: %s, Params: %s", sql, params)
        cur.execute(sql, tuple(params))
        return parse_response(cur,con)
    except Exception as e:
        logger.error("API Latest Failed: %s"%e)
        return api_error(str(e), 500)

@api_bp.route('/video/<string:id>')
def getVideo(id):
    try:
        logger.debug('Called Video ID: '+id)
        if(".mp4" in id):
            id = id.split(".")[0]
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute(f"select v.id,c.channelname as channel_name,v.channelId,v.json,v.filepath,v.AddedAt,v.PublishedAt,v.watched,v.`timestamp`,v.`length`,v.lastScanned,v.isDeleted,v.source,v.title,v.vcodec,v.acodec,v.container from {os.environ['VAULTTUBE_DBNAME']}.videos v left outer join {os.environ['VAULTTUBE_DBNAME']}.channels c on v.channelId = c.channelid where id = %s;",(id,))
        # serialize results into JSON
        row_headers=[x[0] for x in cur.description]
        rv = cur.fetchall()
        json_data=[]
        for result in rv:
            json_data.append(dict(zip(row_headers,result)))
        if not json_data:
            return api_error("Video not found", 404)
        json_data[0]['filepath'] = public_video_path(json_data[0]['filepath'])
        # Lazy backfill codec info if any field is missing
        v = json_data[0]
        if v.get('vcodec') is None or v.get('acodec') is None or v.get('container') is None:
            try:
                source_path = resolve_vault_path(v['filepath'])
                if os.path.isfile(source_path):
                    info = get_codec_info(source_path)
                    if not info['container']:
                        info['container'] = get_container_from_ext(source_path)
                    if info['vcodec'] or info['acodec']:
                        update_video_codec_info(id, info["vcodec"], info["acodec"], info["container"])
                        v['vcodec'] = info['vcodec']
                        v['acodec'] = info['acodec']
                        v['container'] = info['container']
            except Exception as e:
                logger.error("Lazy codec backfill failed for %s: %s", id, e)
        cur.close()
        con.close()
        # return the results!
        return json.dumps(json_data, indent=4, sort_keys=True, default=str)
    except Exception as e:
        logger.error("API Video Failed: %s"%e)
        return api_error(str(e), 500)

@api_bp.route("/watched/<string:id>")
def watched(id):
    try:
        logger.debug('Called Watched: '+id)
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute("Update videos set watched = 1 where id = %s;",(id,))
        cur.execute("Update videos set timestamp = 0 where id = %s;",(id,))
        con.commit()
        cur.close()
        con.close()
        return api_success()
    except Exception as e:
        logger.error("Mark Watched Failed: %s"%e)
        return api_error(str(e), 500)

@api_bp.route("/unwatched/<string:id>")
def unwatched(id):
    try:
        logger.debug('Called UnWatched: '+id)
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute("Update videos set watched = 0 where id = %s;",(id,))
        con.commit()
        cur.close()
        con.close()
        return api_success()
    except Exception as e:
        logger.error("Mark Unwatched Failed: %s"%e)
        return api_error(str(e), 500)

@api_bp.route("/set_timestamp/<string:ts>/<string:id>")
def set_timestamp(id,ts):
    try:
        logger.debug('Called Set Timestamp %s at %s'%(id,ts))
        ts = ts.split('.')[0]
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute("Update videos set timestamp = %s where id = %s;",(ts,id))
        con.commit()
        cur.close()
        con.close()
        return api_success()
    except Exception as e:
        logger.error("Set Timestamp Failed: %s"%e)
        return api_error(str(e), 500)

@api_bp.route("/list/resume/")
def list_resume():
    try:
        logger.debug("Called List Resume")
        con = get_connection(logger)
        cur = con.cursor()
        content_condition, content_params = build_content_condition(
            request.args.get('content', '').lower()
        )
        where_clauses = ["not v.timestamp = 0"]
        if content_condition:
            where_clauses.append(content_condition)
        where_clause = " AND ".join(where_clauses)
        cur.execute(
            f"select v.id,c.channelname as channel_name,v.channelId,v.json,v.filepath,v.AddedAt,v.PublishedAt,v.watched,v.`timestamp`,v.`length`,v.lastScanned,v.isDeleted,v.source,v.title,v.vcodec,v.acodec,v.container from {os.environ['VAULTTUBE_DBNAME']}.videos v left outer join {os.environ['VAULTTUBE_DBNAME']}.channels c on v.channelId = c.channelid where {where_clause} order by PublishedAt desc limit 40;",
            content_params,
        )
        return parse_response(cur,con)
    except Exception as e:
        logger.error("API List Resume Failed: %s"%e)
        return api_error(str(e), 500)

#Removed 11/20/25
# @api_bp.route('/unwatched/<string:opt>/<string:page>')
# def get_unwatched(opt,page):
#     try:
#         logger.debug("Called Unwatched %s %s"%(opt,page))
#         con = get_connection(logger)
#         cur = con.cursor()
        
#         # Get sort parameters from query string
#         sort_release = request.args.get('sort_release', 'desc')
#         sort_added = request.args.get('sort_added', 'desc')
        
#         # Validate sort parameters
#         if sort_release not in ['asc', 'desc']:
#             sort_release = 'desc'
#         if sort_added not in ['asc', 'desc']:
#             sort_added = 'desc'
        
#         if(opt == "PublishedAt"):
#             cur.execute("select v.id,c.channelname as channel_name,v.channelId,v.json,v.filepath,v.AddedAt,v.PublishedAt,v.watched,v.`timestamp`,v.`length`,v.lastScanned,v.isDeleted,v.source,v.title from {os.environ['VAULTTUBE_DBNAME']}.videos v left outer join {os.environ['VAULTTUBE_DBNAME']}.channels c on v.channelId = c.channelid where v.watched = 0 order by v.PublishedAt %s limit 40 offset %s;"%(sort_release, page))
#         elif(opt == "AddedAt"):
#             cur.execute("select v.id,c.channelname as channel_name,v.channelId,v.json,v.filepath,v.AddedAt,v.PublishedAt,v.watched,v.`timestamp`,v.`length`,v.lastScanned,v.isDeleted,v.source,v.title from {os.environ['VAULTTUBE_DBNAME']}.videos v left outer join {os.environ['VAULTTUBE_DBNAME']}.channels c on v.channelId = c.channelid where v.watched = 0 order by v.AddedAt %s limit 40 offset %s;"%(sort_added, page))
#         else:
#             cur.execute("select v.id,c.channelname as channel_name,v.channelId,v.json,v.filepath,v.AddedAt,v.PublishedAt,v.watched,v.`timestamp`,v.`length`,v.lastScanned,v.isDeleted,v.source,v.title from {os.environ['VAULTTUBE_DBNAME']}.videos v left outer join {os.environ['VAULTTUBE_DBNAME']}.channels c on v.channelId = c.channelid where v.watched = 0 order by v.PublishedAt %s limit 40 offset %s;"%(sort_release, page))
#         return parse_response(cur,con)
#     except Exception as e:
#         logger.error("API Unwatched Failed: %s"%e)
#         return "[]"

@api_bp.route("/watch_status/<string:vid>")
def watch_status(vid):
    try:
        logger.debug('Called Watch Status: '+vid)
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute("Select watched from videos where id = %s;",(vid,))
        row = cur.fetchone()
        cur.close()
        con.close()
        if row is None:
            return api_error("Video not found", 404)
        return str(row[0])
    except Exception as e:
        logger.error("Watch Status Failed: %s"%e)
        return api_error(str(e), 500)

@api_bp.route('/random')
def api_random():
    try:
        logger.debug("Called Random")
        con = get_connection(logger)
        cur = con.cursor()
        include_reddit = request.args.get('include_reddit', '0')
        if include_reddit == '1':
            cur.execute(f"select v.id,c.channelname as channel_name,v.channelId,v.json,v.filepath,v.AddedAt,v.PublishedAt,v.watched,v.`timestamp`,v.`length`,v.lastScanned,v.isDeleted,v.source,v.title,v.vcodec,v.acodec,v.container from {os.environ['VAULTTUBE_DBNAME']}.videos v left outer join {os.environ['VAULTTUBE_DBNAME']}.channels c on v.channelId = c.channelid order by RAND() LIMIT 40;")
        else:
            cur.execute(f"select v.id,c.channelname as channel_name,v.channelId,v.json,v.filepath,v.AddedAt,v.PublishedAt,v.watched,v.`timestamp`,v.`length`,v.lastScanned,v.isDeleted,v.source,v.title,v.vcodec,v.acodec,v.container from {os.environ['VAULTTUBE_DBNAME']}.videos v left outer join {os.environ['VAULTTUBE_DBNAME']}.channels c on v.channelId = c.channelid where v.source <> 'reddit' order by RAND() LIMIT 40;")
        return parse_response(cur,con)
    except Exception as e:
        logger.error("API Random Fail: %s"%e)
        return api_error(str(e), 500)

@api_bp.route("/up_next/<string:vid>")
def api_up_next(vid):
    """Ordered list of what to play after <vid>: unwatched videos from the same
    channel in series order (published after the current one first, then older
    ones newest-first), topped up with recent unwatched from other channels."""
    try:
        logger.debug("Called Up Next %s" % vid)
        try:
            limit = min(max(int(request.args.get('limit', 10)), 1), 25)
        except ValueError:
            limit = 10
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute("select channelId, PublishedAt from videos where id = %s;", (vid,))
        if not cur.rowcount:
            cur.close()
            con.close()
            return "[]"
        channel_id, published_at = cur.fetchone()
        cols = "v.id,c.channelname as channel_name,v.channelId,v.json,v.filepath,v.AddedAt,v.PublishedAt,v.watched,v.`timestamp`,v.`length`,v.lastScanned,v.isDeleted,v.source,v.title,v.vcodec,v.acodec,v.container"
        base = f"select {cols} from videos v left outer join channels c on v.channelId = c.channelid where v.watched = 0 and v.id != %s and "
        queries = [
            (base + "v.channelId = %s and v.PublishedAt > %s order by v.PublishedAt asc limit %s;", (vid, channel_id, published_at, limit)),
            (base + "v.channelId = %s and v.PublishedAt <= %s order by v.PublishedAt desc limit %s;", (vid, channel_id, published_at, limit)),
            (base + "v.channelId != %s order by v.PublishedAt desc limit %s;", (vid, channel_id, limit)),
        ]
        results = []
        seen = {vid}
        for sql, params in queries:
            if len(results) >= limit:
                break
            cur.execute(sql, params)
            headers = [x[0] for x in cur.description]
            for row in cur.fetchall():
                item = dict(zip(headers, row))
                if item['id'] in seen or len(results) >= limit:
                    continue
                seen.add(item['id'])
                results.append(item)
        cur.close()
        con.close()
        return json.dumps(results, indent=4, sort_keys=True, default=str)
    except Exception as e:
        logger.error("API Up Next Failed: %s" % e)
        return "[]"

@api_bp.route("/chapters/<string:vid>")
def api_chapters(vid):
    """Parsed chapter markers for a video, derived from its stored description.

    Returns ``{"chapters": [{"start": <seconds>, "title": <str>}, ...]}``.
    Always returns a list (empty when the description has no parseable
    chapters, or the video doesn't exist) so the player's single code path
    is a graceful no-op for non-YouTube / chapter-less sources. See
    ``chapters.parse_chapters`` for the parsing rules.
    """
    try:
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute("select description, json from videos where id = %s;", (vid,))
        row = cur.fetchone()
        cur.close()
        con.close()
        description = row[0] if row else None
        chapters = parse_chapters(description)
        if not chapters and row:
            # Any-site downloads store yt-dlp's chapter list in the json
            try:
                stored = json.loads(row[1]).get('chapters')
            except Exception:
                stored = None
            if isinstance(stored, list) and len(stored) >= 2:
                chapters = [c for c in stored if isinstance(c, dict) and 'start' in c]
        if not chapters and row:
            # Fall back to SponsorBlock community chapters, cache only; the
            # player's /api/segments call is what fetches them.
            chapters = chapters_from_segments(cached_segments(vid))
        return jsonify({"chapters": chapters})
    except Exception as e:
        logger.error("API Chapters Failed: %s" % e)
        return jsonify({"chapters": []})

@api_bp.route("/find_next_previous/<string:vid>")
def api_fnp(vid):
    try:
        logger.debug("Called FNP")
        ret = find_next_previous(vid)
        return json.dumps(ret, indent=4, sort_keys=True, default=str)
    except Exception as e:
        logger.error("API FNP Fail: %s"%e)
        return api_error(str(e), 500)

@api_bp.route("/delete/<string:vid>")
def api_delete(vid):
    try:
        con = get_connection(logger)
        cur = con.cursor()
        cur.execute("select filepath from videos where id = %s",(vid,))
        row = cur.fetchone()
        if row is None:
            cur.close()
            con.close()
            return api_error("Video not found", 404)
        filepath = row[0]
        # DB stores the path relative to the vault root (with a leading slash)
        filepath = os.path.join(os.environ['VAULTTUBE_VAULTDIR'], filepath.lstrip('/'))
        try:
            os.remove(filepath)
        except Exception as e:
            logger.error("API Delete File Missing: %s"%e)
        cur.execute("Delete from videos where id = %s",(vid,))
        cur.execute("Delete from images where id = %s",(vid,))
        cur.execute("Insert ignore into IgnoreVid(id) values(%s)",(vid,))
        con.commit()
        cur.close()
        con.close()
        logger.info("Deleted Video %s"%vid)
        return api_success()
    except Exception as e:
        logger.error("API Delete: %s"%e)
        return api_error(str(e), 500)
