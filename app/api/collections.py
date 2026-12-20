from flask import Blueprint,request,jsonify
import os
from database import get_connection, create_collection, rename_collection, delete_collection, get_collections, get_video_collections, add_video_to_collection, remove_video_from_collection
from .common import logger,parse_response,api_success,api_error

api_bp = Blueprint('api_collections',__name__)

# ---- Collections: user-created local lists (Watch Later / Favorites are
# seeded system rows). Row shape matches /api/getvids so VT.render works. ----

COLLECTION_SORTS = {
    'added_desc': 'c2v.added_at DESC',
    'added_asc': 'c2v.added_at ASC',
    'published_desc': 'v.PublishedAt DESC',
    'published_asc': 'v.PublishedAt ASC',
}

def _collection_row(cid):
    con = get_connection(logger)
    cur = con.cursor()
    cur.execute("SELECT id, name, is_system FROM collections WHERE id = %s", (cid,))
    row = cur.fetchone()
    cur.close()
    con.close()
    if not row:
        return None
    return {'id': row[0], 'name': row[1], 'is_system': bool(row[2])}

@api_bp.route('/collections/<string:page>')
def api_collections(page):
    try:
        page_num = int(page) if page.isdigit() else 0
        rows = get_collections(offset=page_num, limit=40)
        data = [
            {'id': r[0], 'name': r[1], 'is_system': bool(r[2]),
             'created_at': str(r[3]), 'video_count': int(r[4]),
             'cover_video': r[5]}
            for r in rows
        ]
        return jsonify(data)
    except Exception as e:
        logger.error("API Collections Failed: %s" % e)
        return api_error(str(e), 500)

@api_bp.route('/collections', methods=['POST'])
def api_create_collection():
    try:
        body = request.get_json(silent=True) or {}
        name = (body.get('name') or '').strip()
        if not name:
            return api_error("A collection name is required", 400)
        if len(name) > 200:
            return api_error("Collection name too long (max 200)", 400)
        cid = create_collection(name)
        if cid == 'duplicate':
            return api_error("A collection with that name already exists", 409)
        if not isinstance(cid, int):
            return api_error("Could not create collection", 500)
        return api_success({'id': cid, 'name': name})
    except Exception as e:
        logger.error("API Create Collection Failed: %s" % e)
        return api_error(str(e), 500)

@api_bp.route('/collection/<int:cid>', methods=['PATCH'])
def api_rename_collection(cid):
    try:
        coll = _collection_row(cid)
        if coll is None:
            return api_error("Collection not found", 404)
        if coll['is_system']:
            return api_error("System collections cannot be renamed", 403)
        body = request.get_json(silent=True) or {}
        name = (body.get('name') or '').strip()
        if not name:
            return api_error("A collection name is required", 400)
        if len(name) > 200:
            return api_error("Collection name too long (max 200)", 400)
        result = rename_collection(cid, name)
        if result == 'duplicate':
            return api_error("A collection with that name already exists", 409)
        if result is not True:
            return api_error("Could not rename collection", 500)
        return api_success({'id': cid, 'name': name})
    except Exception as e:
        logger.error("API Rename Collection Failed: %s" % e)
        return api_error(str(e), 500)

@api_bp.route('/collection/<int:cid>', methods=['DELETE'])
def api_delete_collection(cid):
    try:
        coll = _collection_row(cid)
        if coll is None:
            return api_error("Collection not found", 404)
        if coll['is_system']:
            return api_error("System collections cannot be deleted", 403)
        delete_collection(cid)
        return api_success()
    except Exception as e:
        logger.error("API Delete Collection Failed: %s" % e)
        return api_error(str(e), 500)

@api_bp.route('/collection/<int:cid>/<string:page>')
def api_collection_videos(cid, page):
    """Paged videos in a collection; same row shape as /api/getvids."""
    try:
        page_num = int(page) if page.isdigit() else 0
        sort_key = request.args.get('sort', 'added_desc')
        order_by = COLLECTION_SORTS.get(sort_key, COLLECTION_SORTS['added_desc'])
        con = get_connection(logger)
        cur = con.cursor()
        cols = ("v.id,c.channelname as channel_name,v.channelId,v.json,v.filepath,"
                "v.AddedAt,v.PublishedAt,v.watched,v.`timestamp`,v.`length`,"
                "v.lastScanned,v.isDeleted,v.source,v.title,v.vcodec,v.acodec,v.container")
        sql = (f"select {cols} from {os.environ['VAULTTUBE_DBNAME']}.collection2vid c2v "
               f"join {os.environ['VAULTTUBE_DBNAME']}.videos v on v.id = c2v.video_id "
               f"left outer join {os.environ['VAULTTUBE_DBNAME']}.channels c on v.channelId = c.channelid "
               f"where c2v.collection_id = %s order by {order_by} limit 40 offset %s")
        cur.execute(sql, (cid, page_num))
        return parse_response(cur, con)
    except Exception as e:
        logger.error("API Collection Videos Failed: %s" % e)
        return api_error(str(e), 500)

@api_bp.route('/collection/<int:cid>/info')
def api_collection_info(cid):
    try:
        coll = _collection_row(cid)
        if coll is None:
            return api_error("Collection not found", 404)
        return api_success(coll)
    except Exception as e:
        logger.error("API Collection Info Failed: %s" % e)
        return api_error(str(e), 500)

@api_bp.route('/collection/<int:cid>/videos', methods=['POST'])
def api_collection_add_video(cid):
    try:
        body = request.get_json(silent=True) or {}
        vid = (body.get('video_id') or '').strip()
        if not vid:
            return api_error("video_id is required", 400)
        if _collection_row(cid) is None:
            return api_error("Collection not found", 404)
        if not add_video_to_collection(cid, vid):
            return api_error("Video not found", 404)
        return api_success({'collection_id': cid, 'video_id': vid})
    except Exception as e:
        logger.error("API Collection Add Video Failed: %s" % e)
        return api_error(str(e), 500)

@api_bp.route('/collection/<int:cid>/videos/<string:vid>', methods=['DELETE'])
def api_collection_remove_video(cid, vid):
    try:
        if _collection_row(cid) is None:
            return api_error("Collection not found", 404)
        removed = remove_video_from_collection(cid, vid)
        return api_success({'removed': removed})
    except Exception as e:
        logger.error("API Collection Remove Video Failed: %s" % e)
        return api_error(str(e), 500)

@api_bp.route('/video/<string:vid>/collections')
def api_video_collections(vid):
    """Collections currently containing this video (for save menus)."""
    try:
        memberships = get_video_collections(vid)
        return api_success([{'id': r[0], 'name': r[1]} for r in memberships])
    except Exception as e:
        logger.error("API Video Collections Failed: %s" % e)
        return api_error(str(e), 500)
