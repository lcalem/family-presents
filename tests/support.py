# coding: utf8
'''
Test helpers: the real app on a fake in-memory database (mongomock), plus a fake DNS and
fake websites so image downloads are tested without any network access.

Kept compatible with Python 3.6, the version the server runs.
'''
import hashlib
import html
import os
import re
import shutil
import socket
import sys
import tempfile
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, 'tests', 'fixtures')

# set up the environment before the app is imported: images (and the secret key) go to a throwaway folder
IMAGES_DIR = tempfile.mkdtemp(prefix='family-presents-tests-')
for _name in ('gift.png', 'surprise.png'):
    shutil.copy(os.path.join(ROOT, 'img', _name), IMAGES_DIR)
os.environ['IMAGES_DIR'] = IMAGES_DIR
for _var in ('SECRET_KEY', 'SECRET_KEY_FILE', 'IMAGE_FETCH_ALLOW_PRIVATE', 'ENV'):
    os.environ.pop(_var, None)
sys.path.insert(0, os.path.join(ROOT, 'src'))

import mongomock  # noqa: E402
import requests  # noqa: E402
from mongomock.collection import Collection  # noqa: E402

# the server runs pymongo 3, which still has the old Collection.insert()
if not hasattr(Collection, 'insert'):
    Collection.insert = lambda self, doc, *a, **kw: self.insert_one(doc).inserted_id

import routes  # noqa: E402
import security  # noqa: E402


def fixture_bytes(name):
    with open(os.path.join(FIXTURES, name), 'rb') as f:
        return f.read()


def md5(text):
    return hashlib.md5(text.encode('utf-8')).hexdigest()


# ------------------------------------------------------------------ browsing the site


def csrf(client):
    '''The CSRF token the site put in this browser's session (what the hidden form field contains).'''
    with client.session_transaction() as s:
        if not s.get('csrf_token'):
            s['csrf_token'] = security.new_csrf_token()
        return s['csrf_token']


def login(client, username, password, with_token=True, **kwargs):
    client.get('/')
    data = {'username': username, 'password': password}
    if with_token:
        data['csrf_token'] = csrf(client)
    return client.post('/login', data=data, **kwargs)


def logged_in(response):
    return response.status_code == 302 and response.headers['Location'].endswith('/home')


def message(response):
    '''The text of the message page (success or error).'''
    m = re.search(r'<p>([^<]*)</p>', response.get_data(as_text=True))
    return html.unescape(m.group(1).strip()) if m else ''


def login_errors(client):
    page = client.get('/').get_data(as_text=True)
    return [html.unescape(x) for x in re.findall(r'class="login-error">([^<]*)<', page)]


def user_id(db, username):
    return db.users.find_one({'username': username})['_id']


# ------------------------------------------------------------------ fake DNS and websites

PUBLIC_IP = '93.184.215.14'
FAKE_DNS = {
    'shop.example': PUBLIC_IP,
    'cdn.example': '2606:4700::1111',
    'www.google.com': '142.250.74.36',
    'router.example': '192.168.1.1',     # a public-looking name that points inside the home network
}


class FakeWeb(object):
    '''Stands in for requests.get. Pages are keyed by "host/path"; anything else can't be reached.'''

    def __init__(self):
        self.pages = {}
        self.requested = []

    def add(self, host_path, body=b'', status=200, content_type='', location=None, require_browser=False):
        self.pages[host_path] = dict(body=body, status=status, content_type=content_type, location=location,
                                     require_browser=require_browser)

    def get(self, url, headers=None, timeout=None, stream=False, allow_redirects=True):
        assert allow_redirects is False, 'redirects must be followed by hand, so each address gets checked'
        assert timeout, 'downloads must have a timeout'
        self.requested.append(url)
        parsed = urllib.parse.urlparse(url)
        page = self.pages.get('%s%s' % (parsed.netloc, parsed.path))
        if page is None:
            if any(key.startswith(parsed.netloc + '/') for key in self.pages):
                page = dict(body=b'not found', status=404, content_type='text/plain', location=None,
                            require_browser=False)
            else:
                raise requests.ConnectionError('cannot reach %s' % parsed.netloc)

        if page['require_browser'] and 'Mozilla' not in (headers or {}).get('User-Agent', ''):
            page = dict(page, status=403, body=b'forbidden')

        response = requests.models.Response()
        response.status_code = page['status']
        response.url = url
        response.headers = requests.structures.CaseInsensitiveDict()
        if page['content_type']:
            response.headers['Content-Type'] = page['content_type']
        if page['location']:
            response.headers['Location'] = page['location']
        response.encoding = 'utf-8'
        response._content = page['body']
        response._content_consumed = True  # lets iter_content() hand out the body above
        return response
