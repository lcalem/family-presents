# coding: utf8

import base64
import datetime
import hashlib
import json
import os
import re
import requests
import shutil
import math
import sys
import tempfile
import time
import urllib.parse

from bson import ObjectId
from collections import defaultdict
from io import BytesIO

from collections import defaultdict
from pymongo import MongoClient

# from bson import ObjectId
from bson.errors import InvalidId
from flask import Flask, request, redirect, render_template, flash, session, abort, g
from flask.sessions import SecureCookieSessionInterface
from werkzeug.datastructures import ImmutableMultiDict
from werkzeug.wrappers import Response

import manage_users
import security

IMAGES_DIR = os.environ.get('IMAGES_DIR', '/app/images')
MAX_NOTES_LENGTH = 500

MAX_LOGIN_FAILURES = 10          # per username...
LOGIN_FAILURE_WINDOW = 15 * 60   # ...within this many seconds


def load_secret_key():
    '''
    The key that signs session cookies. It used to be random at each start, which logged
    everyone out at every restart / deploy. Now: SECRET_KEY from the environment, or a key
    generated once and kept in a file (by default next to the gift images, the one folder
    that survives rebuilds in production).
    '''
    if os.environ.get('SECRET_KEY'):
        return os.environ['SECRET_KEY']

    path = os.environ.get('SECRET_KEY_FILE') or os.path.join(IMAGES_DIR, '.secret_key')
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(security.new_csrf_token())
    except FileExistsError:
        pass
    except OSError as e:
        print("WARNING: can't create %s (%s), sessions won't survive a restart" % (path, e), file=sys.stderr)
        return os.urandom(32)

    for _ in range(50):  # another worker may have just created it and not written it yet
        with open(path) as f:
            key = f.read().strip()
        if key:
            return key
        time.sleep(0.1)
    return os.urandom(32)


class SessionInterface(SecureCookieSessionInterface):
    '''Mark the session cookie "Secure" whenever the site is visited over HTTPS (directly or via the proxy).'''
    def get_cookie_secure(self, app):
        return request.is_secure or request.headers.get('X-Forwarded-Proto', '').lower() == 'https'


app = Flask(__name__)
app.secret_key = load_secret_key()
app.session_interface = SessionInterface()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
)


