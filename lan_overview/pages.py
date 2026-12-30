"""What the overview lists: the site folders and the network links file."""

import os
import re
import time
from html.parser import HTMLParser

SITE_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
HTTP_URL = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)


def icon_score(attrs):
    """How good a <link> tag is as an icon (0: not an icon). Vector icons win, then bigger ones."""
    rel = attrs.get("rel", "").lower().split()
    href = attrs.get("href", "").strip()
    if not href or "mask-icon" in rel or not any("icon" in r for r in rel):
        return 0
    size = max([int(n) for n in re.findall(r"(\d+)x\d+", attrs.get("sizes", ""))] or [0])
    if "apple-touch-icon" in rel or "apple-touch-icon-precomposed" in rel:
        return 300 + min(size, 256)
    if "svg" in attrs.get("type", "") or href.lower().split("?")[0].endswith(".svg"):
        return 600  # above apple-touch-icon (at most 556), which has no margin or round corners
    return min(size, 256) or 32


class PageHead(HTMLParser):
    """Title, description and icons from the <head> of a page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.desc = ""
        self.icons = []  # (score, href)
        self._in_title = False
        self._done = False

    def handle_starttag(self, tag, attrs):
        if self._done:
            return
        a = {k: (v or "") for k, v in attrs}
        if tag == "title":
            self._in_title = True
        elif tag == "meta" and a.get("name", "").lower() == "description" and not self.desc:
            self.desc = a.get("content", "")
        elif tag == "link":
            score = icon_score(a)
            if score:
                self.icons.append((score, a["href"].strip()))
        elif tag == "body":
            self._done = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "head":
            self._done = True

    def handle_data(self, data):
        if self._in_title and not self._done:
            self.title += data

    def best_icon(self):
        return max(self.icons, key=lambda t: t[0])[1] if self.icons else ""


def parse_head(text):
    head = PageHead()
    head.feed(text)
    return head


def tidy(text):
    return " ".join(text.split())


def site_icon(name, href):
    """The icon address as the overview page uses it ("" if unusable)."""
    if not href or href.startswith("//"):
        return ""
    if HTTP_URL.fullmatch(href):
        return href
    if ":" in href.split("/")[0]:  # data:, javascript: and the like
        return ""
    if href.startswith("/"):
        return href
    return f"/{name}/" + href.removeprefix("./")


_cache = {}  # index.html path -> (mtime, entry)


def scan_sites(root):
    """One entry per site folder <root>/<name>/ that has an index.html."""
    out = []
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return out
    for name in names:
        if not SITE_NAME.fullmatch(name):  # hidden, staging (.new-*) and _icons folders
            continue
        index = os.path.join(root, name, "index.html")
        try:
            mtime = os.stat(index).st_mtime
        except OSError:
            continue
        cached = _cache.get(index)
        if cached and cached[0] == mtime:
            out.append(cached[1])
            continue
        try:
            with open(index, encoding="utf-8", errors="replace") as f:
                head = parse_head(f.read(256 * 1024))
        except OSError:
            continue
        entry = {
            "name": name,
            "title": tidy(head.title) or name,
            "desc": tidy(head.desc),
            "icon": site_icon(name, head.best_icon()),
            "built": time.strftime("%Y-%m-%d", time.localtime(mtime)),
        }
        _cache[index] = (mtime, entry)
        out.append(entry)
    return out
