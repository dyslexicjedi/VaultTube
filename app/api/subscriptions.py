from flask import Blueprint,request,jsonify
import os
import requests
from backend import process_channel
from database import get_connection,insert_playlist
import providers
from providers import generic
from .common import logger,api_success,api_error

api_bp = Blueprint('api_subscriptions',__name__)

@api_bp.route("/sub_status/<string:type>/<string:value>")
def sub_status(type,value):
    try:
        logger.debug('Called Sub_status: %s %s'%(type,value))
        con = get_connection(logger)
        cur = con.cursor()
        if(type == "channel"):
            cur.execute("Select subscribed from channels where channelid = %s;",(value,))
            if(not cur.rowcount):
                logger.error("sub_status: Channel not found")
                process_channel("/videos/"+value)
                data = ""
            else:
                data = cur.fetchone()[0]
        elif(type == "playlist"):
            cur.execute("Select subscribed from playlists where playlistId = %s;",(value,))
            if(not cur.rowcount):
                logger.error("sub_status: playlist not found")
                data = ""
            else:
                data = cur.fetchone()[0]
        con.commit()
        cur.close()
        con.close()
        # return the results!
        return str(data)
    except Exception as e:
        logger.error("sub_status Failed: %s"%e)
        return api_error(str(e), 500)

@api_bp.route("/subscribe/<string:type>/<string:value>")
def api_subscribe(type,value):
    ret = False
    try:
        con = get_connection(logger)
        cur = con.cursor()
        if(type == "playlist"):
            logger.debug('Called Playlist Subscribe: '+value)
            cur.execute("Select * from playlists where playlistId = %s",(value,))
            if(not cur.rowcount):
                plinfo = get_playlist_info(value)
                insert_playlist(plinfo)
                ret = True
            else:
                cur.execute("Update playlists set subscribed = 1 where playlistId = %s;",(value,))
                ret = True
        elif(type == "channel"):
            logger.debug('Called Channel Subscribe: '+value)
            cur.execute("Update channels set subscribed = 1 where channelid = %s;",(value,))
            ret = True
        con.commit()
        cur.close()
        con.close()
        return api_success(ret)
    except Exception as e:
        logger.error("Playlist Subscribe Failed: %s"%e)
        return api_error(str(e), 500)

@api_bp.route("/subscribe/url", methods=["POST"])
def api_subscribe_url():
    """Subscribe to a channel or playlist on any site yt-dlp supports.
    Body: {"url": ..., "backfill": bool}. Without backfill only uploads from
    now on are downloaded."""
    body = request.get_json(force=True, silent=True) or {}
    url = (body.get('url') or '').strip()
    if not url:
        return api_error("Missing URL", 400)
    if providers.get_provider(url) is not None or not generic.claims(url):
        return api_error("Subscribe by URL works for sites without their own "
                         "provider; use the channel page for YouTube/Patreon", 400)
    try:
        channel_id, name = generic.subscribe(url, backfill=bool(body.get('backfill')))
        return jsonify({"success": True, "channelid": channel_id, "channelname": name})
    except Exception as e:
        logger.error("URL Subscribe Failed: %s" % e)
        return api_error("Couldn't read that channel: %s" % e, 400)

@api_bp.route("/unsubscribe/<string:type>/<string:value>")
def api_unsubscribe(type,value):
    try:
        con = get_connection(logger)
        cur = con.cursor()
        if(type == "playlist"):
            logger.debug('Called Playlist Unsubscribe: '+value)
            cur.execute("Update playlists set subscribed = 0 where playlistId = %s;",(value,))
        elif(type == "channel"):
            logger.debug('Called Channel Unsubscribe: '+value)
            cur.execute("Update channels set subscribed = 0 where channelid = %s;",(value,))
        con.commit()
        cur.close()
        con.close()
        return api_success()
    except Exception as e:
        logger.error("Playlist Unsubscribe Failed: %s"%e)
        return api_error(str(e), 500)

def get_playlist_info(playlistid):
    try:
        curl = "https://www.googleapis.com/youtube/v3/playlists?part=snippet,contentDetails&id=%s&key=%s" % (playlistid, os.environ['VAULTTUBE_YTKEY'])
        r = requests.get(curl, timeout=30)
        retj = r.json()
        r.close()
        return retj
    except Exception as e:
        logger.error("Failed to get playlist info: %s" % e)
