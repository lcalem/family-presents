
## Presentation

This small project was made to organize the presents for my family.
Every registered member of the family can add wishes, and can see wishes from other members of the family.
Everyone can then claim a wish to say "I will buy this" and the wish disappear from the "available" list in order to avoid two people buying the same gift.
You can also contribute to a gift without buying it entirely, and the system keeps track of the remaining amount missing from this gift, which can be helpful for group gifts.

![alt text](https://github.com/lcalem/family-presents/blob/master/img/interface.png)

## How to install

Guide intended for technical people, I don't have a general install yet sorry.

1. Go on your server
2. Clone the repo `git clone git@github.com:lcalem/family-presents.git`
3. Set the listening ports with `export PROJECT_PORT=80` and `export PROJECT_HTTPS_PORT=443` or whatever port you want to use
4. `cd` in the repo and build the docker using `make build_prod`
5. Up the server and the DB using `make run_all_prod`
6. Go in the db container (`docker exec -it docker_mongo_prod_1 mongo`) and set the active db to "data" (mongo> `use data`)
7. Add the users of your system (the password is asked for, and stored hashed with PBKDF2):
   `docker-compose -f docker/docker-compose-prod.yml exec server_prod python3 /app/manage_users.py add <USERNAME> "<DISPLAY_NAME>" Smith Dupond`
   (`... manage_users.py password <USERNAME>` to change a password, `... manage_users.py list` to list users)
8. Give yourself access to the admin page (`/admin`, "Admin" in the top bar):
   `docker-compose -f docker/docker-compose-prod.yml exec server_prod python3 /app/manage_users.py admin <USERNAME>`
   (`admin --remove <USERNAME>` takes it back). From the admin page you can list, add and delete participants,
   change their families and give them a new password (three words, shown once).

After this procedure the website should be up and running on your server, to make it accessible from a specific URL you own you then need to make a DNS redirection to your server IP.


## Updating the server automatically

The server can update itself whenever `master` changes on GitHub, without opening anything on your router: see [deploy/README.md](deploy/README.md).


## Preview locally (no Docker, no database)

To try changes on your computer, `dev/run_local.py` starts the site with an in-memory fake database filled with a few family members and sample wishes. Nothing is saved: each restart starts from scratch.

```bash
python3 -m venv .venv
.venv/bin/pip install -r dev/requirements-local.txt
.venv/bin/python dev/run_local.py
```

Then open http://localhost:5055 and log in as `moi` / `moi` (or `alice` / `alice`, `bob` / `bob`). Templates and CSS changes show up when you reload the page; Python changes need a restart.


## Tests

The tests run the site on a fake in-memory database and fake websites, so they need neither Docker, MongoDB nor internet:

```bash
python3 -m venv .venv && .venv/bin/pip install -r tests/requirements.txt
.venv/bin/python -m pytest
```

They cover the security rules (passwords, logins, forms, links, participations, which addresses images may be downloaded from, `manage_users.py`) and the image formats people paste. GitHub runs them on every pull request, on Python 3.6 like the server and on a current Python.


## Security notes

- **Passwords** are stored with PBKDF2. Accounts created with the old MD5 hashes are protected automatically (the MD5 hash is wrapped in PBKDF2 at startup, then fully re-hashed at the next login), so nobody has to change their password.
- **Logins** are throttled: after 10 failed attempts in 15 minutes, that username is blocked for 15 minutes.
- **Everyone can change their own password** ("Changer mon mot de passe" in the menu, `/password`). The current password is asked for, and wrong ones count as failed logins.
- **Sessions** are signed with a key kept in `shared_images/.secret_key` (created on first start), or the `SECRET_KEY` environment variable if set. Deleting that file logs everyone out.
- **Image links** are downloaded by the server only from public addresses on ports 80/443, so the site can't be used to reach other machines on your network. `IMAGE_FETCH_ALLOW_PRIVATE=1` lifts that for local testing only; never set it on the server.
