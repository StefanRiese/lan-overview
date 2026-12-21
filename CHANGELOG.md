# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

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
