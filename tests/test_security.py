# coding: utf8
'''Security behaviour: passwords, sessions, CSRF, links, participations, private addresses, manage_users.py.'''
import getpass
import os
import stat

import pytest

import manage_users
from support import csrf, login, login_errors, logged_in, md5, message, routes, security, user_id

GIFT_FORM = {'title': 'Test', 'price': '10', 'location': '', 'link': '', 'image': '', 'notes': ''}


def stored_password(db, username):
    return db.users.find_one({'username': username})['password']


# ------------------------------------------------------------------ passwords

def test_old_md5_hashes_get_wrapped_without_anyone_logging_in(db, new_client):
    assert all(security.is_legacy_md5(u['password']) for u in db.users.find())
    c = new_client()
    for _ in range(5):
        c.get('/')  # each request wraps one old hash
    assert all(u['password'].startswith('md5+pbkdf2:sha256:600000$') for u in db.users.find())


def test_login_with_wrapped_hash_then_switch_to_pbkdf2(db, new_client):
    c = new_client()
    for _ in range(5):
        c.get('/')
    assert logged_in(login(c, 'moi', 'moi'))
    assert stored_password(db, 'moi').startswith('pbkdf2:sha256:600000$')
    c.get('/logout')
    assert logged_in(login(c, 'moi', 'moi'))


def test_login_with_a_not_yet_wrapped_md5_hash(db, new_client, monkeypatch):
    monkeypatch.setattr(routes, '_legacy_hashes_upgraded', True)  # the background upgrade hasn't reached bob yet
    assert stored_password(db, 'bob') == md5('bob')
    assert logged_in(login(new_client(), 'bob', 'bob'))
    assert stored_password(db, 'bob').startswith('pbkdf2:')


def test_same_error_for_wrong_password_and_unknown_user(new_client):
    c1, c2 = new_client(), new_client()
    assert not logged_in(login(c1, 'alice', 'wrong'))
    assert not logged_in(login(c2, 'nobody', 'x'))
    assert login_errors(c1) == login_errors(c2) == ['Identifiant ou mot de passe incorrect.']


def test_login_throttled_after_10_failures(db, new_client):
    c = new_client()
    for i in range(10):
        login(c, 'alice', 'wrong%d' % i)
    assert not logged_in(login(c, 'alice', 'alice'))  # even the right password is refused for now
    assert 'Trop de tentatives' in ' '.join(login_errors(c))
    assert logged_in(login(new_client(), 'moi', 'moi'))  # other accounts aren't affected
    db.login_failures.delete_many({})  # as if the 15 minutes had passed
    assert logged_in(login(new_client(), 'alice', 'alice'))


# ------------------------------------------------------------------ sessions, cookies, secret key, headers

def test_session_cookie_flags(new_client):
    cookie = login(new_client(), 'moi', 'moi').headers.get('Set-Cookie', '')
    assert 'HttpOnly' in cookie and 'SameSite=Lax' in cookie
    assert 'Secure' not in cookie  # plain http (local preview): a Secure cookie would break login


def test_secure_cookie_behind_https_proxy(new_client):
    response = login(new_client(), 'moi', 'moi', headers={'X-Forwarded-Proto': 'https'})
    assert 'Secure' in response.headers.get('Set-Cookie', '')


def test_secret_key_kept_in_a_private_file():
    key_file = os.path.join(routes.IMAGES_DIR, '.secret_key')
    assert os.path.exists(key_file)
    assert stat.S_IMODE(os.stat(key_file).st_mode) == 0o600
    assert routes.load_secret_key() == routes.app.secret_key  # same key after a restart: nobody gets logged out


def test_security_headers(client):
    headers = client.get('/home').headers
    assert headers.get('X-Frame-Options') == 'DENY'
    assert headers.get('X-Content-Type-Options') == 'nosniff'
    assert headers.get('Referrer-Policy') == 'same-origin'
    assert "frame-ancestors 'none'" in headers.get('Content-Security-Policy', '')


def test_logout_clears_the_session(client):
    client.get('/logout')
    with client.session_transaction() as s:
        assert not s.get('logged_in') and not s.get('csrf_token')


# ------------------------------------------------------------------ CSRF

def test_forms_need_the_csrf_token(db, client):
    response = client.post('/addgift', data=GIFT_FORM)
    assert response.status_code == 400 and 'expiré' in message(response)
    assert client.post('/addgift', data=dict(GIFT_FORM, csrf_token='forged')).status_code == 400
    assert not db.gifts.find_one({'title': 'Test'})
    assert message(client.post('/addgift', data=dict(GIFT_FORM, csrf_token=csrf(client)))) == 'Souhait ajouté !'


def test_login_needs_the_csrf_token(new_client):
    assert not logged_in(login(new_client(), 'moi', 'moi', with_token=False))


