"""Finding the icon of a linked page."""

import re
import ssl
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlsplit

from . import __version__
from .pages import parse_head

ICON_MAX = 512 * 1024
TIMEOUT = 3

# LAN devices often have self-signed certificates: the icon is only a picture, so no check
INSECURE = ssl.create_default_context()
INSECURE.check_hostname = False
INSECURE.verify_mode = ssl.CERT_NONE


def fetch(url, limit=ICON_MAX):
    """(final url, content type, bytes) of url; raises on errors and bodies over limit."""
    req = urllib.request.Request(url, headers={"User-Agent": f"lan-overview/{__version__}"})
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=INSECURE) as r:
        if urlsplit(r.geturl()).scheme not in ("http", "https"):
            raise ValueError("not http")
        data = r.read(limit + 1)
        if len(data) > limit:
            raise ValueError("too large")
        return r.geturl(), r.headers.get_content_type(), data


def image_type(data):
    """Content type of an image by its first bytes; None if it is no image we serve."""
    for magic, kind in ((b"\x89PNG", "image/png"), (b"\x00\x00\x01\x00", "image/x-icon"),
                        (b"GIF8", "image/gif"), (b"\xff\xd8\xff", "image/jpeg")):
        if data.startswith(magic):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    head = data[:2000].lstrip().lower()
    if head.startswith((b"<svg", b"<?xml", b"<!--")) and re.search(rb"<svg[\s>]", head):
        return "image/svg+xml"
    return None


def find_icon(url):
    """(content type, bytes) of the best icon of the page at url, or None.

    Tries the icons the page names (best first), then /favicon.ico. Gives up at
    once if the address does not answer, so saving a link never waits long.
    """
    base, candidates = url, []
    try:
        base, ctype, page = fetch(url)
        if ctype in ("text/html", "application/xhtml+xml"):
            head = parse_head(page.decode("utf-8", "replace"))
            candidates = [urljoin(base, h) for _, h in sorted(head.icons, key=lambda t: -t[0])]
    except urllib.error.HTTPError:  # the server answers, just not with a page
        pass
    except Exception:  # unreachable
        return None
    candidates.append(urljoin(base, "/favicon.ico"))
    for c in list(dict.fromkeys(candidates))[:4]:
        if urlsplit(c).scheme not in ("http", "https"):
            continue
        try:
            _, _, data = fetch(c)
        except Exception:  # noqa: S112 - a missing icon is normal, try the next one
            continue
        kind = image_type(data)
        if kind:
            return kind, data
    return None
