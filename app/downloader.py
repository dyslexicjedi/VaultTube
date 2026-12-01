import os
import time
import threading
import logging
import providers
from providers import generic
from QueueObject import QueueObject
from flask import current_app
from database import insert_download_error, update_queue_status
from sentinel_rescue import rescue_queue_disposition

logger = logging.getLogger('downloader')

MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 60
# Pause between consecutive downloads so a long queue drain doesn't look like
# bot traffic to the source (which throttles or soft-blocks the cookie)
DOWNLOAD_DELAY_SECONDS = int(os.environ.get('VAULTTUBE_DL_DELAY', 30))

def get_error_type(error_msg):
    msg_lower = error_msg.lower()
    if 'not found' in msg_lower or '404' in msg_lower or 'content was not found' in msg_lower:
        return 'Content Not Found'
    elif ('timeout' in msg_lower or 'connection' in msg_lower or 'network' in msg_lower
          or '429' in msg_lower or 'too many requests' in msg_lower or 'throttl' in msg_lower
          or 'try again later' in msg_lower
          # YouTube occasionally serves a session whose format list has no
          # mp4/m4a and no muxed stream; a retry fetches a fresh format list
          # (providers/youtube.py classifies this wording as transient too)
          or 'requested format is not available' in msg_lower):
        return 'Network Error'
    elif 'cookie' in msg_lower or 'auth' in msg_lower or '403' in msg_lower:
        return 'Authentication Error'
    else:
        return 'Provider Error'

def get_provider_by_source(source):
    for provider in providers._providers:
        if provider.__name__ == 'providers.' + source:
            return provider
    return None

def handle_failure(qo, q, error_type, error_msg):
    """Retry transient failures up to MAX_ATTEMPTS; record permanent ones."""
    if error_type == 'Network Error' and qo.attempts + 1 < MAX_ATTEMPTS:
        qo.attempts += 1
        update_queue_status(qo.row_id, 'pending', error=error_msg, attempts=qo.attempts)
        logger.info("Retrying %s in %ds (attempt %d/%d)" % (qo.url, RETRY_DELAY_SECONDS, qo.attempts + 1, MAX_ATTEMPTS))
        timer = threading.Timer(RETRY_DELAY_SECONDS, q.put, args=(qo,))
        # Daemon, or a pending retry blocks interpreter shutdown (the queue row
        # is already back to 'pending', so the retry survives a restart anyway)
        timer.daemon = True
        timer.start()
    else:
        update_queue_status(qo.row_id, 'failed', error=error_msg, attempts=qo.attempts + 1)
        insert_download_error(qo.url, error_type, error_msg)

def start_dl_queue(app):
    logger.info("Starting Download Queue Process")
    q = app.config['queue']
    while 1:
        qo = q.get()  # blocks until an item is enqueued
        with app.app_context():
            disposition = rescue_queue_disposition(qo)
            if disposition == 'defer':
                timer = threading.Timer(1, q.put, args=(qo,))
                timer.daemon = True
                timer.start()
                continue
            if disposition == 'drop':
                update_queue_status(qo.row_id, 'cancelled')
                continue
            logger.info("Downloading %s" % qo.url)
            update_queue_status(qo.row_id, 'downloading')
            provider = providers.get_provider(qo.url)
            if not provider and generic.claims(qo.url):
                provider = generic
            if not provider and qo.source:
                provider = get_provider_by_source(qo.source)
            if provider:
                logger.info("*Dispatching to provider: %s" % provider.__name__)
                try:
                    if provider.download(qo):
                        logger.info("Download Successful")
                        update_queue_status(qo.row_id, 'done')
                    else:
                        logger.error("Error occurred during download")
                        handle_failure(qo, q, 'Provider Error', 'Download returned False')
                except Exception as e:
                    logger.error("Exception during download: %s" % e)
                    handle_failure(qo, q, get_error_type(str(e)), str(e))
            else:
                logger.error("No provider found for URL: %s" % qo.url)
                update_queue_status(qo.row_id, 'failed', error='No provider found for URL')
                insert_download_error(qo.url, 'Provider Error', 'No provider found for URL')
        # Only pace back-to-back items; a single add still starts instantly
        delay = qo.download_delay_seconds \
            if qo.download_delay_seconds is not None else DOWNLOAD_DELAY_SECONDS
        if delay and not q.empty():
            time.sleep(delay)
