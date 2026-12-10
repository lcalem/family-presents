# coding: utf8
'''
Security helpers: password hashing, CSRF tokens, safe links and safe image hosts.
Kept free of Flask / database code so they're easy to test and reuse (manage_users.py).
'''
import hashlib
import hmac
import ipaddress
import os
import re
import secrets
import socket
import urllib.parse

from werkzeug.security import check_password_hash, generate_password_hash


# ------------------------------------------------------------------ passwords
#
# Passwords used to be stored as plain MD5 hex digests. To protect them without asking anyone
# to change their password, a stored MD5 digest is first "wrapped": PBKDF2(md5(password)),
# stored as "md5+<pbkdf2 hash>". That needs only the stored digest, so every account can be
# upgraded right away. At the next successful login the account switches to PBKDF2(password).
#
# Stored formats:  "5f4dcc3b..." (legacy MD5)  |  "md5+pbkdf2:sha256:..." (wrapped)  |  "pbkdf2:sha256:..."

PASSWORD_METHOD = 'pbkdf2:sha256:600000'
WRAPPED_PREFIX = 'md5+'
LEGACY_MD5_REGEX = '^[0-9a-f]{32}$'

_DUMMY_HASH = generate_password_hash('not a real password', method=PASSWORD_METHOD)


def md5_hex(password):
    return hashlib.md5(password.encode('utf-8')).hexdigest()


def hash_password(password):
    return generate_password_hash(password, method=PASSWORD_METHOD)


def is_legacy_md5(stored):
    return isinstance(stored, str) and re.match(LEGACY_MD5_REGEX, stored) is not None


def wrap_legacy_md5(stored_md5):
    return WRAPPED_PREFIX + generate_password_hash(stored_md5, method=PASSWORD_METHOD)


def check_password(stored, password):
    '''
    Returns (password is right, stored hash should be replaced by hash_password(password)).
    '''
    if not isinstance(stored, str) or not stored:
        check_password_hash(_DUMMY_HASH, password)  # same time as a real check
        return False, False

    if stored.startswith(WRAPPED_PREFIX):
        ok = check_password_hash(stored[len(WRAPPED_PREFIX):], md5_hex(password))
        return ok, ok

    if is_legacy_md5(stored):
        ok = hmac.compare_digest(stored, md5_hex(password))
        return ok, ok

    return check_password_hash(stored, password), False


def spend_password_check_time(password):
    '''For unknown usernames: take as long as a real check, so timing doesn't reveal which names exist.'''
    check_password_hash(_DUMMY_HASH, password)


# ------------------------------------------------------------------ CSRF tokens

def new_csrf_token():
    return secrets.token_urlsafe(32)


def csrf_tokens_match(expected, received):
    return bool(expected) and bool(received) and hmac.compare_digest(str(expected), str(received))


# ------------------------------------------------------------------ links

def safe_link(url):
    '''
    The gift link as an http(s) URL ("https://" added when people type "www.shop.com/..."),
    '' for an empty field, or None if it isn't a web link (javascript:, data:, mailto:...).
    '''
    url = (url or '').strip()
    if not url:
        return ''
    if any(ord(c) < 32 or c.isspace() for c in url):
        return None

    if url.startswith('//'):
        url = 'https:' + url
    elif not re.match(r'^https?://', url, flags=re.I):
        scheme = re.match(r'^([a-z][a-z0-9+.-]*):', url, flags=re.I)
        if scheme and '.' not in scheme.group(1):
            return None  # some other scheme: javascript:, data:, mailto:, file:...
        url = 'https://' + url

    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() not in ('http', 'https') or not parsed.netloc:
        return None
    return url


# ------------------------------------------------------------------ image downloads
#
# The server downloads images from URLs people paste. It runs inside a home network, so it
# must not be usable to reach the router, other devices or itself: only public addresses,
# on the usual web ports.

ALLOWED_IMAGE_PORTS = (80, 443)


def allow_private_image_hosts():
    '''Only for local testing against a server on this machine. Never set it in production.'''
    return os.environ.get('IMAGE_FETCH_ALLOW_PRIVATE') == '1'


def is_public_ip(address):
    ip = ipaddress.ip_address(address.split('%')[0])
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def check_public_url(url):
    '''
    Returns None if the server may download this URL, or the reason why it may not.
    '''
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() not in ('http', 'https') or not parsed.hostname:
        return "le lien doit commencer par http:// ou https://"

    try:
        port = parsed.port or (443 if parsed.scheme.lower() == 'https' else 80)
    except ValueError:
        return "le lien est invalide"

    if allow_private_image_hosts():
        return None

    if port not in ALLOWED_IMAGE_PORTS:
        return "seuls les sites web classiques (ports 80 et 443) sont acceptés"

    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, port, proto=socket.IPPROTO_TCP)}
    except (socket.gaierror, UnicodeError):
        return "le site de l'image est introuvable"

    if not addresses or not all(is_public_ip(address) for address in addresses):
        return "les adresses locales ou privées ne sont pas acceptées"
    return None
