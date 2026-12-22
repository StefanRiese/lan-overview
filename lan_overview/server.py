"""HTTP server of the overview page, and the command line.

Behind nginx, which serves the sites themselves and passes /, /_overview/ and
/api/ here. /_overview/settings.html holds the settings, the sites and the server's status.
Changes are only accepted from the overview page itself: JSON content type (a
foreign page cannot send that without a CORS preflight, which is never allowed)
and no cross-site Sec-Fetch-Site / Origin.
"""

import argparse
import json
import mimetypes
import os
import re
import secrets
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

from . import __version__
from .deploy import DeployError, deploy, remove
from .pages import SITE_NAME, scan_sites
from .status import collect as collect_status
from .status import health
from .uploads import DEFAULT_KEY, Gate, write_key
from .store import Invalid, Store, clean_config, clean_link, clean_order, clean_settings, clean_site

MAX_BODY = 256 * 1024
STATIC_FILE = re.compile(r"[a-z0-9][a-z0-9.-]*\.(html|js|css|svg|png|ico)")
LINK_PATH = re.compile(r"/api/links/([0-9a-f]{12})")
ICON_PATH = re.compile(r"/api/icon/([0-9a-f]{12})")
SITE_PATH = re.compile(r"/api/sites/([a-z0-9][a-z0-9-]*)")
FILES_PATH = re.compile(r"/api/sites/([a-z0-9][a-z0-9-]*)/files")
DEPLOY_LOCK = threading.Lock()  # one upload or removal at a time
TYPES = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".ico": "image/x-icon",
         ".html": "text/html", ".png": "image/png", ".json": "application/json", ".wasm": "application/wasm"}
# a picture from another site, or a stored icon: never run scripts from it on this origin
SANDBOX = "default-src 'none'; style-src 'unsafe-inline'; sandbox"


def default_static():
    here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
    return here if os.path.isdir(here) else "/usr/share/lan-overview/static"


