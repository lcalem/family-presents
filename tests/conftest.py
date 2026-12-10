# coding: utf8
'''
Fixtures: a fresh fake database for each test, browsers (test clients), fake DNS and fake websites.
The app itself is set up in support.py.
'''
import socket

import pytest

from support import FAKE_DNS, FakeWeb, login, logged_in, md5, mongomock, routes, security


# ------------------------------------------------------------------ database


@pytest.fixture
def db(monkeypatch):
    '''A fresh database for each test: users moi, alice, bob (old-style MD5 passwords = their username).'''
    database = mongomock.MongoClient().data
    monkeypatch.setattr(routes, 'get_db', lambda: database)
    monkeypatch.setattr(routes, '_legacy_hashes_upgraded', False)

    users = {}
    for username in ('moi', 'alice', 'bob'):
        users[username] = database.users.insert_one({
            'name': username.capitalize(), 'username': username, 'password': md5(username), 'families': ['Famille'],
        }).inserted_id

    def gift(owner, title, price, families=('Famille',)):
        return database.gifts.insert_one({
            'title': title, 'price': price, 'remaining_price': price, 'location': '', 'url': '', 'image': 'gift',
            'notes': '', 'owner': users[owner], 'owner_families': list(families), 'participations': [],
        }).inserted_id

    gift('alice', 'Pull en laine mérinos', 60)
    gift('alice', 'Plaid', 25)
    gift('bob', 'Casque audio', 120)
    gift('moi', 'Théière', 35)
    return database


# ------------------------------------------------------------------ browsing the site

@pytest.fixture
def new_client(db):
    '''Call it to get a separate browser (cookie jar).'''
    return routes.app.test_client


@pytest.fixture
def client(new_client):
    '''A browser logged in as "moi".'''
    c = new_client()
    assert logged_in(login(c, 'moi', 'moi'))
    return c


# ------------------------------------------------------------------ fake DNS and websites

@pytest.fixture
def fake_dns(monkeypatch):
    real_getaddrinfo = socket.getaddrinfo

    def getaddrinfo(host, port, *args, **kwargs):
        if host in FAKE_DNS:
            address = FAKE_DNS[host]
            family = socket.AF_INET6 if ':' in address else socket.AF_INET
            return [(family, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', (address, port))]
        if host.endswith('.example') or host.endswith('.invalid'):
            raise socket.gaierror(socket.EAI_NONAME, 'Name or service not known')
        return real_getaddrinfo(host, port, *args, **kwargs)  # IP addresses and "localhost" only, no DNS query

    monkeypatch.setattr(security.socket, 'getaddrinfo', getaddrinfo)


@pytest.fixture
def fake_web(monkeypatch, fake_dns):
    web = FakeWeb()
    monkeypatch.setattr(routes.requests, 'get', web.get)
    return web
