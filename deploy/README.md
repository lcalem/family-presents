# Automatic deploys

`auto-deploy.sh` runs on the server every 5 minutes (cron). When `master` on GitHub has new
commits, it pulls them, rebuilds the production image and restarts the site. Updating the
website is then just merging a PR on GitHub.

- **Nothing to open on your router.** The server only fetches from GitHub; nothing on the
  internet connects to it. The repo is public, so the server doesn't need a GitHub key either.
- **Safe by default.** If the build fails, the site isn't touched. If the new version doesn't
  answer, it goes back to the previous one. Either way it won't retry that commit until a new
  one lands on `master`.
- **Your gift images stay put.** It reads where the running site keeps its images
  (`shared_images`) and refuses to deploy if that would change.
- **Your GitHub account becomes the key to the site.** Anything merged to `master` ends up
  running on your home server within minutes, so keep two-factor authentication on, and only
  merge PRs you've read.

## One-time setup (on the server, from home)

Takes about 5 minutes. Connect to the server as usual (`ssh username@local_ip`), with the user
that normally runs the docker commands. If you type `sudo docker ...` there, run the script with
`sudo` too, and add the cron line below with `sudo crontab -e`.

1. Go to the repo and check it's clean and on `master`:

   ```bash
   cd ~/family-presents   # or wherever it is
   git status
   ```

   You want `On branch master` and no modified files (untracked files like `shared_images/` are
   fine). If files are modified, keep a copy of anything you need, then `git checkout -- <file>`.

2. Fetch from GitHub over HTTPS (read-only, no key needed), and get the script:

   ```bash
   git remote set-url origin https://github.com/lcalem/family-presents.git
   git pull --ff-only
   ```

3. Check the setup. This deploys nothing:

   ```bash
   deploy/auto-deploy.sh --check
   ```

   It should end with `check: all good` and show where your images are (for example
   `/home/you/family-presents/shared_images`). If it complains about `PROJECT_HOME`, it can't
   find the images folder of the running site. Set it to the folder that contains
   `shared_images` (`PROJECT_HOME=/path/to/folder deploy/auto-deploy.sh --check`), and add the
   same `PROJECT_HOME=...` in front of the cron line below.

4. Deploy the current version once, so the site matches what you just pulled (takes a minute or
   two):

   ```bash
   deploy/auto-deploy.sh --force
   ```

   No output means it worked. Then check the site in a browser.

5. Run it every 5 minutes. Open the cron table with `crontab -e` and add this line, using the
   real path to the repo:

   ```
   */5 * * * * /home/you/family-presents/deploy/auto-deploy.sh
   ```

That's it. Next time you merge a PR, the site updates within about 5 minutes, plus build time.

## Day to day

- **What happened:** `tail -n 30 ~/.family-presents-deploy/deploy.log`
- **A deploy failed:** the log says why and the site stays on the previous version. Merge a
  fix and it deploys normally. To retry the same commit anyway (for example after fixing
  something on the server): `rm ~/.family-presents-deploy/failed`
- **Stop automatic deploys:** remove the line with `crontab -e`.
- **Deploy right now:** `deploy/auto-deploy.sh --force`

Optional settings (put them before the command in the cron line): `BRANCH` (default `master`),
`HEALTH_TIMEOUT` in seconds (default `90`), `PROJECT_HOME` (default: read from the running site).
