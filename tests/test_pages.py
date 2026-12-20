import pytest


_STANDALONE_PAGES = [
    '/',
    '/browse.html',
    '/queue.html',
    '/channels.html',
    '/playlists.html',
    '/collections.html',
    '/random.html',
    '/storage.html',
    '/observatory.html',
    '/search.html',
]


@pytest.mark.parametrize('path', _STANDALONE_PAGES)
def test_standalone_page_ok(client, path):
    response = client.get(path)
    assert response.status_code == 200


@pytest.mark.parametrize('path', [
    '/player.html',
    '/creator.html',
    '/playlist.html',
    '/collection.html',
])
def test_entity_page_renders_without_data(client, path):
    response = client.get(path)
    assert response.status_code == 200


@pytest.mark.parametrize('path', ['/download.html', '/upload.html'])
def test_legacy_queue_redirects(client, path):
    response = client.get(path)
    assert response.status_code == 301
    assert response.headers['Location'].endswith('/queue.html')


def test_stats_redirects_to_storage(client):
    # /stats.html is a permanent redirect to /storage.html (the stats template
    # was retired when stats moved onto the storage page).
    response = client.get('/stats.html')
    assert response.status_code == 301
    assert response.headers['Location'].endswith('/storage.html')
