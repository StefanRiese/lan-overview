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

**Settings & status** (`/_overview/settings.html`, the overview's gear) holds everything about
the server, in tabs that can be linked directly (`settings.html#sites`, …):

- **Page:** title and subtitle, the theme (automatic, light or dark), the names of the sections
  and whether each is shown.
- **Sites:** every site folder with its size, files and last change, and whether it
  answers; add a site, upload a new version or remove one (with the upload password, see
  [From the settings page](#from-the-settings-page)).
- **Server, Services, Ports:** system, uptime, load, memory and disks, the running
  systemd services and the open TCP ports, updated every 30 seconds.
- **Backup:** all settings and links as one file to download, or to load.

Everything is stored on the server, so every device sees the same pages:

- **Edit cards** (a button on the settings page, or `/#edit`) lets you add, change, remove and
  arrange the overview's cards. Drag them with the mouse, or use ‹ › on phones. Found sites can
  get another title, description or icon, or be hidden.
- **Icons:** *Automatic* uses the linked page's own icon, which the server fetches when the link
  is saved. If there is none, a symbol matching the name is used ("Drucker", "OctoPrint" → printer,
  "Plex" → TV, …), else the first letter. A symbol or the letter can also be chosen.
- Cards open in a new tab. On phones they show only the icon, title and address.

Sites are put on the server with `lan-overview deploy` (see [Sites](#sites)). What it does not
do: it does not check whether the other pages in the network are up, and it sends no alerts
(but [Home Assistant](#home-assistant) can).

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

## Sites

A site is a folder in `/var/www/sites/<name>/` with an `index.html` at the top, served at
`/<name>/`. Its `<title>`, `<meta name="description">` and icon (`<link rel="icon">`) are what the
overview shows. Put a built site there with `deploy`, as root on the server:

```sh
lan-overview deploy shop ./dist            # a folder: adds /shop/, or replaces it
lan-overview deploy shop site.tar.gz       # a tar archive
lan-overview remove shop                   # takes /shop/ off the server
```

The new version is unpacked next to the old one and swapped in at once, so visitors never see a
half-copied site; if anything fails, the old one stays. Hidden files (`.git`, `.DS_Store`, …)
are left out, files get the rights nginx needs, and links are not followed. The name may have
small letters, digits and `-`.

`-` reads a tar archive from stdin, so a site can go up from another computer in one line:

```sh
tar -C dist -cz . | ssh root@server lan-overview deploy shop -
# in a Proxmox container (CT 107 here), through the Proxmox host:
tar -C dist -cz . | ssh root@proxmox pct exec 107 -- lan-overview deploy shop -
```

### From the settings page

Sites can also be added, updated and removed on the settings page, protected by an upload password.
This is off until you set one on the server, as root:

```sh
lan-overview set-upload-password          # asks for it; at least 8 characters
lan-overview set-upload-password --off    # uploads off again
```

This stores a salted hash in `/etc/lan-overview/upload-password` and hands the site folder to the
service's user, which needs to write there. Then, on the settings page's
**Sites** tab: **+ Add site**, and **⇪ Update** (new version) or **×** (remove) on a site's row. Upload the built site as a
zip: `index.html` at the top, or one folder with `index.html` in it (as when you zip `dist/`).
The page remembers the password until the tab is closed. Uploads go through the same checks and
the same swap as `deploy`; they are limited to 300 MB (`--max-upload`).

nginx must let big uploads through to the overview: see `location ^~ /api/sites/` in
`nginx-example.conf` (installs from before 1.5.0: add that block to your site and reload nginx).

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

The service runs as the system user `lan-overview`; its state is in `/var/lib/lan-overview/`.
(Up to 1.4.0 it was a dynamic user with the state in `/var/lib/private/lan-overview/`; the 1.5.0
package moves it.)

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
| `PUT /api/sites/<name>/files` | add or replace a site: a zip archive (`Content-Type: application/zip`), password in `X-Upload-Password` |
| `DELETE /api/sites/<name>` | remove a site (password in `X-Upload-Password`) |
| `POST /api/uploads/check` | `204` if the password in `X-Upload-Password` is right |
| `PUT /api/order` | `{section, keys}`: the order of one section |
| `GET /api/icon/<id>` | a link's fetched icon |
| `GET /api/config`, `PUT /api/config` | download or replace the whole config |
| `GET /api/status` | the status page's data: server, site folders, running services, open ports |
| `GET /api/health` | a flat summary for monitoring, with one overall state (see [Home Assistant](#home-assistant)) |

## Home Assistant

`GET /api/health` is made for polling, for example from Home Assistant's
[RESTful integration](https://www.home-assistant.io/integrations/rest/): one request, flat values,
and one overall state. On each request the server asks the web server for the overview and every
site (a `HEAD` request to `http://127.0.0.1/<name>/`), so `ok` means the pages really answer.

```json
{
 "ok": true, "problems": [],
 "host": "webserver", "version": "1.3.0", "time": "2026-12-22T09:00:00+01:00",
 "booted": "2026-12-21T19:02:11+01:00", "uptime": 50269,
 "load_1m": 0.02, "load_5m": 0.03, "load_15m": 0.0,
 "memory_used_percent": 9.4, "disk_used_percent": 22.1, "disk_free": 3121152000,
 "web_server_ok": true, "overview_ms": 4,
 "overview": {"ok": true, "status": 200, "ms": 4, "path": "/"},
 "sites_total": 3, "sites_ok": 3,
 "sites": {"skadis": {"ok": true, "status": 200, "ms": 3, "path": "/skadis/", "title": "Skadis Generator", "size": 25165824,
                      "files": 14, "changed": "2026-12-21T13:54:02+01:00", "hidden": false}},
 "services_running": 10, "services": {"nginx": true},
 "ports": [80]
}
```

- **`ok`** is false when the overview or a site does not answer (an error or no answer), or a
  watched service is not running. **`problems`** says what, one line each.
- **`services`**: the watched services, `true` if running. Set them with `--watch`
  (default `nginx`), e.g. `--watch nginx,lan-overview` in `/etc/default/lan-overview`.
- **`--web-url`**: where the pages are asked for (default `http://127.0.0.1`). nginx must answer
  there, which the example config does.
- **`ports`**: TCP ports open to the network (not only to the server itself).
- Folders without an `index.html` are not sites and are not checked.

In Home Assistant (`configuration.yaml`; use the server's address or name):

```yaml
rest:
  - resource: http://192.168.1.19/api/health
    scan_interval: 60
    timeout: 20
    binary_sensor:
      - name: Webserver problem
        unique_id: webserver_problem
        device_class: problem
        value_template: "{{ not value_json.ok }}"
      - name: Webserver nginx
        unique_id: webserver_nginx
        device_class: running
        value_template: "{{ value_json.services.get('nginx', false) }}"
    sensor:
      # one per page: "OK", the HTTP error, or "no answer"; details as attributes
      - name: Webserver page Overview
        unique_id: webserver_page_overview
        value_template: >-
          {% set p = value_json.overview %}
          {{ 'OK' if p.ok else (p.status or 'no answer') }}
        json_attributes_path: "$.overview"
        json_attributes: [ok, status, ms, path]
      - name: Webserver page Skadis
        unique_id: webserver_page_skadis
        value_template: >-
          {% set p = value_json.sites.get('skadis') %}
          {{ 'missing' if not p else 'OK' if p.ok else (p.status or 'no answer') }}
        json_attributes_path: "$.sites.skadis"
        json_attributes: [ok, status, ms, path, title, size, files, changed]
      - name: Webserver problems
        unique_id: webserver_problems
        value_template: "{{ value_json.problems | count }}"
        json_attributes: [problems]
      - name: Webserver sites OK
        unique_id: webserver_sites_ok
        value_template: "{{ value_json.sites_ok }}/{{ value_json.sites_total }}"
      - name: Webserver memory used
        unique_id: webserver_memory_used
        unit_of_measurement: "%"
        state_class: measurement
        value_template: "{{ value_json.memory_used_percent }}"
      - name: Webserver disk used
        unique_id: webserver_disk_used
        unit_of_measurement: "%"
        state_class: measurement
        value_template: "{{ value_json.disk_used_percent }}"
      - name: Webserver load
        unique_id: webserver_load
        state_class: measurement
        value_template: "{{ value_json.load_5m }}"
      - name: Webserver booted
        unique_id: webserver_booted
        device_class: timestamp
        value_template: "{{ value_json.booted }}"
      - name: Webserver version
        unique_id: webserver_version
        value_template: "{{ value_json.version }}"
```

Copy the `Webserver page Skadis` sensor for every site (its folder name in place of `skadis`).
A site whose folder is removed shows `missing`.

If the server cannot be reached at all, these entities become *unavailable* (not "problem"), so
an alert should trigger on both: `binary_sensor.webserver_problem` turning `on` or `unavailable`.

## Security

- **Network:** the server only listens on `127.0.0.1`. nginx in front restricts access to private
  networks.
- **Changes:** only accepted from the overview page itself (JSON content type, same origin), so a
  foreign web page opened in a LAN browser cannot change anything.
- **Input checks:** all input is checked: lengths, http/https addresses only, known icon choices,
  site names.
- **Icons:** fetched icons are only stored if they are images. They are served with a sandboxing
  Content-Security-Policy, so an SVG cannot run scripts.
- **Sites from the page:** only with the upload password (off until one is set). It is checked
  slowly (PBKDF2) and each wrong guess adds a pause. Archives cannot write outside the new site;
  links, hidden files and oversized archives are refused or left out. Note that a site runs on
  the same address as the overview, so whoever may upload a site could also change the overview
  with it: give the password only to people who may change both.
- **Service sandbox:** the systemd service runs as its own unprivileged user in a strict
  sandbox. It can write its state directory and the site folder (`/var/www/sites`), and the
  site folder only after `set-upload-password` handed it over.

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

## License

[MIT](LICENSE)