def test_delete_only_by_post_with_token(db, client):
    mine = db.gifts.find_one({'title': 'Théière'})['_id']
    assert client.get('/deletegift/%s' % mine).status_code == 405  # an old-style link no longer deletes
    assert client.post('/deletegift/%s' % mine).status_code == 400
    assert db.gifts.find_one({'_id': mine})
    assert message(client.post('/deletegift/%s' % mine, data={'csrf_token': csrf(client)})) == 'Cadeau supprimé'
    assert not db.gifts.find_one({'_id': mine})


def test_cannot_delete_someone_elses_wish(db, client):
    alices = db.gifts.find_one({'title': 'Plaid'})['_id']
    response = client.post('/deletegift/%s' % alices, data={'csrf_token': csrf(client)})
    assert 'pas à vous' in message(response)
    assert db.gifts.find_one({'_id': alices})


def test_surprise_only_by_post(client):
    assert client.get('/addsurprise').status_code == 405
    assert message(client.post('/addsurprise', data={'csrf_token': csrf(client)})) == 'Surprise ajoutée !'


def test_malformed_ids_show_a_message(client):
    assert client.post('/deletegift/not-an-id', data={'csrf_token': csrf(client)}).status_code == 200
    assert client.get('/giftlist/user/nope').status_code == 200
    assert client.get('/updategift/nope').status_code == 200


# ------------------------------------------------------------------ links

@pytest.mark.parametrize('typed, saved', [
    ('https://shop.fr/a?b=1', 'https://shop.fr/a?b=1'),
    ('www.shop.fr/x', 'https://www.shop.fr/x'),
    ('//cdn.fr/x', 'https://cdn.fr/x'),
    ('shop.fr:8080/x', 'https://shop.fr:8080/x'),
    ('', ''),
    ('javascript:alert(1)', None),
    ('JaVaScRiPt:alert(1)', None),
    (' javascript:alert(1)', None),
    ('java\tscript:alert(1)', None),
    ('data:text/html,<script>', None),
    ('vbscript:x', None),
    ('mailto:a@b.fr', None),
    ('file:///etc/passwd', None),
])
def test_safe_link(typed, saved):
    assert security.safe_link(typed) == saved


def test_javascript_link_refused_when_adding(db, client):
    response = client.post('/addgift', data=dict(GIFT_FORM, title='JS', link='javascript:alert(1)', csrf_token=csrf(client)))
    assert 'adresse web' in message(response)
    assert not db.gifts.find_one({'title': 'JS'})


def test_link_without_scheme_gets_https(db, client):
    client.post('/addgift', data=dict(GIFT_FORM, title='Pull', link='www.shop.fr/pull', csrf_token=csrf(client)))
    assert db.gifts.find_one({'title': 'Pull'})['url'] == 'https://www.shop.fr/pull'


def test_javascript_link_refused_when_editing(db, client):
    mine = db.gifts.find_one({'title': 'Théière'})['_id']
    db.gifts.update_one({'_id': mine}, {'$set': {'url': 'https://shop.fr/theiere'}})
    client.post('/updategift/%s' % mine, data=dict(GIFT_FORM, title='', price='', link='javascript:x', csrf_token=csrf(client)))
    assert db.gifts.find_one({'_id': mine})['url'] == 'https://shop.fr/theiere'


def test_bad_link_already_in_the_database_is_not_shown(db, client):
    db.gifts.update_one({'title': 'Plaid'}, {'$set': {'url': 'javascript:alert(1)'}})
    page = client.get('/giftlist/user/%s' % user_id(db, 'alice')).get_data(as_text=True)
    assert 'javascript:' not in page


# ------------------------------------------------------------------ participations

def participate(client, gift_id, amount):
    return message(client.post('/participate', data={'gift_id': str(gift_id), 'amount': amount, 'csrf_token': csrf(client)}))


@pytest.mark.parametrize('amount', ['-20', '0', 'nan', 'inf', 'abc', '', '61'])
def test_invalid_participation_refused(db, client, amount):
    pull = db.gifts.find_one({'title': 'Pull en laine mérinos'})
    assert 'enregistrée' not in participate(client, pull['_id'], amount)
    assert db.gifts.find_one({'_id': pull['_id']})['remaining_price'] == 60


def test_participation_with_a_comma(db, client):
    pull = db.gifts.find_one({'title': 'Pull en laine mérinos'})['_id']
    assert 'enregistrée' in participate(client, pull, '12,50')
    assert db.gifts.find_one({'_id': pull})['remaining_price'] == 47.5


def test_cannot_participate_in_own_wish(db, client):
    assert 'propres' in participate(client, db.gifts.find_one({'title': 'Théière'})['_id'], '5')


def test_cannot_participate_in_another_familys_wish(db, client):
    other = db.gifts.insert_one({'title': 'Ailleurs', 'price': 50, 'remaining_price': 50, 'owner': user_id(db, 'alice'),
                                 'owner_families': ['AutreFamille'], 'participations': []}).inserted_id
    assert "n'existe pas" in participate(client, other, '5')
    assert db.gifts.find_one({'_id': other})['remaining_price'] == 50