def merged_sites(sites_dir, overrides):
    """The found sites with the overrides from the settings applied."""
    out = []
    for site in scan_sites(sites_dir):
        o = overrides.get(site["name"], {})
        out.append({**site,
                    "own": {"title": site["title"], "desc": site["desc"], "icon": site["icon"]},
                    "title": o.get("title") or site["title"],
                    "desc": o.get("desc") or site["desc"],
                    "choice": o.get("icon", "auto"),
                    "hidden": o.get("hidden", False)})
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "lan-overview"
    sys_version = ""
    cfg = None    # argparse namespace, set by serve()
    store = None  # Store
    gate = None   # uploads.Gate

    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the browser left the page before the answer: nothing to report

    # -- replies
    def send(self, status, body=b"", ctype=None, headers=()):
        self.send_response(status)
        if ctype:
            self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def reply(self, status, data=None, headers=()):
        body = b"" if data is None else json.dumps(data, ensure_ascii=False).encode()
        self.send(status, body, "application/json; charset=utf-8" if data is not None else None,
                  [("Cache-Control", "no-store"), *headers])

    def send_file(self, path, cache="no-cache", sandbox=False, replace=None):
        try:
            with open(path, "rb") as f:
                body = f.read()
        except OSError:
            return self.reply(404, {"error": "not found"})
        if replace:
            for k, v in replace.items():
                body = body.replace(k.encode(), v.encode())
        ext = os.path.splitext(path)[1].lower()
        ctype = TYPES.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype == "application/json":
            ctype += "; charset=utf-8"
        headers = [("Cache-Control", cache), ("X-Content-Type-Options", "nosniff")]
        if sandbox:
            headers.append(("Content-Security-Policy", SANDBOX))
        self.send(200, body, ctype, headers)

    # -- checks
    def same_site(self):
        """Refuse changes that a page on another site makes the browser send."""
        if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            return False
        origin = self.headers.get("Origin")
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host", "")
        return origin is None or urlsplit(origin).netloc == host

    def body(self):
        """The JSON body of a change request; replies and returns None if it is not acceptable."""
        if not self.same_site():
            return self.reply(403, {"error": "only from the overview page"})
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            return self.reply(415, {"error": "send JSON"})
        size = int(self.headers.get("Content-Length") or 0)
        if size <= 0 or size > MAX_BODY:
            return self.reply(413, {"error": "request too large"})
        try:
            return json.loads(self.rfile.read(size))
        except (ValueError, UnicodeDecodeError):
            return self.reply(400, {"error": "invalid JSON"})

    def change(self, clean, apply):
        """Common path of PUT/POST: read, check, apply, reply."""
        data = self.body()
        if data is None:
            return
        try:
            value = clean(data)
        except Invalid as e:
            return self.reply(400, {"error": str(e)})
        status, result = apply(value)
        self.reply(status, result)

    # -- uploads
    def uploads_state(self):
        if not self.gate.enabled():
            return "off"
        return "on" if os.access(self.cfg.sites, os.W_OK) else "no-access"

    def upload_allowed(self):
        """Same site, uploads on, and the right password in X-Upload-Password; replies if not."""
        if not self.same_site():
            self.reply(403, {"error": "only from the overview page"})
            return False
        state = self.uploads_state()
        if state == "off":
            self.reply(403, {"error": "uploads are off: run lan-overview set-upload-password on the server"})
            return False
        if state == "no-access":
            self.reply(403, {"error": "the service may not write the site folder: "
                                      "run lan-overview set-upload-password on the server"})
            return False
        if not self.gate.check(self.headers.get("X-Upload-Password", "")):
            self.reply(401, {"error": "wrong password"})
            return False
        return True

    def upload_site(self, name):
        if not self.upload_allowed():
            return
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/zip":
            return self.reply(415, {"error": "send a zip archive"})
        size = int(self.headers.get("Content-Length") or 0)
        if size <= 0:
            return self.reply(411, {"error": "empty upload"})
        if size > self.cfg.max_upload * 1024 * 1024:
            return self.reply(413, {"error": f"larger than {self.cfg.max_upload} MB"})
        tmp = os.path.join(self.cfg.sites, f".upload-{name}-{secrets.token_hex(4)}.zip")
        try:
            with open(tmp, "wb") as f:
                left = size
                while left > 0:
                    chunk = self.rfile.read(min(left, 1024 * 1024))
                    if not chunk:
                        return self.reply(400, {"error": "the upload broke off"})
                    f.write(chunk)
                    left -= len(chunk)
            with DEPLOY_LOCK:
                files, total, replaced = deploy(self.cfg.sites, name, tmp)
        except DeployError as e:
            return self.reply(400, {"error": str(e)})
        except OSError as e:
            return self.reply(500, {"error": f"could not write the site: {e.strerror}"})
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
        print(f"site /{name}/ {'updated' if replaced else 'added'} from the page: {files} files", flush=True)
        self.reply(200, {"name": name, "files": files, "size": total, "replaced": replaced})

    def remove_site(self, name):
        if not self.upload_allowed():
            return
        try:
            with DEPLOY_LOCK:
                remove(self.cfg.sites, name)
        except DeployError as e:
            return self.reply(404, {"error": str(e)})
        except OSError as e:
            return self.reply(500, {"error": f"could not remove the site: {e.strerror}"})
        print(f"site /{name}/ removed from the page", flush=True)
        self.reply(204)

    # -- routes
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = urlsplit(self.path).path
        cfg = self.cfg
        if path in ("/", "/index.html"):
            return self.send_file(os.path.join(cfg.static, "index.html"), replace={"{{VERSION}}": __version__})
        if path.startswith("/_overview/"):
            name = path[len("/_overview/"):]
            if STATIC_FILE.fullmatch(name):
                return self.send_file(os.path.join(cfg.static, name))
            return self.reply(404, {"error": "not found"})
        if path == "/api/data":
            doc = self.store.read()
            return self.reply(200, {
                "version": __version__, "host": socket.gethostname(),
                "settings": doc["settings"], "sites": merged_sites(cfg.sites, doc["sites"]),
                "links": doc["links"], "order": doc["order"], "uploads": self.uploads_state(),
            })
        if path == "/api/status":
            return self.reply(200, collect_status(cfg.sites, self.store.read()["sites"], self.server.server_address[1]))
        if path == "/api/health":
            port = self.server.server_address[1]
            web = cfg.web_url or (f"http://127.0.0.1:{port}" if cfg.serve_sites else "http://127.0.0.1")
            watch = [w.strip().removesuffix(".service") for w in cfg.watch.split(",") if w.strip()]
            return self.reply(200, health(cfg.sites, self.store.read()["sites"], web, watch, port))
        if path == "/api/config":
            return self.reply(200, self.store.export(),
                              [("Content-Disposition", 'attachment; filename="lan-overview-config.json"')])
        m = ICON_PATH.fullmatch(path)
        if m:
            found = self.store.icon(m.group(1))
            if not found:
                return self.reply(404, {"error": "no icon"})
            return self.send(200, found[1], found[0], [
                ("Cache-Control", "max-age=604800"),  # the page asks with ?v=<iconv>
                ("Content-Security-Policy", SANDBOX), ("X-Content-Type-Options", "nosniff")])
        if cfg.serve_sites:
            return self.serve_site(path)
        self.reply(404, {"error": "not found"})

    def serve_site(self, path):
        """Development and tests only: serve the site folders (nginx does that in production)."""
        parts = [p for p in unquote(path).split("/") if p]
        if not parts or not SITE_NAME.fullmatch(parts[0]) or any(p.startswith(".") for p in parts):
            return self.reply(404, {"error": "not found"})
        full = os.path.realpath(os.path.join(self.cfg.sites, *parts))
        if not full.startswith(os.path.realpath(self.cfg.sites) + os.sep):
            return self.reply(404, {"error": "not found"})
        if os.path.isdir(full):
            if not path.endswith("/"):
                return self.send(301, headers=[("Location", path + "/")])
            full = os.path.join(full, "index.html")
        self.send_file(full)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/api/links":
            return self.change(clean_link, self.store.add_link)
        if path == "/api/uploads/check":
            if self.upload_allowed():
                self.reply(204)
            return
        self.reply(404, {"error": "not found"})

    def do_PUT(self):
        path = urlsplit(self.path).path
        s = self.store
        if path == "/api/settings":
            return self.change(clean_settings, s.set_settings)
        if path == "/api/order":
            return self.change(clean_order, lambda v: s.set_order(*v))
        if path == "/api/config":
            def load(doc):
                s.replace(doc)
                threading.Thread(target=s.fetch_missing_icons, daemon=True).start()
                return 204, None
            return self.change(clean_config, load)
        m = FILES_PATH.fullmatch(path)
        if m:
            return self.upload_site(m.group(1))
        m = SITE_PATH.fullmatch(path)
        if m:
            return self.change(clean_site, lambda v: s.set_site(m.group(1), v))
        m = LINK_PATH.fullmatch(path)
        if m:
            return self.change(clean_link, lambda v: s.change_link(m.group(1), v))
        self.reply(404, {"error": "not found"})

    def do_DELETE(self):
        path = urlsplit(self.path).path
        m = SITE_PATH.fullmatch(path)
        if m:
            return self.remove_site(m.group(1))
        m = LINK_PATH.fullmatch(path)
        if not m:
            return self.reply(404, {"error": "not found"})
        if not self.same_site():
            return self.reply(403, {"error": "only from the overview page"})
        status, result = self.store.remove_link(m.group(1))
        self.reply(status, result)

    def log_message(self, fmt, *args):  # to the journal, without the client address
        if self.command not in ("GET", "HEAD") or (len(args) > 1 and not str(args[1]).startswith(("2", "3"))):
            print(f"{self.command} {self.path} -> {args[1] if len(args) > 1 else ''}", flush=True)


