<p align="center"><img src="static/icon.svg" width="96" height="96" alt=""></p>

<h1 align="center">lan-overview</h1>

<p align="center">
  <a href="https://github.com/StefanRiese/lan-overview/actions/workflows/ci.yml"><img src="https://github.com/StefanRiese/lan-overview/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/StefanRiese/lan-overview/releases"><img src="https://img.shields.io/github/v/release/StefanRiese/lan-overview" alt="Release"></a>
</p>

A start page and status dashboard for a small web server in the home network. It runs behind
nginx, which stays the web server: nginx serves the static sites in `/var/www/sites/<name>/` and
passes the overview, its files and its API on to lan-overview. lan-overview adds two pages:

**The overview** (`/`) shows three sections of cards:

- **Sites on this server:** the static sites that the same nginx serves from `/var/www/sites/<name>/`.
  They are found automatically: title, description and icon come from each site's own `index.html`.
- **Other pages in the network:** links to the web UIs in the LAN (router, NAS, smart home, …).
- **My links:** links anyone in the LAN adds.

**The server status** (`/_overview/status.html`, linked in the overview's footer) shows what the
server runs: system, uptime, load, memory and disks; every site folder with its size and last
change, and whether it answers; the running systemd services; and the open TCP ports. It updates
itself every 30 seconds.

Everything on the overview is set on the page itself and stored on the server, so every device
sees the same page:

- The **gear** opens the settings: page title and subtitle, the theme (automatic, light or dark),
  the names of the sections, and whether each section is shown. You can also download all settings as one file or load such a file.
- **Edit cards** (in the settings) lets you add, change, remove and arrange cards. Drag them with
  the mouse, or use ‹ › on phones. Found sites can get another title, description or icon, or be
  hidden.
- **Icons:** *Automatic* uses the linked page's own icon, which the server fetches when the link
  is saved. If there is none, a symbol matching the name is used ("Drucker", "OctoPrint" → printer,
  "Plex" → TV, …), else the first letter. A symbol or the letter can also be chosen.
- Cards open in a new tab. On phones they show only the icon, title and address.

What it does not do: it does not put sites on the server (copy a folder into `/var/www/sites/`
and it appears), it does not check whether the other pages in the network are up, and it sends
no alerts.

It is one small Python program with no dependencies beyond Python's standard library, plus plain
HTML, CSS and JavaScript. It is meant for a private network: anyone who can open the page can
change it. There is no login.

## Install (Debian 13 / Ubuntu 24.04 or newer)

Download the `.deb` from the [latest release](https://github.com/StefanRiese/lan-overview/releases/latest), then:

```sh
apt install ./lan-overview_*_all.deb    # installs and starts lan-overview.service on 127.0.0.1:8081
```

Put nginx in front of it. `/usr/share/doc/lan-overview/nginx-example.conf` has a complete site:
the overview at `/`, the static sites at `/<name>/`, and access for private networks only.

```sh
cp /usr/share/doc/lan-overview/nginx-example.conf /etc/nginx/sites-available/overview
ln -s /etc/nginx/sites-available/overview /etc/nginx/sites-enabled/
rm /etc/nginx/sites-enabled/default && nginx -t && systemctl reload nginx
```

Updates: install the newer `.deb` the same way. Settings and links are kept.
Remove with `apt remove lan-overview`; `apt purge lan-overview` also deletes the stored data.

## Configuration

All your own information lives on your server, never in this repository:

| Where | What |
|---|---|
| `/var/lib/lan-overview/config.json` | everything set on the page: settings, site changes, links, order (managed by the program) |
| `/var/lib/lan-overview/icons/` | the fetched icons |
| `/etc/lan-overview/config.json` | optional **starting config**, read once when the state is still empty |
| `/etc/lan-overview/icons/` | icon files that the starting config names (`"icon_file"`) |
| `/etc/default/lan-overview` | command-line options: address, port, site folder |

All config files share one format: the starting config, the settings download and the output of
`lan-overview export`. [`config.example.json`](config.example.json) is a template with every
setting:

```json
{
 "settings": {
  "title": "Overview",
  "subtitle": "Web pages in the home network.",
  "theme": "auto",
  "sections": {
   "sites":   {"name": "Sites on this server", "hidden": false},
   "network": {"name": "Other pages in the network", "hidden": false},
   "mine":    {"name": "My links", "hidden": false}
  }
 },
 "sites": {"<folder>": {"title": "", "desc": "", "icon": "auto", "hidden": false}},
 "links": [
  {"section": "network", "title": "Router", "url": "http://192.168.1.1", "desc": "", "icon": "auto", "icon_file": "router.png"}
 ],
 "order": {"sites": ["<folder>", "…"], "network": ["<link id>", "…"], "mine": ["…"]}
}
```

- **`sites`**: overrides for found sites. Empty `title`/`desc` keep the site's own.
- **`icon`**: `auto`, `letter` or `sym:<name>`. The symbol names are in `static/app.js` (`SYMBOLS`):
  printer, router, nas, server, camera, tv, music, light, home, heating, weather, energy,
  calendar, mail, cloud, photo, code, book, chart, shield, cart, food, car, game, tool, web.
- **`links[].section`**: `network` or `mine`.
- **`icon_file`**: only in a starting config. It names a file in `icons/` next to the config.
  Links without one get their page's icon fetched.
- **`id`**: optional. Missing ids are created; `order` refers to them.

Command line (as root, with the service stopped for `import`):

```sh
lan-overview export > backup.json         # the current config
lan-overview check my-config.json         # check a file
systemctl stop lan-overview && lan-overview import backup.json && systemctl start lan-overview
```

The service runs with a dynamic user, so its state is in `/var/lib/private/lan-overview/`.
`/var/lib/lan-overview` links there. Pass `--state /var/lib/private/lan-overview` to `export`
and `import`, or use the page's settings download and load.

## HTTP API

Used by the page. Changes are only accepted from the page itself: JSON requests from the same
origin.

| Request | Effect |
|---|---|
| `GET /api/data` | everything the page shows: settings, sites (with overrides), links, order, version |
| `PUT /api/settings` | page title, subtitle, sections |
| `PUT /api/sites/<name>` | override a site: `{title, desc, icon, hidden}` |
| `POST /api/links` | add a link: `{section, title, url, desc, icon}` (fetches the page's icon) |
| `PUT /api/links/<id>`, `DELETE /api/links/<id>` | change or remove a link |
| `PUT /api/order` | `{section, keys}`: the order of one section |
| `GET /api/icon/<id>` | a link's fetched icon |
| `GET /api/config`, `PUT /api/config` | download or replace the whole config |
| `GET /api/status` | the status page's data: server, site folders, running services, open ports |

## Security

- **Network:** the server only listens on `127.0.0.1`. nginx in front restricts access to private
  networks.
- **Changes:** only accepted from the overview page itself (JSON content type, same origin), so a
  foreign web page opened in a LAN browser cannot change anything.
- **Input checks:** all input is checked: lengths, http/https addresses only, known icon choices,
  site names.
- **Icons:** fetched icons are only stored if they are images. They are served with a sandboxing
  Content-Security-Policy, so an SVG cannot run scripts.
- **Service sandbox:** the systemd service runs with a dynamic unprivileged user and a strict
  sandbox. It can write only its state directory.

## Development

```sh
python3 -m lan_overview --state /tmp/lo --config tests/fixtures/config.json \
    --sites tests/fixtures/sites --serve-sites --port 8090     # http://127.0.0.1:8090/
python3 -m unittest discover -s tests -t .                   # server tests
(cd tests/browser && npm ci && npx playwright install chromium) && node tests/browser/test.mjs
ruff check .
scripts/build-deb.sh                                         # dist/lan-overview_<version>_all.deb
```

CI runs lint, the tests on Python 3.11 and 3.13, the browser test, and installs the built package
in a Debian 13 container. Releases: set the version in `lan_overview/__init__.py`, and rename
`[Unreleased]` in `CHANGELOG.md` to `[x.y.z] - date`. Then push a tag `vx.y.z`. The release
workflow builds the `.deb` and publishes it with that changelog section.
