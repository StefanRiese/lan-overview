"""Everything the overview keeps: one config document plus the fetched icons.

The document (config.json in the state directory) has the same format as the
starting config in /etc/lan-overview/config.json, as config.example.json and
as the settings download, so each can stand in for the other:

    {"settings": {"title", "subtitle", "theme", "sections": {"sites"|"network"|"mine": {"name", "hidden"}}},
     "sites":    {"<folder>": {"title", "desc", "icon", "hidden"}},   overrides of found sites
     "links":    [{"id", "section", "title", "url", "desc", "icon", ...}],
     "order":    {"sites": [names], "network": [ids], "mine": [ids]}}
"""

import copy
import json
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
from urllib.parse import urlsplit

from .icons import find_icon, image_type

FORMAT = 1
MAX_LINKS = 300
SECTIONS = ("sites", "network", "mine")
THEMES = ("auto", "light", "dark")  # auto: each device's own light or dark setting
LINK_SECTIONS = ("network", "mine")
ICON_CHOICE = re.compile(r"auto|letter|sym:[a-z-]{1,30}")
LINK_ID = re.compile(r"[0-9a-f]{12}")
SITE_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
ICON_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
INTERNAL = ("favicon", "iconv")  # link fields the server keeps for itself

DEFAULT_SETTINGS = {
    "title": "Overview",
    "subtitle": "Web pages in the home network. Only reachable from inside the LAN.",
    "theme": "auto",
    "sections": {
        "sites": {"name": "Sites on this server", "hidden": False},
        "network": {"name": "Other pages in the network", "hidden": False},
        "mine": {"name": "My links", "hidden": False},
    },
}


class Invalid(ValueError):
    """A request or config with wrong content; the message says what."""


# ---- checking input

def text(body, key, limit, required=False):
    value = body.get(key, "")
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise Invalid(f"{key} must be text")
    value = " ".join(value.split())  # no control characters or line breaks
    if len(value) > limit:
        raise Invalid(f"{key} is longer than {limit} characters")
    if required and not value:
        raise Invalid(f"{key} is missing")
    return value


def flag(body, key):
    value = body.get(key, False)
    if not isinstance(value, bool):
        raise Invalid(f"{key} must be true or false")
    return value


def icon_choice(body):
    icon = body.get("icon", "auto") or "auto"
    if not isinstance(icon, str) or not ICON_CHOICE.fullmatch(icon):
        raise Invalid("unknown icon choice")
    return icon


def http_url(value):
    if value and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", value):
        value = "http://" + value
    parts = urlsplit(value)
    try:
        port_ok = parts.port is None or 0 < parts.port < 65536
    except ValueError:
        port_ok = False
    if parts.scheme not in ("http", "https") or not parts.hostname or not port_ok \
            or not re.fullmatch(r"[a-z0-9.\-\[\]:]+", parts.hostname):
        raise Invalid("address must be an http or https address")
    return value


def need_object(body):
    if not isinstance(body, dict):
        raise Invalid("expected a JSON object")
    return body


def clean_link(body):
    need_object(body)
    section = body.get("section", "mine")
    if section not in LINK_SECTIONS:
        raise Invalid("section must be network or mine")
    return {
        "section": section,
        "title": text(body, "title", 80, required=True),
        "url": http_url(text(body, "url", 500, required=True)),
        "desc": text(body, "desc", 200),
        "icon": icon_choice(body),
    }


def clean_site(body):
    need_object(body)
    return {
        "title": text(body, "title", 80),  # empty: the site's own title
        "desc": text(body, "desc", 200),
        "icon": icon_choice(body),
        "hidden": flag(body, "hidden"),
    }


def clean_settings(body):
    need_object(body)
    sections = body.get("sections", {})
    if not isinstance(sections, dict):
        raise Invalid("sections must be an object")
    out = {
        "title": text(body, "title", 80) or DEFAULT_SETTINGS["title"],
        "subtitle": text(body, "subtitle", 200),
        "theme": body.get("theme", "auto"),
        "sections": {},
    }
    if out["theme"] not in THEMES:
        raise Invalid("theme must be auto, light or dark")
    for sec in SECTIONS:
        s = sections.get(sec, {})
        if not isinstance(s, dict):
            raise Invalid(f"sections.{sec} must be an object")
        out["sections"][sec] = {
            "name": text(s, "name", 60) or DEFAULT_SETTINGS["sections"][sec]["name"],
            "hidden": flag(s, "hidden"),
        }
    return out