def set_upload_password(args):
    import getpass
    import grp
    import pwd

    if args.off:
        try:
            os.remove(args.upload_key)
        except FileNotFoundError:
            pass
        print("uploads from the page are off")
        return 0
    if sys.stdin.isatty():
        password = getpass.getpass("Upload password: ")
        if password != getpass.getpass("Again: "):
            print("the two did not match", file=sys.stderr)
            return 1
    else:
        password = sys.stdin.readline().rstrip("\n")
    if len(password) < 8:
        print("use at least 8 characters", file=sys.stderr)
        return 1
    try:
        user = pwd.getpwnam("lan-overview")
        group = grp.getgrnam("lan-overview").gr_gid
    except KeyError:
        user = group = None
    try:
        write_key(args.upload_key, password, group if os.geteuid() == 0 else None)
    except OSError as e:
        print(f"could not write {args.upload_key}: {e}", file=sys.stderr)
        return 1
    if user and os.geteuid() == 0 and os.path.isdir(args.sites):
        # the service replaces sites: it must own the site folder and the sites in it
        for top, _dirs, names in os.walk(args.sites):
            os.chown(top, user.pw_uid, group)
            for n in names:
                os.chown(os.path.join(top, n), user.pw_uid, group, follow_symlinks=False)
        print(f"{args.sites} now belongs to lan-overview")
    print("uploads from the page are on (edit mode: Add site, and Update or Remove on a site's card)")
    return 0


def make_store(cfg):
    return Store(cfg.state, cfg.config, os.path.join(os.path.dirname(cfg.config), "icons"))


