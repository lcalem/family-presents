# coding: utf8
'''
Add users, reset passwords and list users, with properly hashed passwords.
Run it inside the production container, for example:

    docker-compose -f docker/docker-compose-prod.yml exec server_prod python3 /app/manage_users.py list
    docker-compose -f docker/docker-compose-prod.yml exec server_prod python3 /app/manage_users.py add alice "Alice" Smith Dupond
    docker-compose -f docker/docker-compose-prod.yml exec server_prod python3 /app/manage_users.py password alice
    docker-compose -f docker/docker-compose-prod.yml exec server_prod python3 /app/manage_users.py admin alice

"admin" gives access to the admin page of the site (/admin), "admin --remove" takes it back.
Admin rights can only be given here, not from the site.

Passwords are asked for interactively, so they don't end up in your shell history.
'''
import argparse
import getpass
import sys

import security


def connect_db():
    from routes import connect_db as routes_connect_db  # same database settings as the site
    return routes_connect_db()


def ask_password():
    while True:
        password = getpass.getpass('Mot de passe : ')
        if len(password) < 8:
            print('Au moins 8 caractères, s\'il vous plaît.')
            continue
        if getpass.getpass('Encore une fois : ') != password:
            print('Les deux ne correspondent pas, on recommence.')
            continue
        return password


class UserError(Exception):
    '''A problem to show to the person (CLI or admin page), e.g. a username already taken.'''


def check_username_free(db, username):
    if db.users.find_one({'username': username}):
        raise UserError('Le nom d\'utilisateur "%s" existe déjà.' % username)


def add_user(db, username, name, families, password):
    check_username_free(db, username)
    db.users.insert_one({
        'username': username,
        'name': name,
        'families': list(families),
        'password': security.hash_password(password),
    })


def set_password(db, username, password):
    result = db.users.update_one({'username': username}, {'$set': {'password': security.hash_password(password)}})
    if result.matched_count == 0:
        raise UserError('Pas d\'utilisateur "%s".' % username)
    db.login_failures.delete_many({'username': username})


def set_admin(db, username, is_admin):
    change = {'$set': {'is_admin': True}} if is_admin else {'$unset': {'is_admin': ''}}
    if db.users.update_one({'username': username}, change).matched_count == 0:
        raise UserError('Pas d\'utilisateur "%s".' % username)


def password_status(stored):
    if security.is_legacy_md5(stored):
        return 'ancien MD5 (sera protégé automatiquement)'
    if isinstance(stored, str) and stored.startswith(security.WRAPPED_PREFIX):
        return 'MD5 protégé (passera en PBKDF2 à la prochaine connexion)'
    return 'PBKDF2'


def list_users(db):
    users = list(db.users.find())
    for user in sorted(users, key=lambda u: u.get('username', '')):
        print('%-15s %-20s %-30s %-6s %s' % (user.get('username'), user.get('name'), ', '.join(user.get('families', [])),
                                             'admin' if user.get('is_admin') is True else '',
                                             password_status(user.get('password'))))
    return users


def main(argv=None, db=None):
    parser = argparse.ArgumentParser(description='Gestion des utilisateurs du site de cadeaux.')
    sub = parser.add_subparsers(dest='command')

    add = sub.add_parser('add', help='ajouter un utilisateur')
    add.add_argument('username', help='identifiant de connexion')
    add.add_argument('name', help='nom affiché, par exemple "Alice"')
    add.add_argument('families', nargs='+', help='familles (au moins une), par exemple Smith Dupond')

    pw = sub.add_parser('password', help='changer le mot de passe d\'un utilisateur')
    pw.add_argument('username')

    sub.add_parser('list', help='lister les utilisateurs')

    adm = sub.add_parser('admin', help='donner (ou retirer avec --remove) l\'accès à la page d\'administration')
    adm.add_argument('username')
    adm.add_argument('--remove', action='store_true', help='retirer les droits d\'administration')

    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 1

    db = db if db is not None else connect_db()
    try:
        run_command(db, args)
    except UserError as e:
        raise SystemExit(str(e))
    return 0


def run_command(db, args):
    if args.command == 'add':
        check_username_free(db, args.username)  # before asking for a password
        add_user(db, args.username, args.name, args.families, ask_password())
        print('Utilisateur "%s" ajouté.' % args.username)
    elif args.command == 'password':
        set_password(db, args.username, ask_password())
        print('Mot de passe de "%s" changé.' % args.username)
    elif args.command == 'list':
        list_users(db)
    elif args.command == 'admin':
        set_admin(db, args.username, not args.remove)
        if args.remove:
            print('"%s" n\'est plus administrateur.' % args.username)
        else:
            print('"%s" est administrateur : page /admin du site.' % args.username)


if __name__ == '__main__':
    sys.exit(main())
