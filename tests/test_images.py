# coding: utf8
'''
What people paste in the Image field, and what the site does with it. Downloads go to fake
websites (see FakeWeb in support.py), never to the network.
'''
import base64
import os
import urllib.parse

import pytest

from support import fixture_bytes, routes

SHOP = 'https://shop.example'
MIME = {'png': 'image/png', 'jpg': 'image/jpeg', 'gif': 'image/gif', 'webp': 'image/webp', 'avif': 'image/avif',
        'bmp': 'image/bmp', 'svg': 'image/svg+xml'}


@pytest.fixture
def shop(fake_web):
    for ext, mime in MIME.items():
        fake_web.add('shop.example/img.' + ext, fixture_bytes('img.' + ext), content_type=mime)
    fake_web.add('shop.example/redirect', status=302, location='/img.png')
    fake_web.add('shop.example/redirect-private', status=302, location='http://192.168.1.1/img.png')
    fake_web.add('shop.example/redirect-loop', status=302, location='/redirect-loop')
    fake_web.add('shop.example/ua-blocked.jpg', fixture_bytes('img.jpg'), content_type='image/jpeg', require_browser=True)
    fake_web.add('shop.example/product.html', content_type='text/html; charset=utf-8',
                 body=b'<html><head><meta property="og:image" content="/img.webp"></head><body>Pull</body></html>')
    fake_web.add('shop.example/product-private.html', content_type='text/html',
                 body=b'<html><head><meta property="og:image" content="http://10.0.0.2/a.png"></head></html>')
    fake_web.add('shop.example/not-an-image.txt', b'hello', content_type='text/plain')
    return fake_web


def resolve(value):
    with routes.app.test_request_context('/addgift', method='POST'):
        return routes.resolve_image(value)


def stored_mime(name):
    with open(os.path.join(routes.IMAGES_DIR, name + '.png'), 'rb') as f:
        return routes.sniff_image_mime(f.read())


def b64(name):
    return base64.b64encode(fixture_bytes(name)).decode()


SVG = fixture_bytes('img.svg').decode()

WORKS = [
    # label, pasted value, expected image type
    ('URL to PNG', SHOP + '/img.png', 'png'),
    ('URL to JPEG', SHOP + '/img.jpg', 'jpg'),
    ('URL to GIF', SHOP + '/img.gif', 'gif'),
    ('URL to WebP', SHOP + '/img.webp', 'webp'),
    ('URL to AVIF', SHOP + '/img.avif', 'avif'),
    ('URL to BMP', SHOP + '/img.bmp', 'bmp'),
    ('URL to SVG', SHOP + '/img.svg', 'svg'),
    ('URL with spaces around it', '  ' + SHOP + '/img.jpg  \n', 'jpg'),
    ('URL that redirects to an image', SHOP + '/redirect', 'png'),
    ('URL with a query string', SHOP + '/img.jpg?w=800&format=jpg', 'jpg'),
    ('protocol-relative URL', '//shop.example/img.jpg', 'jpg'),
    ('URL without http(s)://', 'shop.example/img.jpg', 'jpg'),
    ('site that blocks python-requests', SHOP + '/ua-blocked.jpg', 'jpg'),
    ('product page instead of image (og:image)', SHOP + '/product.html', 'webp'),
    ('Google Images result link', 'https://www.google.com/imgres?imgurl=' + urllib.parse.quote(SHOP + '/img.jpg', safe='')
     + '&imgrefurl=https%3A%2F%2Fshop.example', 'jpg'),
    ('data:image/png;base64', 'data:image/png;base64,' + b64('img.png'), 'png'),
    ('data:image/jpeg;base64', 'data:image/jpeg;base64,' + b64('img.jpg'), 'jpg'),
    ('data:image/webp;base64', 'data:image/webp;base64,' + b64('img.webp'), 'webp'),
    ('data:image/gif;base64', 'data:image/gif;base64,' + b64('img.gif'), 'gif'),
    ('data:image/svg+xml;base64', 'data:image/svg+xml;base64,' + b64('img.svg'), 'svg'),
    ('data:image/svg+xml, URL-encoded', 'data:image/svg+xml,' + urllib.parse.quote(SVG), 'svg'),
    ('data:image/svg+xml;utf8, raw markup', 'data:image/svg+xml;utf8,' + SVG, 'svg'),
    ('data: URL, base64 on several lines',
     'data:image/png;base64,' + '\n'.join(b64('img.png')[i:i + 60] for i in range(0, len(b64('img.png')), 60)), 'png'),
    ('data: URL, base64 padding stripped', 'data:image/png;base64,' + b64('img.png').rstrip('='), 'png'),
    ('data: URL, URL-safe base64', 'data:image/jpeg;base64,' + base64.urlsafe_b64encode(fixture_bytes('img.jpg')).decode(), 'jpg'),
    ('DATA:IMAGE/PNG;BASE64 (uppercase)', 'DATA:IMAGE/PNG;BASE64,' + b64('img.png'), 'png'),
    ('raw base64 without data: prefix', b64('img.png'), 'png'),
    ('raw <svg> markup', SVG, 'svg'),
]

