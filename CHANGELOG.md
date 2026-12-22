# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.4.0] - 2026-12-22

### Added
- `lan-overview deploy <name> <source>` puts a built site on the server as `/<name>/`, from a
  folder, a tar archive, or a tar archive on stdin (`-`, for one line over SSH). The new version
  is swapped in at once; if anything fails, the old one stays. Hidden files are left out and the
  rights are set for nginx. `lan-overview remove <name>` takes a site off.

## [1.3.0] - 2026-12-22

### Added
- `GET /api/health`: a flat summary for monitoring (Home Assistant's RESTful integration and the
  like). The server asks the web server for the overview and every site itself, and reports one
  overall state (`ok` and a list of `problems`), a status for each page (the overview and every
  site: answers or not, HTTP status, response time, path), the watched services, memory, disk,
  load, boot time and open ports. README has a ready Home Assistant configuration with a sensor
  per page.
- Options `--watch` (services that must run, default `nginx`) and `--web-url` (where the pages
  are asked for, default `http://127.0.0.1`).

## [1.2.0] - 2026-12-21

### Added
- Server status page at `/_overview/status.html`, linked in the overview's footer: the server
  (system, uptime, load, memory, disks), every site folder with size, files and last change (and
  whether the browser gets an answer from it), the running services and the open TCP ports.
  It reads `/proc`, the cgroup tree and the unit files, so it works inside the service's sandbox
  and needs no change to nginx. New `GET /api/status`.

## [1.1.1] - 2026-12-21

### Fixed
- Settings saved by an older version get the defaults of newer settings (a 1.0.0 config had no
  theme, so the server sent none).

## [1.1.0] - 2026-12-21

### Added
- Theme in the settings: Automatic (follows each device's light or dark mode, as before), Light or
  Dark. Stored with the other settings, so it applies to every device; the browser remembers it,
  so the page opens in the right colours at once.

## [1.0.0] - 2026-12-21

### Added
- Start page with three sections: sites found on the same server, other pages in the network, and
  links anyone in the LAN adds.
- Settings on the page (gear icon): page title and subtitle, section names, showing or hiding
  sections, settings download and load.
- Edit mode for the cards: add, change, remove and arrange (drag, or ‹ › on phones). Found sites
  can be renamed, described, given another icon or hidden. Links can move between sections.
- Icons: the linked page's own icon (fetched by the server), else a symbol matching the name
  (26 symbols, German and English keywords), else the first letter; selectable per card.
- One config format for the starting config (`/etc/lan-overview/config.json`), the settings
  download, `lan-overview export`/`import` and the template `config.example.json`.
- Cards open in a new tab. On phones they show only the icon, title and address.
- Debian package with a sandboxed systemd service and an nginx example site.
