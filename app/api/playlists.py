from flask import Blueprint
from database import get_connection
from .common import logger,parse_response,api_error

api_bp = Blueprint('api_playlists',__name__)

@api_bp.route('/playlists/<string:page>')
def playlists(page):
    try:
        logger.debug("Called Playlists %s"%(page,))
        con = get_connection(logger)
        cur = con.cursor()
        page_num = int(page) if page.isdigit() else 0
        cur.execute("select * from playlists order by playlistName desc limit 40 offset %s;",(page_num,))
        return parse_response(cur,con)
    except Exception as e:
        logger.error("API Playlists Failed: %s"%e)
        return api_error(str(e), 500)

@api_bp.route('/playlist/<string:playlist>/<string:page>')
def api_playlist(playlist,page):
    try:
        logger.debug("Called playlist %s %s"%(playlist,page))
        con = get_connection(logger)
        cur = con.cursor()
        page_num = int(page) if page.isdigit() else 0
        cur.execute("select videos.*,playlistName from videos left outer join pl2vid on videos.id = pl2vid.videoId left outer join playlists on pl2vid.playlistId = playlists.playlistId where pl2vid.playlistId = %s order by PublishedAt desc limit 40 offset %s;",(playlist,page_num))
        return parse_response(cur,con)
    except Exception as e:
        logger.error("API Playlist Failed: %s"%e)
        return api_error(str(e), 500)