FAILS = [
    # label, pasted value, part of the explanation the person gets
    ('broken image URL (404)', SHOP + '/nope.jpg', 'erreur 404'),
    ('unknown website', 'https://no-such-host.invalid/img.jpg', 'introuvable'),
    ('link to something that is not an image', SHOP + '/not-an-image.txt', 'ne pointe pas vers une image'),
    ('plain text', 'le pull bleu de chez Zara', "Ce n'est ni un lien vers une image, ni une image"),
    ('invalid base64 in a data: URL', 'data:image/png;base64,@@@@', 'base64'),
    ('too many redirects', SHOP + '/redirect-loop', 'redirige trop'),
    # the server must not be usable to reach the home network
    ('private address', 'http://192.168.1.1/img.png', 'locales ou privées'),
    ('the server itself', 'http://localhost/img.png', 'locales ou privées'),
    ('public-looking name pointing inside the network', 'https://router.example/img.png', 'locales ou privées'),
    ('public URL redirecting to a private address', SHOP + '/redirect-private', 'locales ou privées'),
    ('product page whose og:image is a private address', SHOP + '/product-private.html', 'locales ou privées'),
    ('unusual port', 'https://shop.example:8080/img.png', 'ports 80 et 443'),
]


def test_assumption_padding_case_has_padding():
    assert b64('img.png').endswith('=')


def test_empty_field_keeps_default_image():
    assert resolve('') == ('gift', None)


@pytest.mark.parametrize('label, value, kind', WORKS, ids=[case[0] for case in WORKS])
def test_image_is_stored(shop, label, value, kind):
    name, warning = resolve(value)
    assert warning is None
    assert name != 'gift'
    assert stored_mime(name) == MIME[kind]
    assert routes.image_data_uri(name).startswith('data:%s;base64,' % MIME[kind])


@pytest.mark.parametrize('label, value, explanation', FAILS, ids=[case[0] for case in FAILS])
def test_default_image_and_explanation(shop, label, value, explanation):
    name, warning = resolve(value)
    assert name == 'gift'
    assert explanation in warning
    assert 'clic droit' in warning  # tip on how to paste the image itself


@pytest.mark.parametrize('value', [
    'http://192.168.1.1/img.png', 'https://router.example/img.png', SHOP + '/redirect-private', SHOP + '/product-private.html',
])
def test_private_addresses_are_never_contacted(shop, value):
    resolve(value)
    contacted = {urllib.parse.urlparse(url).hostname for url in shop.requested}
    assert contacted <= {'shop.example'}


def test_wish_is_saved_even_if_the_image_fails(db, client, shop):
    from support import csrf, message
    response = client.post('/addgift', data={'title': 'Lampe', 'price': '20', 'location': '', 'link': '', 'notes': '',
                                             'image': SHOP + '/nope.jpg', 'csrf_token': csrf(client)})
    assert 'erreur 404' in message(response)
    assert db.gifts.find_one({'title': 'Lampe'})['image'] == 'gift'