with app.app_context():

    class FormatException(Exception):
        pass


    def connect_db():
        db_name = 'mongo%s' % ('_prod' if os.environ.get('ENV') == 'prod' else '')
        return MongoClient(db_name, 27017).data


    def get_db():
        if not hasattr(g, 'db'):
            g.db = connect_db()
        return g.db


    def to_object_id(value):
        '''ObjectId from a URL / form value, or None if it isn't one (instead of a 500 error).'''
        try:
            return ObjectId(value)
        except (InvalidId, TypeError):
            return None


    # ---------------------------------------------------------------- security plumbing

    def get_csrf_token():
        if not session.get('csrf_token'):
            session['csrf_token'] = security.new_csrf_token()
        return session['csrf_token']

    app.jinja_env.globals['csrf_token'] = get_csrf_token


    # ---------------------------------------------------------------- static files

    _static_versions = {}

    def static_file_version(filename):
        '''Short hash of a static file's content, or None if there's no such file.'''
        path = os.path.join(app.static_folder, filename)
        try:
            stat = os.stat(path)
        except OSError:
            return None
        key = (path, stat.st_mtime, stat.st_size)
        if key not in _static_versions:
            with open(path, 'rb') as f:
                _static_versions[key] = hashlib.md5(f.read()).hexdigest()[:10]
        return _static_versions[key]


    @app.url_defaults
    def add_static_version(endpoint, values):
        '''
        style.css?v=<hash of its content>: the link changes whenever the file does, so browsers
        fetch the new CSS / JS after a deploy instead of reusing the copy they saved before.
        '''
        if endpoint == 'static' and 'filename' in values and 'v' not in values:
            version = static_file_version(values['filename'])
            if version:
                values['v'] = version


    _legacy_hashes_upgraded = False

    @app.before_request
    def upgrade_one_legacy_password_hash():
        '''
        Wraps stored MD5 password hashes into PBKDF2 (see security.py), one account per request
        so no request is slowed by more than one hash. Stops checking once none is left.
        '''
        global _legacy_hashes_upgraded
        if _legacy_hashes_upgraded:
            return
        try:
            db = get_db()
            user = db.users.find_one({'password': {'$regex': security.LEGACY_MD5_REGEX}})
            if not user:
                _legacy_hashes_upgraded = True
                return
            db.users.update_one({'_id': user['_id'], 'password': user['password']},
                                {'$set': {'password': security.wrap_legacy_md5(user['password'])}})
        except Exception as e:
            print("legacy password upgrade skipped: %r" % e, file=sys.stderr)


    @app.before_request
    def check_csrf_token():
        '''Every form sent to the site must carry the token of the visitor's own session.'''
        if request.method != 'POST':
            return
        if security.csrf_tokens_match(session.get('csrf_token'), request.form.get('csrf_token')):
            return
        expired = "La page a expiré (ou ne vient pas de ce site). Rechargez-la et réessayez."
        if session.get('logged_in'):
            response = app.make_response(message_template(session, "danger", expired))
            response.status_code = 400
            return response
        flash(expired)
        return redirect("/", code=302)


    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'DENY')
        response.headers.setdefault('Referrer-Policy', 'same-origin')
        response.headers.setdefault('Content-Security-Policy', "frame-ancestors 'none'; object-src 'none'; base-uri 'self'")
        return response


    def create_response(error=False, message="", status_code=200, extra_response=None):
        response = {
            "error": error,
            "message": message
        }
        if extra_response:
            response.update(extra_response)

        r = Response(json.dumps(response), mimetype='application/json')
        r.status_code = status_code

        return r

    def parse_price(raw_price):
        '''"25", "19,90", "19.90 €"... -> rounded euros'''
        m = re.match(r"^\s*([0-9]*[,.]?[0-9]+)", raw_price or '')
        if not m:
            raise Exception("Le prix doit être un nombre, par exemple 25 ou 19,90.")

        price = round(float(m.group(1).replace(',', '.')))
        if price == 0:
            raise Exception("Les cadeaux gratuits ne sont pas encore gérés ! (mettez un euro symbolique)")
        return price


    def format_update_data(raw_data):
        update_data = {}

        if raw_data.get('price', '').strip():
            price = parse_price(raw_data['price'])
            update_data['price'] = price
            update_data['remaining_price'] = price

        if raw_data['title']:
            update_data['title'] = raw_data['title']

        if raw_data['location']:
            update_data['location'] = raw_data['location']

        if raw_data.get('link', '').strip():
            update_data["url"] = format_link(raw_data['link'])

        # the form is prefilled with the current notes, so an empty field means they were erased
        if 'notes' in raw_data:
            update_data['notes'] = format_notes(raw_data['notes'])

        return update_data


    def format_link(link):
        url = security.safe_link(link)
        if url is None:
            raise Exception("Le lien doit être une adresse web, par exemple https://www.exemple.fr/produit.")
        return url


    def format_notes(notes):
        return (notes or '').strip()[:MAX_NOTES_LENGTH]


    def format_gift_data(raw_data):
        '''
        formatting user input
        raw gift data {'title': ['truc'], 'price': [''], 'location': [''], 'link': [''], 'image': ['']}
        TODO: fix image storing, putting the image in mongodb was pretty shitty anyway (store md5 and url + put image on file storage)
        '''

        if not raw_data.get("title", "").strip():
            raise Exception("Le titre est obligatoire.")

        price = parse_price(raw_data.get("price"))

        gift_data = {
            "title": raw_data["title"],
            "price": price,
            "location": raw_data["location"],
            "notes": format_notes(raw_data.get("notes")),
        }

        gift_data["remaining_price"] = gift_data["price"]

        gift_data["url"] = format_link(raw_data.get("link"))

        return gift_data


    # ---------------------------------------------------------------- images
    #
    # The image field accepts: an image URL, a product page URL (we use its
    # og:image), a data: URL (base64 or URL-encoded, e.g. SVG), raw <svg> markup
    # or raw base64. The frontend also turns pasted / picked image files into
    # data: URLs. Images are stored as IMAGES_DIR/<name>.png whatever their real
    # format (historical naming); the real format is sniffed when displaying.

    MAX_IMAGE_BYTES = 15 * 1024 * 1024
    MAX_IMAGE_REDIRECTS = 5
    IMAGE_FETCH_TIMEOUT = (5, 20)  # connect, read (seconds)
    IMAGE_FETCH_HEADERS = {
        # many sites answer 403 to the default "python-requests" user agent
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
                      '(KHTML, like Gecko) Chrome/131.0 Safari/537.36',
        'Accept': 'image/avif,image/webp,image/apng,image/svg+xml,image/*,text/html;q=0.8,*/*;q=0.5',
        'Accept-Language': 'fr-FR,fr;q=0.9,en;q=0.8',
    }
    IMAGE_ERROR_HINT = ("Astuce : faites un clic droit sur l'image > « Copier l'image », "
                        "puis collez-la directement dans le champ Image (ou choisissez un fichier).")


    class ImageError(Exception):
        pass


    def sniff_image_mime(data):
        '''
        Returns the MIME type of an image from its first bytes, or None if it doesn't look like
        an image browsers can display.
        '''
        head = data[:64]
        if head.startswith(b'\x89PNG\r\n\x1a\n'):
            return 'image/png'
        if head.startswith(b'\xff\xd8\xff'):
            return 'image/jpeg'
        if head[:6] in (b'GIF87a', b'GIF89a'):
            return 'image/gif'
        if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
            return 'image/webp'
        if head[4:8] == b'ftyp' and head[8:12] in (b'avif', b'avis'):
            return 'image/avif'
        if head.startswith(b'BM'):
            return 'image/bmp'
        if head.startswith(b'\x00\x00\x01\x00'):
            return 'image/x-icon'
        if looks_like_svg(data):
            return 'image/svg+xml'
        return None


    def looks_like_svg(data):
        text = data[:4096].decode('utf-8', errors='ignore').lstrip('\ufeff \t\r\n').lower()
        # skip <?xml ...?>, <!DOCTYPE ...> and <!-- comments --> before the root element
        text = re.sub(r'^(\s*(<\?.*?\?>|<!doctype[^>]*>|<!--.*?-->))*\s*', '', text, flags=re.S)
        return text.startswith('<svg')


    def decode_base64_lenient(b64code):
        '''Accepts whitespace / line breaks, missing padding and the URL-safe alphabet.'''
        b64code = re.sub(r'\s+', '', urllib.parse.unquote(b64code))
        b64code = b64code.replace('-', '+').replace('_', '/').rstrip('=')
        b64code += '=' * (-len(b64code) % 4)
        try:
            return base64.b64decode(b64code, validate=True)
        except (ValueError, TypeError):
            raise ImageError("Le code base64 de l'image est invalide.")


    def parse_data_url(data_url):
        '''data:[<mediatype>][;base64],<data> -> bytes'''
        header, sep, payload = data_url.partition(',')
        if not sep:
            raise ImageError("Lien data: invalide.")
        params = [p.strip().lower() for p in header[len('data:'):].split(';')]
        if 'base64' in params:
            return decode_base64_lenient(payload)
        return urllib.parse.unquote_to_bytes(payload)


    def normalize_image_url(url):
        '''Fixes URLs as people paste them: missing scheme, Google/Bing image result links...'''
        if url.startswith('//'):
            url = 'https:' + url
        elif not re.match(r'^[a-z][a-z0-9+.-]*://', url, flags=re.I):
            url = 'https://' + url

        # Google Images / Bing result links wrap the real image URL in a query parameter
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        for param in ('imgurl', 'mediaurl'):
            if query.get(param):
                return query[param][0]
        return url


    def find_page_image(html, page_url):
        '''Image URL advertised by a web page (og:image, twitter:image...), or None.'''
        for tag in re.findall(r'<(?:meta|link)\b[^>]*>', html, flags=re.I):
            attrs = {k.lower(): v for k, _, v in re.findall(r'''([\w:-]+)\s*=\s*(["'])(.*?)\2''', tag, flags=re.S)}
            key = (attrs.get('property') or attrs.get('name') or attrs.get('rel') or '').lower()
            if key in ('og:image', 'og:image:url', 'og:image:secure_url', 'twitter:image', 'twitter:image:src', 'image_src'):
                src = attrs.get('content') or attrs.get('href')
                if src:
                    return urllib.parse.urljoin(page_url, src.replace('&amp;', '&').strip())
        return None


    def download_image(url, follow_page=True):
        if not re.match(r'^https?://\S+$', url, flags=re.I):
            raise ImageError("Ce n'est ni un lien vers une image, ni une image.")

        try:
            # redirects are followed by hand so that every address is checked before connecting
            for _ in range(MAX_IMAGE_REDIRECTS + 1):
                refused = security.check_public_url(url)
                if refused:
                    raise ImageError("Lien refusé : %s." % refused)

                headers = dict(IMAGE_FETCH_HEADERS)
                parsed = urllib.parse.urlparse(url)
                headers['Referer'] = '%s://%s/' % (parsed.scheme, parsed.netloc)  # some sites block hotlinking without it

                r = requests.get(url, headers=headers, timeout=IMAGE_FETCH_TIMEOUT, stream=True, allow_redirects=False)
                if r.is_redirect and r.headers.get('Location'):
                    url = urllib.parse.urljoin(url, r.headers['Location'])
                    r.close()
                    continue
                break
            else:
                raise ImageError("Le lien redirige trop de fois.")

            if r.status_code != 200:
                raise ImageError("Le site de l'image a refusé de nous la donner (erreur %s)." % r.status_code)

            data = bytearray()
            for chunk in r.iter_content(64 * 1024):
                data.extend(chunk)
                if len(data) > MAX_IMAGE_BYTES:
                    raise ImageError("L'image est trop lourde (plus de %d Mo)." % (MAX_IMAGE_BYTES // 1024 // 1024))
        except requests.RequestException:
            raise ImageError("Impossible de joindre le site de l'image.")

        data = bytes(data)
        if sniff_image_mime(data):
            return data

        # a product page instead of an image: use the picture the page advertises for link previews
        if follow_page and 'html' in r.headers.get('Content-Type', '').lower():
            page_image = find_page_image(data.decode(r.encoding or 'utf-8', errors='ignore'), r.url)
            if page_image:
                return download_image(page_image, follow_page=False)

        raise ImageError("Le lien ne pointe pas vers une image.")


    def store_image(data):
        if not sniff_image_mime(data):
            raise ImageError("Ce n'est pas une image reconnue (formats acceptés : JPEG, PNG, GIF, WebP, AVIF, SVG, BMP).")
        imagename = hashlib.md5(data).hexdigest()
        with open(os.path.join(IMAGES_DIR, imagename + '.png'), 'wb') as fh:
            fh.write(data)
        return imagename


    def format_image_data(image_field):
        '''
        Stores the image described by the form field and returns its name.
        Raises ImageError (with a message for the user) if we can't get an image out of it.
        '''
        image_field = (image_field or '').strip()
        if not image_field:
            return 'gift'

        if image_field[:5].lower() == 'data:':
            return store_image(parse_data_url(image_field))

        if looks_like_svg(image_field.encode('utf-8')):  # raw SVG markup
            return store_image(image_field.encode('utf-8'))

        if len(image_field) > 100 and re.match(r'^[A-Za-z0-9+/=_\-\s]+$', image_field):  # raw base64
            try:
                return store_image(decode_base64_lenient(image_field))
            except ImageError:
                pass  # not an image after all, try it as a URL

        return store_image(download_image(normalize_image_url(image_field)))


    def resolve_image(image_field, fallback='gift'):
        '''
        Returns (image name, warning message or None). On failure the gift keeps `fallback`
        instead of the whole form being rejected.
        '''
        try:
            return format_image_data(image_field), None
        except ImageError as e:
            message = str(e)
        except Exception as e:
            print("image error for %r: %r" % (image_field[:200], e), file=sys.stderr)
            message = "Erreur inattendue en récupérant l'image."
        return fallback, "L'image n'a pas pu être récupérée : %s %s" % (message, IMAGE_ERROR_HINT)


    def image_data_uri(imagename):
        '''data: URI for an <img> tag, with the real MIME type of the stored image.'''
        imagepath = os.path.join(IMAGES_DIR, imagename + '.png')
        if not os.path.exists(imagepath):
            imagepath = os.path.join(IMAGES_DIR, 'gift.png')
        with open(imagepath, 'rb') as f_img:
            data = f_img.read()
        return 'data:%s;base64,%s' % (sniff_image_mime(data) or 'image/png', base64.b64encode(data).decode())


    def count_remaining_gifts(userid):
        '''
        gifts: key: user / value: remaining gifts for this user
        counters: various gift counters for shortcuts
        '''
        db = get_db()

        user = db.users.find_one({'_id': ObjectId(userid)})
        user_families = user['families']

        gifts = defaultdict(lambda: 0)
        counters = defaultdict(lambda: 0)
        for gift in db.gifts.find({"owner_families": {"$in": user_families}}):
            # we don't give hints about user's gifts!
            if str(gift["owner"]) == str(userid):
                continue

            if 'price' not in gift:
                continue

            if gift["remaining_price"] > 0:
                gifts[str(gift["owner"])] += 1

                if gift["remaining_price"] == gift["price"]:
                    counters["fully_available"] += 1
                else:
                    counters["partially_available"] += 1

            else:
                counters["gifted"] += 1

            if str(userid) in [str(participation["user"]) for participation in gift.get("participations", [])]:  # meh
                counters["user_participated"] += 1

        return gifts, counters


    def get_common_info(sess):
        '''
        Gets general display info such as:
        - every people you can see (filtered by family visibility)
        - their gift counters
        - the families of the logged in user
        '''
        info = {
            "userid": sess.get('logged_as'),
            "username": sess.get('display_name')
        }

        db = get_db()

        user = db.users.find_one({'_id': ObjectId(sess.get('logged_as'))})
        user_families = user['families']

        people = list()
        gifts, counters = count_remaining_gifts(sess.get('logged_as'))
        for user in db.users.find({"families": {"$in": user_families}}):
            people.append({
                "name": user["name"],
                "userid": str(user["_id"]),
                "remaining_gifts": gifts.get(str(user["_id"]), 0)
            })
        info["people"] = people
        info["counters"] = counters
        info["my_families"] = user_families

        return info


    def message_template(sess, message_type, message):
        template_data = get_common_info(sess)
        template_data["message_type"] = message_type
        template_data["message_content"] = message
        return render_template('message.html', **template_data)


    def delete_message_template(sess, gift_id):
        template_data = get_common_info(sess)
        template_data["giftid"] = gift_id
        return render_template('message_delete.html', **template_data)


    def format_gift(db_gift):
        '''
        input: gift object from db
        output: dict formatted for frontend template
        '''
        db = get_db()
        user = db.users.find_one({"_id": db_gift["owner"]})

        template_gift = {k: v for k, v in db_gift.items() if k in ["title", "price", "location", "url", "remaining_price", "participations", "notes"]}

        # links saved before links were checked: only show web links
        template_gift['url'] = security.safe_link(db_gift.get('url')) or ''

        template_gift['owner'] = str(user['_id'])
        template_gift['owner_name'] = user["name"]
        template_gift['_id'] = str(db_gift["_id"])

        # image
        template_gift['image'] = image_data_uri(db_gift.get('image') or 'gift')

        if 'price' in db_gift:
            price = db_gift['price']
            # if price is int then drop the decimal part
            if int(price) == price:
                template_gift['price'] = '~ ' + str(int(price))

        return template_gift


    def render_giftlist(session, gifts, title):
        '''
        renders the giftlist or a generic message if there is no gift to display
        '''

        if len(gifts):
            template_data = get_common_info(session)
            template_data["gifts"] = gifts
            template_data["title"] = title
            return render_template('giftlist.html', **template_data)

        else:
            return message_template(session, "info", "Il n'y a pas de cadeaux à afficher ici !")


    @app.route('/')
    def index():
        if not session.get('logged_in'):
            return render_template('login.html')
        else:
            return redirect("/home", code=302)


    @app.route('/home')
    def home():
        if not session.get('logged_in'):
            return redirect("/", code=302)

        else:
            template_data = get_common_info(session)
            return render_template('home.html', **template_data)


    @app.route('/addgift')
    def addgift():
        if not session.get('logged_in'):
            return redirect("/", code=302)

        else:
            template_data = get_common_info(session)
            return render_template('addgift.html', **template_data)


    @app.route('/addgift', methods=['POST'])
    def insertgift():

        if not session.get('logged_in'):
            return redirect("/", code=302)

        db = get_db()
        content = request.form.to_dict(flat=True)
        # print("raw gift data %s" % str(content), file=sys.stderr)

        # we copy family for each gift for easier counting / filtering
        user = db.users.find_one({'_id': ObjectId(session.get('logged_as'))})
        user_families = user['families']

        try:
            gift_data = format_gift_data(content)
            # a bad image doesn't block the gift: it gets the default image and the user is told why
            gift_data["image"], image_warning = resolve_image(content.get('image'))
            gift_data["owner"] = ObjectId(session.get('logged_as'))
            gift_data["owner_families"] = user_families
            db.gifts.insert(gift_data)
        except Exception as e:
            return message_template(session, "danger", "Il y a eu une erreur dans le format de vos données, veuillez réessayer. \n %s" % str(e))

        if image_warning:
            return message_template(session, "warning", "Souhait ajouté, avec l'image par défaut. %s" % image_warning)
        return message_template(session, "success", "Souhait ajouté !")


    @app.route('/addsurprise', methods=['POST'])
    def addsurprise():
        if not session.get('logged_in'):
            return redirect("/", code=302)

        db = get_db()

        # we copy family for each gift for easier counting / filtering
        user = db.users.find_one({'_id': ObjectId(session.get('logged_as'))})
        user_families = user['families']

        try:
            gift_data = {
                'title': 'Faites-moi une surprise!',
                'location': 'Votre imagination',
                'image': 'surprise',
                'owner': ObjectId(session.get('logged_as')),
                'owner_families': user_families
            }

            db.gifts.insert(gift_data)
        except Exception as e:
            return message_template(session, "danger", "Il y a eu une erreur dans le format de vos données, veuillez réessayer. \n %s" % str(e))

        return message_template(session, "success", "Surprise ajoutée !")


    @app.route('/giftlist/user/<userid>', methods=["GET"])
    def listgifts(userid):
        '''
        Lists gifts for a perticular user
        '''
        if not session.get('logged_in'):
            return redirect("/", code=302)

        db = get_db()
        user = db.users.find_one({"_id": to_object_id(userid)})
        if not user:
            return message_template(session, "danger", "Cette personne n'existe pas.")

        gifts = list()
        for gift in db.gifts.find({"owner": user["_id"]}):
            template_gift = format_gift(gift)
            gifts.append(template_gift)

        return render_giftlist(session, gifts, "Les souhaits de %s" % user["name"])


    @app.route('/giftlist/available', methods=["GET"])
    def list_available():
        '''
        Lists all available gifts
        (filtered by family visibility)
        '''
        if not session.get('logged_in'):
            return redirect("/", code=302)

        db = get_db()

        user = db.users.find_one({'_id': ObjectId(session.get('logged_as'))})
        user_families = user['families']

        gifts = list()
        for gift in db.gifts.find({"owner_families": {"$in": user_families}}):
            if str(gift["owner"]) == session.get('logged_as') or ('price' not in gift):
                continue

            if gift["remaining_price"] == gift["price"]:
                template_gift = format_gift(gift)
                gifts.append(template_gift)

        return render_giftlist(session, gifts, "Les souhaits disponibles")


    @app.route('/giftlist/completed', methods=["GET"])
    def list_completed():
        if not session.get('logged_in'):
            return redirect("/", code=302)

        db = get_db()

        user = db.users.find_one({'_id': ObjectId(session.get('logged_as'))})
        user_families = user['families']

        gifts = list()
        for gift in db.gifts.find({"owner_families": {"$in": user_families}}):
            if str(gift["owner"]) == session.get('logged_as') or ('price' not in gift):
                continue

            if gift["remaining_price"] == 0:
                template_gift = format_gift(gift)
                gifts.append(template_gift)

        return render_giftlist(session, gifts, "Les souhaits déjà offerts")


    @app.route('/giftlist/started', methods=["GET"])
    def list_started():
        '''
        Route for listing gifts that are partly gifted
        '''
        if not session.get('logged_in'):
            return redirect("/", code=302)

        db = get_db()

        user = db.users.find_one({'_id': ObjectId(session.get('logged_as'))})
        user_families = user['families']

        gifts = list()
        for gift in db.gifts.find({"owner_families": {"$in": user_families}}):
            if (str(gift["owner"]) == session.get('logged_as')) or ('price' not in gift):
                continue

            if gift["remaining_price"] > 0 and gift["remaining_price"] < gift["price"]:
                template_gift = format_gift(gift)
                gifts.append(template_gift)

        return render_giftlist(session, gifts, "Les souhaits où il manque une contribution")


    @app.route('/giftlist/participated/<userid>', methods=["GET"])
    def list_participated(userid):
        '''
        Route for gifts where the user has contributed
        '''
        if not session.get('logged_in'):
            return redirect("/", code=302)

        db = get_db()

        user = db.users.find_one({'_id': ObjectId(session.get('logged_as'))})
        user_families = user['families']

        gifts = list()
        for gift in db.gifts.find({"owner_families": {"$in": user_families}}):
            if str(gift["owner"]) == session.get('logged_as'):
                continue

            if str(userid) in [str(participation["user"]) for participation in gift.get("participations", [])]:
                template_gift = format_gift(gift)
                gifts.append(template_gift)

        return render_giftlist(session, gifts, "Les souhaits auxquels j'ai participé")


    def parse_participation(raw_amount):
        """ "10", "12,50" -> 12.5; None if it isn't a positive amount """
        try:
            amount = round(float((raw_amount or '').strip().replace(',', '.')), 2)
        except ValueError:
            return None
        if not math.isfinite(amount) or amount <= 0:
            return None
        return amount


    @app.route('/participate', methods=["POST"])
    def participate():
        if not session.get('logged_in'):
            return redirect("/", code=302)

        db = get_db()
        data = request.form.to_dict(flat=True)
        userid = ObjectId(session.get('logged_as'))

        gift_id = to_object_id(data.get("gift_id"))
        gift = db.gifts.find_one({"_id": gift_id}) if gift_id else None
        user = db.users.find_one({"_id": userid})
        if not gift or not user or not set(gift.get("owner_families", [])) & set(user.get("families", [])):
            return message_template(session, "danger", "Ce souhait n'existe pas.")

        if gift["owner"] == userid:
            return message_template(session, "danger", "Vous ne pouvez pas participer à vos propres souhaits !")

        if "price" not in gift or gift.get("remaining_price", 0) <= 0:
            return message_template(session, "danger", "Ce souhait est déjà entièrement offert.")

        amount = parse_participation(data.get("amount"))
        if amount is None:
            return message_template(session, "danger", "La participation doit être un montant positif, par exemple 20 ou 12,50.")
        if amount > gift["remaining_price"]:
            return message_template(session, "danger", "La participation ne peut pas dépasser ce qu'il reste à financer (%s €)." % gift["remaining_price"])

        # only applies if nobody participated in the meantime (two people at the same time)
        result = db.gifts.update_one({"_id": gift_id, "remaining_price": gift["remaining_price"]}, {
            "$set": {"remaining_price": round(gift["remaining_price"] - amount, 2)},
            "$push": {"participations": {"user": userid, "name": session.get('display_name'),
                                         "amount": ('%d' % amount) if amount == int(amount) else ('%.2f' % amount)}}
        })
        if result.matched_count == 0:
            return message_template(session, "danger", "Quelqu'un vient de participer à ce souhait en même temps que vous : rechargez la page et réessayez.")

        return message_template(session, "success", "Votre participation a bien été enregistrée !")


    @app.route('/deletegift/<giftid>', methods=["POST"])
    def deletegift(giftid):
        '''
        Delete a particular gift: cannot delete if someone already made a contribution
        '''
        if not session.get('logged_in'):
            return redirect("/", code=302)

        db = get_db()

        gift = db.gifts.find_one({"_id": to_object_id(giftid)})
        if not gift:
            return message_template(session, "danger", "Le cadeau n'existe pas !")

        elif str(gift['owner']) != session['logged_as']:
            return message_template(session, "danger", "Vous ne pouvez pas supprimer un cadeau qui n'est pas à vous !")

        elif 'price' in gift and gift["remaining_price"] != gift["price"]:
            return delete_message_template(session, giftid)
        else:
            db.gifts.delete_one({"_id": ObjectId(giftid)})
            return message_template(session, "success", "Cadeau supprimé")


    @app.route('/forcedelete/<giftid>', methods=["POST"])
    def forcedeletegift(giftid):
        '''
        Force delete a particular gift: for when we got the gift
        '''
        if not session.get('logged_in'):
            return redirect("/", code=302)

        db = get_db()

        gift = db.gifts.find_one({"_id": to_object_id(giftid)})
        if not gift:
            return message_template(session, "danger", "Le cadeau n'existe pas !")

        elif str(gift['owner']) != session['logged_as']:
            return message_template(session, "danger", "Vous ne pouvez pas supprimer un cadeau qui n'est pas à vous !")

        else:
            db.gifts.delete_one({"_id": ObjectId(giftid)})
            return message_template(session, "success", "Cadeau supprimé")


    @app.route('/updategift/<giftid>', methods=["GET"])
    def updategiftform(giftid):
        if not session.get('logged_in'):
            return redirect("/", code=302)

        db = get_db()

        gift = db.gifts.find_one({"_id": to_object_id(giftid)})
        if not gift:
            return message_template(session, "danger", "Le cadeau n'existe pas !")

        elif str(gift['owner']) != session['logged_as']:
            return message_template(session, "danger", "Vous ne pouvez pas supprimer un cadeau qui n'est pas à vous !")

        else:
            template_data = get_common_info(session)
            template_data['gift'] = gift
            template_data['disabled'] = 'disabled' if gift['price'] != gift['remaining_price'] else ''

            return render_template('updategift.html', **template_data)


    @app.route('/updategift/<giftid>', methods=["POST"])
    def updategift(giftid):
        if not session.get('logged_in'):
            return redirect("/", code=302)

        db = get_db()

        gift = db.gifts.find_one({"_id": to_object_id(giftid)})
        if not gift:
            return message_template(session, "danger", "Le cadeau n'existe pas !")

        elif str(gift['owner']) != session['logged_as']:
            return message_template(session, "danger", "Vous ne pouvez pas supprimer un cadeau qui n'est pas à vous !")

        else:
            content = request.form.to_dict(flat=True)
            print("raw gift data %s" % str({k: v[:200] for k, v in content.items() if k != 'csrf_token'}), file=sys.stderr)

            try:
                update_data = format_update_data(content)

                image_warning = None
                if content.get('image', '').strip():
                    # if the new image can't be fetched, keep the current one
                    image, image_warning = resolve_image(content['image'], fallback=None)
                    if image:
                        update_data['image'] = image

                db.gifts.update_one({"_id": ObjectId(giftid)}, {"$set": update_data})
            except Exception as e:
                return message_template(session, "danger", f"Erreur lors de la mise à jour {str(e)}")

            if image_warning:
                return message_template(session, "warning", "Cadeau mis à jour, mais l'image n'a pas changé. %s" % image_warning)
            return message_template(session, "success", "Cadeau mis à jour")


    def count_documents(collection, query):
        # production runs pymongo 3.0 (no count_documents), recent pymongo has no cursor.count().
        # Look on the class: on a collection, any unknown name is a sub-collection (db.users.foo is
        # the collection "users.foo"), so hasattr(collection, ...) is always true.
        if hasattr(type(collection), 'count_documents'):
            return collection.count_documents(query)
        return collection.find(query).count()


    def too_many_login_failures(db, username):
        since = datetime.datetime.utcnow() - datetime.timedelta(seconds=LOGIN_FAILURE_WINDOW)
        return count_documents(db.login_failures, {'username': username, 'at': {'$gte': since}}) >= MAX_LOGIN_FAILURES


    MIN_PASSWORD_LENGTH = 8
    MAX_PASSWORD_LENGTH = 200


    def password_form(message_type=None, message=None, status_code=200):
        template_data = get_common_info(session)
        template_data.update(message_type=message_type, message_content=message,
                             min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)
        response = app.make_response(render_template('change_password.html', **template_data))
        response.status_code = status_code
        return response


    @app.route('/password', methods=['GET'])
    def change_password_form():
        if not session.get('logged_in'):
            return redirect("/", code=302)
        return password_form()


    @app.route('/password', methods=['POST'])
    def change_password():
        '''
        Everyone can choose their own password. The current one is asked for, so someone using
        a session left open can't take over the account; wrong guesses count as failed logins.
        '''
        if not session.get('logged_in'):
            return redirect("/", code=302)

        db = get_db()
        user = db.users.find_one({'_id': to_object_id(session.get('logged_as'))})
        if not user:
            session.clear()
            return redirect("/", code=302)

        current = request.form.get('current_password', '')
        new = request.form.get('new_password', '')

        if too_many_login_failures(db, user['username']):
            return password_form('danger', "Trop d'essais avec un mauvais mot de passe. Réessayez dans 15 minutes.", 429)

        ok, _ = security.check_password(user.get('password'), current)
        if not ok:
            db.login_failures.insert_one({'username': user['username'], 'at': datetime.datetime.utcnow()})
            return password_form('danger', "Le mot de passe actuel n'est pas le bon.", 400)

        if len(new) < MIN_PASSWORD_LENGTH or len(new) > MAX_PASSWORD_LENGTH:
            return password_form('danger', "Le nouveau mot de passe doit faire au moins %d caractères." % MIN_PASSWORD_LENGTH, 400)
        if new != request.form.get('new_password_again', ''):
            return password_form('danger', "Les deux nouveaux mots de passe ne sont pas identiques.", 400)
        if new == current:
            return password_form('danger', "Le nouveau mot de passe est le même que l'actuel.", 400)

        manage_users.set_password(db, user['username'], new)
        session['csrf_token'] = security.new_csrf_token()
        return password_form('success', "Votre mot de passe a été changé. Utilisez-le à votre prochaine connexion.")


    @app.route('/login', methods=['POST'])
    def login():
        db = get_db()
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')

        if too_many_login_failures(db, username):
            flash("Trop de tentatives de connexion pour ce compte. Réessayez dans 15 minutes.")
            return redirect("/", code=302)

        user = db.users.find_one({"username": username}) if username else None
        if user:
            ok, needs_rehash = security.check_password(user.get('password'), password)
        else:
            security.spend_password_check_time(password)
            ok, needs_rehash = False, False

        if not ok:
            db.login_failures.insert_one({'username': username, 'at': datetime.datetime.utcnow()})
            flash("Identifiant ou mot de passe incorrect.")  # same message either way: doesn't reveal which names exist
            return redirect("/", code=302)

        if needs_rehash:
            db.users.update_one({'_id': user['_id']}, {'$set': {'password': security.hash_password(password)}})
        db.login_failures.delete_many({'username': username})

        session.clear()  # fresh session at each login
        session['logged_in'] = True
        session['logged_as'] = str(user['_id'])
        session['display_name'] = user['name']
        session['csrf_token'] = security.new_csrf_token()
        return redirect("/home", code=302)


    @app.route("/logout")
    def logout():
        session.clear()
        return redirect("/", code=302)


import admin  # noqa: E402,F401  registers the /admin pages (needs everything above)