def serve(cfg):
    # a handler class of its own, so that two servers in one process (tests) do not share settings
    handler = type("Handler", (Handler,), {"cfg": cfg, "store": make_store(cfg), "gate": Gate(cfg.upload_key)})
    threading.Thread(target=handler.store.fetch_missing_icons, daemon=True).start()
    server = ThreadingHTTPServer((cfg.listen, cfg.port), handler)
    print(f"lan-overview {__version__} on http://{cfg.listen}:{server.server_port}/", flush=True)
    if cfg.ready_file:  # tests: tell which port was picked
        with open(cfg.ready_file, "w") as f:
            f.write(str(server.server_port))
    server.serve_forever()


def main(argv=None):
    p = argparse.ArgumentParser(prog="lan-overview", description="Start page of the home network.")
    p.add_argument("--version", action="version", version=f"lan-overview {__version__}")
    p.add_argument("--state", default=os.environ.get("STATE_DIRECTORY", "/var/lib/lan-overview").split(":")[0],
                   help="where settings, links and icons are kept (default: $STATE_DIRECTORY or %(default)s)")
    p.add_argument("--config", default="/etc/lan-overview/config.json",
                   help="starting config, used on the first start only; icons for it in icons/ next to it")
    p.add_argument("--listen", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8081)
    p.add_argument("--sites", default="/var/www/sites", help="folder with one folder per site")
    p.add_argument("--web-url", default="",
                   help="where /api/health asks the web server for the pages (default: http://127.0.0.1)")
    p.add_argument("--watch", default="nginx",
                   help="services that must run, comma-separated, for /api/health (default: %(default)s)")
    p.add_argument("--upload-key", default=DEFAULT_KEY,
                   help="the upload password's hash (default: %(default)s); uploads are off without it")
    p.add_argument("--max-upload", type=int, default=300, help="largest upload in MB (default: %(default)s)")
    p.add_argument("--static", default=default_static(), help=argparse.SUPPRESS)
    p.add_argument("--serve-sites", action="store_true", help="also serve the sites (development)")
    p.add_argument("--ready-file", help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="command", metavar="[command]",
                           description="without a command: run the server")
    sub.add_parser("export", help="print the current config (the same as the settings download)")
    sub.add_parser("import", help="replace everything by a config file (stop the server first)").add_argument("file")
    sub.add_parser("check", help="check a config file").add_argument("file")
    dep = sub.add_parser("deploy", help="put a site on the server as /<name>/ (replaces the old version)",
                         description="Copies a built site into the site folder and swaps it in at once. "
                                     "SOURCE is a folder, a tar archive, or - for a tar archive on stdin.")
    dep.add_argument("name", help="the site's address: /<name>/")
    dep.add_argument("source", help="folder with index.html at the top, a .tar(.gz), or -")
    sub.add_parser("remove", help="take a site off the server").add_argument("name")
    pw = sub.add_parser("set-upload-password", help="turn on uploads from the page (as root), or --off",
                        description="Stores the password for adding, updating and removing sites on the "
                                    "overview page, and lets the service write the site folder.")
    pw.add_argument("--off", action="store_true", help="turn uploads off again")
    args = p.parse_args(argv)

    if args.command is None:
        return serve(args)
    if args.command == "set-upload-password":
        return set_upload_password(args)
    if args.command in ("deploy", "remove"):
        try:
            if args.command == "remove":
                remove(args.sites, args.name)
                print(f"removed /{args.name}/")
                return 0
            files, size, replaced = deploy(args.sites, args.name, args.source)
        except (DeployError, OSError) as e:
            print(f"lan-overview {args.command}: {e}", file=sys.stderr)
            return 1
        print(f"{'updated' if replaced else 'added'} /{args.name}/: {files} files, {size / 1024:.0f} KB")
        return 0
    if args.command == "export":
        json.dump(make_store(args).export(), sys.stdout, ensure_ascii=False, indent=1)
        print()
        return 0
    try:
        with open(args.file, encoding="utf-8") as f:
            doc = clean_config(json.load(f))
    except (OSError, ValueError) as e:
        print(f"{args.file}: {e}", file=sys.stderr)
        return 1
    if args.command == "check":
        print(f"{args.file}: ok ({len(doc['links'])} links, {len(doc['sites'])} site settings)")
        return 0
    make_store(args).replace(doc, os.path.join(os.path.dirname(os.path.abspath(args.file)), "icons"))
    if hasattr(os, "geteuid") and os.geteuid() == 0:  # the service's user must keep writing its state
        st = os.stat(args.state)
        for top, _dirs, names in os.walk(args.state):
            os.chown(top, st.st_uid, st.st_gid)
            for n in names:
                os.chown(os.path.join(top, n), st.st_uid, st.st_gid)
    print(f"imported {len(doc['links'])} links; icons not in the file are fetched on the next start")
    return 0
