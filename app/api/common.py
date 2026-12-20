import json
import logging
import os

from flask import jsonify

logger = logging.getLogger('api')

def parse_response(cur,con):
    if(not cur.rowcount):
        cur.close()
        con.close()
        return "[]"
    # serialize results into JSON
    row_headers=[x[0] for x in cur.description]
    rv = cur.fetchall()
    json_data=[]
    for result in rv:
        json_data.append(dict(zip(row_headers,result)))
    cur.close()
    con.close()
    # return the results!
    return json.dumps(json_data, indent=4, sort_keys=True, default=str)

def api_success(data=None):
    return jsonify({"success": True, "data": data})

def api_error(error, status_code=400, *, code=None, retryable=False):
    payload = {"success": False, "error": error}
    if code:
        payload["code"] = code
        payload["retryable"] = bool(retryable)
    return jsonify(payload), status_code

ALLOWED_SORT_COLUMNS = {
    'AddedAt', 'PublishedAt', 'v.AddedAt', 'v.PublishedAt',
    'v.timestamp', 'timestamp', 'v.title', 'title', 'v.watched', 'watched'
}
ALLOWED_DIRECTIONS = {'asc', 'desc'}

# Conservative, unmistakable adult-content terms used by Home's content
# selector.  Each fragment is wrapped in a non-word boundary by
# build_content_condition(), so (for example) "xxx" does not match
# "xxxlarge".
NSFW_TERM_PATTERNS = (
    r"nsfw",
    r"xxx",
    r"porn[[:alnum:]_]*",
    r"erotic[[:alnum:]_]*",
    r"hentai",
    r"onlyfans[[:alnum:]_]*",
    r"nude(s)?",
    r"nudity",
    r"naked",
    r"boobs?",
    r"tits?",
    r"puss(y|ies)",
    r"cocks?",
    r"dicks?",
    r"ass",
    r"bdsm",
    r"rule[[:space:]]*34",
    r"sex[[:space:]-]+(scene(s)?|tape|video)",
    r"(hardcore|explicit|oral|anal)[[:space:]]+sex",
    r"sexual[[:space:]]+content",
    r"blow[[:space:]-]*job",
    r"hand[[:space:]-]*job",
    r"deep[[:space:]-]*throat",
    r"cum[[:space:]-]*shot",
    r"gang[[:space:]-]*bang",
    r"masturbat(e|ed|es|ing|ion)",
    r"orgasm(s|ic)?",
)
NSFW_HASHTAG_PATTERNS = (
    r"#[[:alnum:]_]*nude[[:alnum:]_]*",
)
NSFW_CONTENT_REGEX = (
    r"((^|[^[:alnum:]_])("
    + "|".join(NSFW_TERM_PATTERNS)
    + r")([^[:alnum:]_]|$)|("
    + "|".join(NSFW_HASHTAG_PATTERNS)
    + r")([^[:alnum:]_]|$))"
)


def build_content_condition(mode, table_alias="v"):
    """Return a parameterized SQL predicate for a Home content mode.

    Unknown or absent modes deliberately return no predicate so existing API
    callers retain their historical unfiltered behavior.
    """
    if mode not in {"sfw", "nsfw"}:
        return "", ()

    match = (
        f"(LOWER(COALESCE({table_alias}.title, '')) REGEXP %s "
        f"OR LOWER(COALESCE({table_alias}.description, '')) REGEXP %s)"
    )
    if mode == "sfw":
        match = f"NOT {match}"
    return match, (NSFW_CONTENT_REGEX, NSFW_CONTENT_REGEX)


def parse_duration_to_seconds(duration_str):
    if not duration_str or duration_str == '0':
        return None
    try:
        parts = str(duration_str).split(':')
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
        elif len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1])
        elif len(parts) == 1:
            return int(parts[0])
    except (ValueError, TypeError):
        return None

def build_duration_condition(min_dur, max_dur):
    conditions = []
    if min_dur is not None:
        conditions.append(f"TIME_TO_SEC(v.length) >= {int(min_dur)}")
    if max_dur is not None:
        conditions.append(f"TIME_TO_SEC(v.length) <= {int(max_dur)}")
    return conditions

def _segment_wait_timeout():
    try:
        return max(1.0, float(os.environ.get('VAULTTUBE_TRANSCODE_SEGMENT_TIMEOUT', '30')))
    except ValueError:
        return 30.0
