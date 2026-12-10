"""
Run the site locally for previewing, without Docker or MongoDB.

Uses an in-memory fake database (mongomock) filled with a few family members
and sample wishes. Nothing is saved: restarting the script starts from scratch.

    python3 -m venv .venv && .venv/bin/pip install -r dev/requirements-local.txt
    .venv/bin/python dev/run_local.py            # then open http://localhost:5055

Log in as "moi" / "moi" (or "alice" / "alice", "bob" / "bob").
"""
import hashlib
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(os.environ.get('PORT', 5055))

# images go to a throwaway folder instead of /app/images
images_dir = tempfile.mkdtemp(prefix='family-presents-images-')
for name in ('gift.png', 'surprise.png'):
    shutil.copy(os.path.join(ROOT, 'img', name), os.path.join(images_dir, name))
os.environ['IMAGES_DIR'] = images_dir

sys.path.insert(0, os.path.join(ROOT, 'src'))

import mongomock  # noqa: E402
from mongomock.collection import Collection  # noqa: E402

# production runs pymongo 3, which still has the old Collection.insert()
if not hasattr(Collection, 'insert'):
    Collection.insert = lambda self, doc, *a, **kw: self.insert_one(doc).inserted_id

import routes  # noqa: E402

db = mongomock.MongoClient().data
routes.get_db = lambda: db


def md5(text):
    return hashlib.md5(text.encode('utf-8')).hexdigest()


def seed():
    users = {}
    for username, name in [('moi', 'Moi'), ('alice', 'Alice'), ('bob', 'Bob')]:
        users[username] = db.users.insert_one({
            'name': name, 'username': username, 'password': md5(username), 'families': ['Famille'],
        }).inserted_id

    svg = (b'<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200" viewBox="0 0 200 200">'
           b'<rect width="200" height="200" rx="30" fill="#2a6f97"/><circle cx="100" cy="100" r="55" fill="#f4d35e"/>'
           b'<text x="100" y="112" font-size="34" text-anchor="middle" font-family="sans-serif" fill="#2a6f97">SVG</text></svg>')
    svg_image = routes.store_image(svg)

    def gift(owner, title, price, location, notes='', image='gift', url='', participations=()):
        remaining = price - sum(p['amount'] for p in participations)
        db.gifts.insert_one({
            'title': title, 'price': price, 'remaining_price': remaining, 'location': location,
            'url': url, 'image': image, 'notes': notes, 'owner': users[owner], 'owner_families': ['Famille'],
            'participations': [{'user': users[p['user']], 'name': p['user'].capitalize(), 'amount': str(p['amount'])}
                               for p in participations],
        })

    gift('alice', 'Pull en laine mérinos', 60, 'Uniqlo', url='https://example.com',
         notes="Taille M (pas L, il taille grand).\nCouleur : bleu marine de préférence, sinon vert sapin.\n\n"
               "Le modèle 2025, pas celui de l'an dernier !")
    gift('alice', 'Livre de cuisine', 30, 'Fnac', participations=[{'user': 'bob', 'amount': 10}, {'user': 'moi', 'amount': 10}])
    gift('alice', 'Jeu de société', 45, 'Philibert', image=svg_image, notes='Version française uniquement.')
    gift('alice', 'Plaid', 25, 'Ikea')
    gift('bob', 'Casque audio', 120, 'Boulanger', notes='Le noir, avec réduction de bruit.')
    gift('moi', 'Théière', 35, 'Mariage Frères', notes='En fonte, 1 litre environ.')


seed()

if __name__ == '__main__':
    print('Local preview on http://localhost:%d  (log in as moi / moi)' % PORT)
    routes.app.run(host='127.0.0.1', port=PORT, debug=True, use_reloader=False)
