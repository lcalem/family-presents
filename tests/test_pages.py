# coding: utf8
'''Pages and the files they load.'''
import hashlib
import os
import re

from support import routes


def static_links(page):
    return dict(re.findall(r'''(?:href|src)="/static/([^"?]+)\?v=([0-9a-f]+)"''', page))


def test_css_and_js_links_change_when_the_file_does(client):
    '''After a deploy, browsers must fetch the new CSS / JS instead of reusing their saved copy.'''
    links = static_links(client.get('/home').get_data(as_text=True))
    for name in ('style.css', 'script.js'):
        with open(os.path.join(routes.app.static_folder, name), 'rb') as f:
            assert links.get(name) == hashlib.md5(f.read()).hexdigest()[:10]


def test_static_version_follows_file_content(tmp_path, monkeypatch):
    monkeypatch.setattr(routes.app, 'static_folder', str(tmp_path))
    css = tmp_path / 'style.css'
    css.write_text('a {}')
    first = routes.static_file_version('style.css')
    css.write_text('a { color: red }')  # different size, so seen as changed even within the same second
    assert routes.static_file_version('style.css') != first
    assert routes.static_file_version('missing.css') is None


def test_static_files_still_served(client):
    page = client.get('/home').get_data(as_text=True)
    version = static_links(page)['style.css']
    response = client.get('/static/style.css?v=' + version)
    assert response.status_code == 200 and b'.gift-card' in response.data


def test_login_page_css_is_versioned(new_client):
    assert 'style.css' in static_links(new_client().get('/').get_data(as_text=True))