def clean_order(body):
    need_object(body)
    section, keys = body.get("section"), body.get("keys")
    if section not in SECTIONS or not isinstance(keys, list) or len(keys) > MAX_LINKS \
            or not all(isinstance(k, str) and 0 < len(k) <= 500 for k in keys):
        raise Invalid("expected {section, keys}")
    return section, list(dict.fromkeys(keys))  # without duplicates


def clean_config(doc):
    """A complete, checked config document from a template, backup or old state."""
    need_object(doc)
    out = {"format": FORMAT, "settings": clean_settings(doc.get("settings", {})),
           "sites": {}, "links": [], "order": {}}
    sites = doc.get("sites", {})
    if not isinstance(sites, dict):
        raise Invalid("sites must be an object")
    for name, override in sites.items():
        if not SITE_NAME.fullmatch(name):
            raise Invalid(f"sites: bad folder name {name!r}")
        out["sites"][name] = clean_site(override)
    links = doc.get("links", [])
    if not isinstance(links, list) or len(links) > MAX_LINKS:
        raise Invalid(f"links must be a list of at most {MAX_LINKS}")
    seen = set()
    for i, item in enumerate(links):
        try:
            link = clean_link(item)
        except Invalid as e:
            raise Invalid(f"links[{i}]: {e}") from None
        link_id = item.get("id", "")
        if not (isinstance(link_id, str) and LINK_ID.fullmatch(link_id)) or link_id in seen:
            link_id = secrets.token_hex(6)
        seen.add(link_id)
        icon_file = item.get("icon_file", "")
        if icon_file:
            if not (isinstance(icon_file, str) and ICON_FILE.fullmatch(icon_file)):
                raise Invalid(f"links[{i}]: bad icon_file")
            link["icon_file"] = icon_file
        for key in ("added", "changed"):
            if isinstance(item.get(key), str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", item[key]):
                link[key] = item[key]
        out["links"].append({"id": link_id, **link})
    order = doc.get("order", {})
    if not isinstance(order, dict):
        raise Invalid("order must be an object")
    for sec in SECTIONS:
        if sec in order:
            out["order"][sec] = clean_order({"section": sec, "keys": order[sec]})[1]
    return out


def with_defaults(settings):
    """Settings saved by an older version, completed with the defaults of newer settings."""
    out = copy.deepcopy(DEFAULT_SETTINGS)
    if isinstance(settings, dict):
        sections = settings.get("sections")
        out.update({k: v for k, v in settings.items() if k != "sections"})
        if isinstance(sections, dict):
            for sec in SECTIONS:
                if isinstance(sections.get(sec), dict):
                    out["sections"][sec].update(sections[sec])
    return out


# ---- the store

class Store:
    """config.json and icons/<id> in the state directory."""

    def __init__(self, state_dir, template=None, template_icons=None):
        self.dir = state_dir
        self.file = os.path.join(state_dir, "config.json")
        self.icons_dir = os.path.join(state_dir, "icons")
        self.lock = threading.Lock()
        os.makedirs(self.icons_dir, exist_ok=True)
        if not os.path.exists(self.file):
            self._start(template, template_icons)

    def _start(self, template, template_icons):
        """First start: begin with the starting config (if there is one), else empty."""
        doc = {}
        if template and os.path.exists(template):
            with open(template, encoding="utf-8") as f:
                doc = json.load(f)
        self.replace(clean_config(doc), template_icons)

    # -- the document
    def _read(self):
        try:
            with open(self.file, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            doc = {}
        doc["settings"] = with_defaults(doc.get("settings"))
        for key, empty in (("sites", {}), ("links", []), ("order", {})):
            doc.setdefault(key, empty)
        return doc

    def _write(self, doc):
        # write a new file and rename it over the old one: never half-written
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".save.")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        os.chmod(tmp, 0o644)
        os.replace(tmp, self.file)

    def read(self):
        with self.lock:
            return self._read()

    def export(self):
        """The document as a config file: without the server's own icon bookkeeping."""
        doc = self.read()
        doc["format"] = FORMAT
        doc["links"] = [{k: v for k, v in x.items() if k not in INTERNAL} for x in doc["links"]]
        return doc

    def replace(self, doc, icons_from=None):
        """Replace everything by a checked document; icons come from icons_from or are fetched again."""
        with self.lock:
            shutil.rmtree(self.icons_dir, ignore_errors=True)
            os.makedirs(self.icons_dir, exist_ok=True)
            for link in doc["links"]:
                icon_file = link.pop("icon_file", "")
                if icon_file and icons_from:
                    try:
                        with open(os.path.join(icons_from, icon_file), "rb") as f:
                            data = f.read(512 * 1024)
                    except OSError:
                        continue
                    kind = image_type(data)
                    if kind:
                        with open(os.path.join(self.icons_dir, link["id"]), "wb") as f:
                            f.write(data)
                        link["favicon"], link["iconv"] = kind, int(time.time())
            self._write(doc)

    # -- changes; each returns (status, result)
    def set_settings(self, settings):
        with self.lock:
            doc = self._read()
            doc["settings"] = settings
            self._write(doc)
        return 200, settings

    def set_site(self, name, override):
        with self.lock:
            doc = self._read()
            doc["sites"][name] = override
            self._write(doc)
        return 200, override

    def set_order(self, section, keys):
        with self.lock:
            doc = self._read()
            doc["order"][section] = keys
            self._write(doc)
        return 204, None

    def add_link(self, link):
        with self.lock:
            doc = self._read()
            if len(doc["links"]) >= MAX_LINKS:
                return 409, {"error": f"at most {MAX_LINKS} links"}
            link = {"id": secrets.token_hex(6), **link, "added": time.strftime("%Y-%m-%d")}
            doc["links"].append(link)
            self._write(doc)
        return 201, self.update_icon(link["id"], link["url"]) or link

    def change_link(self, link_id, link):
        with self.lock:
            doc = self._read()
            for i, old in enumerate(doc["links"]):
                if old.get("id") == link_id:
                    doc["links"][i] = new = {**old, **link, "changed": time.strftime("%Y-%m-%d")}
                    self._write(doc)
                    break
            else:
                return 404, {"error": "no such link"}
        if new["url"] != old.get("url") or "favicon" not in old:
            new = self.update_icon(link_id, new["url"]) or new
        return 200, new

    def remove_link(self, link_id):
        with self.lock:
            doc = self._read()
            rest = [x for x in doc["links"] if x.get("id") != link_id]
            if len(rest) == len(doc["links"]):
                return 404, {"error": "no such link"}
            doc["links"] = rest
            self._write(doc)
            try:
                os.remove(os.path.join(self.icons_dir, link_id))
            except OSError:
                pass
        return 204, None

    # -- icons
    def update_icon(self, link_id, url):
        """Fetch the icon of a link's page (outside the lock: takes up to seconds) and record it."""
        found = find_icon(url)
        with self.lock:
            doc = self._read()
            for x in doc["links"]:
                if x.get("id") == link_id and x.get("url") == url:
                    path = os.path.join(self.icons_dir, link_id)
                    if found:
                        with open(path + ".tmp", "wb") as f:
                            f.write(found[1])
                        os.replace(path + ".tmp", path)
                    elif os.path.exists(path):
                        os.remove(path)
                    x["favicon"] = found[0] if found else ""
                    x["iconv"] = int(time.time())
                    self._write(doc)
                    return x
        return None

    def icon(self, link_id):
        """(content type, bytes) of a link's stored icon, or None."""
        with self.lock:
            kind = next((x.get("favicon") for x in self._read()["links"] if x.get("id") == link_id), "")
            try:
                with open(os.path.join(self.icons_dir, link_id), "rb") as f:
                    data = f.read()
            except OSError:
                return None
        return (kind, data) if kind and data else None

    def fetch_missing_icons(self):
        """Links that never had their icon looked up (new config, import): do it once."""
        for x in self.read()["links"]:
            if "favicon" not in x:
                self.update_icon(x["id"], x["url"])
