# coding: utf8
'''
Admin pages (/admin): list participants, add them, change their families, give them a new
password and delete them. Only for users whose document has "is_admin": true, which is set
from the server with `manage_users.py admin <username>`, never from the website.

The admin check runs on every request to /admin..., GET and POST (blueprint before_request),
so hiding the menu link is only cosmetic.
'''
import re

from flask import Blueprint, abort, g, redirect, render_template, request, session

import manage_users
import passphrase
import routes

MAX_NAME_LENGTH = 50
MAX_FAMILY_LENGTH = 50
USERNAME_REGEX = r'^[A-Za-z0-9._-]{2,30}$'

bp = Blueprint('admin', __name__, url_prefix='/admin')


# ------------------------------------------------------------------ current user, for every page

@routes.app.before_request
def load_current_user():
    '''
    Loads the logged in user once per request. A session whose user was deleted is closed
    (otherwise every page would fail for them).
    '''
    g.current_user = None
    if not session.get('logged_in'):
        return
    user_id = routes.to_object_id(session.get('logged_as'))
    user = routes.get_db().users.find_one({'_id': user_id}) if user_id else None
    if not user:
        session.clear()
        return redirect('/', code=302)
    g.current_user = user


def current_user_is_admin():
    user = getattr(g, 'current_user', None)
    return bool(user) and user.get('is_admin') is True


@routes.app.context_processor
def inject_is_admin():
    return {'is_admin': current_user_is_admin()}


# ------------------------------------------------------------------ admin check

@bp.before_request
def require_admin():
    if not session.get('logged_in'):
        return redirect('/', code=302)
    if not current_user_is_admin():
        response = routes.app.make_response(
            routes.message_template(session, 'danger', "Cette page est réservée aux administrateurs."))
        response.status_code = 403
        return response


@bp.after_request
def no_cache(response):
    # admin pages may show a new password: keep them out of the browser cache / history
    response.headers['Cache-Control'] = 'no-store'
    return response


# ------------------------------------------------------------------ helpers

def admin_page(template, **data):
    template_data = routes.get_common_info(session)
    template_data.update(data)
    return render_template(template, **template_data)


def admin_message(message_type, message, status_code=200):
    response = routes.app.make_response(admin_page('admin/message.html', message_type=message_type, message_content=message))
    response.status_code = status_code
    return response


def find_user_or_404(user_id):
    user_id = routes.to_object_id(user_id)
    user = routes.get_db().users.find_one({'_id': user_id}) if user_id else None
    if not user:
        abort(404)
    return user


def is_self(user):
    return str(user['_id']) == session.get('logged_as')


def families_from_form(form):
    '''
    Ticked existing families + new ones typed as "Smith, Dupond" -> ['Smith', 'Dupond']
    (no duplicates, order kept). Raises ValueError.
    '''
    families = []
    for family in form.getlist('family') + (form.get('new_families') or '').split(','):
        family = ' '.join(family.split())
        if not family:
            continue
        if len(family) > MAX_FAMILY_LENGTH:
            raise ValueError("Le nom de famille « %s… » est trop long (%d caractères au plus)." % (family[:20], MAX_FAMILY_LENGTH))
        if family not in families:
            families.append(family)
    if not families:
        raise ValueError("Il faut au moins une famille.")
    return families


def all_families(db):
    return sorted(set(f for user in db.users.find({}, {'families': 1}) for f in user.get('families', [])), key=str.lower)


# ------------------------------------------------------------------ pages

@bp.route('', methods=['GET'])
def users():
    db = routes.get_db()
    wish_counts = {}
    for gift in db.gifts.find({}, {'owner': 1}):
        wish_counts[gift['owner']] = wish_counts.get(gift['owner'], 0) + 1

    users = []
    for user in sorted(db.users.find(), key=lambda u: (u.get('name') or '').lower()):
        users.append({
            'id': str(user['_id']),
            'username': user.get('username'),
            'name': user.get('name'),
            'families': user.get('families', []),
            'is_admin': user.get('is_admin') is True,
            'wishes': wish_counts.get(user['_id'], 0),
        })
    return admin_page('admin/users.html', users=users, families=all_families(db))


@bp.route('/users', methods=['POST'])
def add_user():
    db = routes.get_db()
    username = request.form.get('username', '').strip()
    name = ' '.join(request.form.get('name', '').split())

    if not re.match(USERNAME_REGEX, username):
        return admin_message('danger', "L'identifiant doit faire de 2 à 30 caractères, sans espace ni accent "
                                       "(lettres, chiffres, point, tiret, tiret bas).", 400)
    if not name or len(name) > MAX_NAME_LENGTH:
        return admin_message('danger', "Le nom affiché est obligatoire (%d caractères au plus)." % MAX_NAME_LENGTH, 400)
    try:
        families = families_from_form(request.form)
        password = passphrase.generate_password()
        manage_users.add_user(db, username, name, families, password)
    except (ValueError, manage_users.UserError) as e:
        return admin_message('danger', str(e), 400)

    user = db.users.find_one({'username': username})
    return admin_page('admin/password.html', user=user, password=password, new_user=True)


@bp.route('/users/<user_id>', methods=['GET'])
def edit_user(user_id):
    db = routes.get_db()
    user = find_user_or_404(user_id)
    wishes = routes.count_documents(db.gifts, {'owner': user['_id']})
    return admin_page('admin/user.html', user=user, wishes=wishes, is_self=is_self(user), families=all_families(db))


@bp.route('/users/<user_id>/families', methods=['POST'])
def update_families(user_id):
    db = routes.get_db()
    user = find_user_or_404(user_id)
    try:
        families = families_from_form(request.form)
    except ValueError as e:
        return admin_message('danger', str(e), 400)

    db.users.update_one({'_id': user['_id']}, {'$set': {'families': families}})
    # gifts keep a copy of their owner's families (used to decide who sees them)
    db.gifts.update_many({'owner': user['_id']}, {'$set': {'owner_families': families}})
    return admin_message('success', "Familles de %s : %s." % (user['name'], ', '.join(families)))


@bp.route('/users/<user_id>/password', methods=['POST'])
def reset_password(user_id):
    db = routes.get_db()
    user = find_user_or_404(user_id)
    password = passphrase.generate_password()
    manage_users.set_password(db, user['username'], password)
    return admin_page('admin/password.html', user=user, password=password, new_user=False)


@bp.route('/users/<user_id>/delete', methods=['POST'])
def delete_user(user_id):
    db = routes.get_db()
    user = find_user_or_404(user_id)
    if is_self(user):
        return admin_message('danger', "Vous ne pouvez pas supprimer votre propre compte depuis le site.", 400)

    if request.form.get('confirm') != 'yes':
        wishes = routes.count_documents(db.gifts, {'owner': user['_id']})
        return admin_page('admin/delete.html', user=user, wishes=wishes)

    deleted = db.gifts.delete_many({'owner': user['_id']}).deleted_count
    db.users.delete_one({'_id': user['_id']})
    db.login_failures.delete_many({'username': user['username']})
    # their contributions to other people's gifts stay, so the amounts left to give remain right
    return admin_message('success', "%s a été supprimé(e), avec %d souhait%s." % (user['name'], deleted, 's' if deleted > 1 else ''))


routes.app.register_blueprint(bp)
