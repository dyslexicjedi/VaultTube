from flask import Blueprint,render_template,redirect

pages_bp = Blueprint('pages',__name__)


@pages_bp.route('/')
def home():
    return render_template('/index.html')

@pages_bp.route('/browse.html')
def browse():
    return render_template('/browse.html')

@pages_bp.route('/player.html')
def player():
    return render_template('/player.html')

@pages_bp.route("/queue.html")
def queue_page():
    return render_template('/queue.html')

#Old entry points for downloads/uploads; both live on the queue page now
@pages_bp.route("/download.html")
def download():
    return redirect('/queue.html', code=301)

@pages_bp.route("/channels.html")
def channels():
    return render_template("/channels.html")

@pages_bp.route("/creator.html")
def creator():
    return render_template("/creator.html")

@pages_bp.route("/search.html")
def search():
    return render_template("/search.html")

@pages_bp.route("/playlists.html")
def playlists():
    return render_template("/playlists.html")

@pages_bp.route("/playlist.html")
def playlist():
    return render_template("/playlist.html")

@pages_bp.route("/collections.html")
def collections():
    return render_template("/collections.html")

@pages_bp.route("/collection.html")
def collection():
    return render_template("/collection.html")

@pages_bp.route("/random.html")
def random():
    return render_template("/random.html")

@pages_bp.route("/stats.html")
def stats():
    return redirect('/storage.html', code=301)

@pages_bp.route("/storage.html")
def storage():
    return render_template("/storage.html")

@pages_bp.route("/observatory.html")
def observatory():
    return render_template("/observatory.html")

@pages_bp.route("/upload.html")
def upload():
    return redirect('/queue.html', code=301)