def test_participation_with_bad_gift_id(client):
    assert "n'existe pas" in participate(client, 'garbage', '5')


def test_simultaneous_participations_dont_overwrite_each_other(db, client, monkeypatch):
    pull = db.gifts.find_one({'title': 'Pull en laine mérinos'})
    # someone else participates (1 €) between the moment we read the wish and the moment we save
    db.gifts.update_one({'_id': pull['_id']}, {'$inc': {'remaining_price': -1}})
    real_find_one = db.gifts.find_one
    monkeypatch.setattr(db.gifts, 'find_one',
                        lambda *a, **k: dict(pull) if a and a[0] == {'_id': pull['_id']} else real_find_one(*a, **k))
    assert 'même temps' in participate(client, pull['_id'], '5')
    monkeypatch.undo()
    assert db.gifts.find_one({'_id': pull['_id']})['remaining_price'] == 59


# ------------------------------------------------------------------ which addresses the server may download from

@pytest.mark.parametrize('url', [
    'http://127.0.0.1/a.png', 'http://localhost/a.png', 'http://192.168.1.1/', 'http://10.0.0.5/x.jpg',
    'http://172.16.0.1/', 'http://169.254.169.254/latest/meta-data', 'http://[::1]/x', 'http://100.64.1.1/',
    'http://0.0.0.0/', 'http://2130706433/', 'http://127.1/', 'http://[::ffff:127.0.0.1]/',
    'https://router.example/a.png',          # public-looking name pointing inside the network
    'https://shop.example:8443/x.png',       # unusual port
    'ftp://shop.example/x.png',
])
def test_private_or_odd_addresses_refused(fake_dns, url):
    assert security.check_public_url(url) is not None


@pytest.mark.parametrize('url', ['https://shop.example/img.png', 'http://shop.example/', 'https://cdn.example/a.webp'])
def test_public_addresses_allowed(fake_dns, url):
    assert security.check_public_url(url) is None


# ------------------------------------------------------------------ pages still work

def test_all_pages_load(db, client):
    mine = db.gifts.find_one({'title': 'Théière'})['_id']
    pages = ['/home', '/addgift', '/giftlist/available', '/giftlist/completed', '/giftlist/started',
             '/giftlist/user/%s' % user_id(db, 'alice'), '/giftlist/participated/%s' % user_id(db, 'moi'),
             '/updategift/%s' % mine]
    assert {page: client.get(page).status_code for page in pages} == {page: 200 for page in pages}


def test_edit_form_still_works(db, client):
    mine = db.gifts.find_one({'title': 'Théière'})['_id']
    response = client.post('/updategift/%s' % mine, data=dict(GIFT_FORM, title='Bouilloire', price='', notes='n', csrf_token=csrf(client)))
    assert message(response) == 'Cadeau mis à jour'
    assert db.gifts.find_one({'_id': mine})['title'] == 'Bouilloire'


# ------------------------------------------------------------------ manage_users.py

@pytest.fixture
def typed_passwords(monkeypatch):
    def answers(*passwords):
        it = iter(passwords)
        monkeypatch.setattr(getpass, 'getpass', lambda prompt='': next(it))
    return answers


def test_manage_users_add(db, new_client, typed_passwords):
    typed_passwords('short', 'short', 'correct horse 1', 'correct horse 1')  # too short: asked again
    manage_users.main(['add', 'zoe', 'Zoé', 'Famille'], db=db)
    zoe = db.users.find_one({'username': 'zoe'})
    assert zoe['password'].startswith('pbkdf2:sha256:600000$') and zoe['families'] == ['Famille']
    assert logged_in(login(new_client(), 'zoe', 'correct horse 1'))


def test_manage_users_password(db, new_client, typed_passwords):
    typed_passwords('new password 2', 'new password 2')
    manage_users.main(['password', 'alice'], db=db)
    assert not logged_in(login(new_client(), 'alice', 'alice'))
    assert logged_in(login(new_client(), 'alice', 'new password 2'))


def test_manage_users_refuses_existing_username(db, typed_passwords):
    typed_passwords()  # must fail before asking for a password
    with pytest.raises(SystemExit):
        manage_users.main(['add', 'alice', 'Again', 'Famille'], db=db)


# ------------------------------------------------------------------ the server's old pymongo (3.0)

class OldPymongoCollection(object):
    '''Like a pymongo 3.0 collection: no count_documents, and any unknown name is a sub-collection.'''

    def __init__(self, docs):
        self.docs = docs

    def __getattr__(self, name):
        return OldPymongoCollection([])  # db.users.foo is the collection "users.foo", not a method

    def find(self, query):
        docs = self.docs

        class Cursor(object):
            def count(self):
                return len(docs)
        return Cursor()


def test_count_works_with_pymongo_3_0():
    assert routes.count_documents(OldPymongoCollection([{}, {}, {}]), {}) == 3
