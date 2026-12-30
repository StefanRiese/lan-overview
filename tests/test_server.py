"""Tests of the server: start it on a free port with the fixtures and talk HTTP to it."""

import contextlib
import io
import json
import os
import shutil
import socket
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from unittest import mock
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from lan_overview import __version__
from lan_overview import deploy, pages, status, uploads
from lan_overview.icons import find_icon, image_type
from lan_overview.server import main
from lan_overview.store import Invalid, clean_config, clean_link

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")
PNG = open(os.path.join(FIX, "icons", "net.png"), "rb").read()


def closed_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    """lan-overview in a thread, with its own state folder."""

    def __init__(self, config=os.path.join(FIX, "config.json"), sites=os.path.join(FIX, "sites"), extra=()):
        self.tmp = tempfile.mkdtemp()
        ready = os.path.join(self.tmp, "port")
        args = ["--state", os.path.join(self.tmp, "state"), "--config", config, "--sites", sites,
                "--upload-key", os.path.join(self.tmp, "no-upload-key"),
                "--port", "0", "--serve-sites", "--ready-file", ready, *extra]
        threading.Thread(target=main, args=(args,), daemon=True).start()
        for _ in range(100):
            if os.path.exists(ready) and open(ready).read():
                break
            time.sleep(0.05)
        self.base = f"http://127.0.0.1:{open(ready).read()}"

    def call(self, method, path, body=None, headers=None, raw=False):
        h = {"Content-Type": "application/json"} if body is not None else {}
        h.update(headers or {})
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                status, hdrs, out = r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            status, hdrs, out = e.code, e.headers, e.read()
        if raw:
            return status, hdrs, out
        return status, (json.loads(out) if out and "json" in hdrs.get("Content-Type", "") else out)

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class IconPages:
    """A tiny web server with a page that names its icon, for the icon lookup."""

    def __init__(self):
        root = self.root = tempfile.mkdtemp()
        with open(os.path.join(root, "index.html"), "w") as f:
            f.write('<html><head><link rel="mask-icon" href="/mask.svg">'
                    '<link rel="apple-touch-icon" sizes="180x180" href="/touch.png"></head></html>')
        with open(os.path.join(root, "touch.png"), "wb") as f:
            f.write(PNG)
        os.makedirs(os.path.join(root, "noicon"))
        with open(os.path.join(root, "noicon", "index.html"), "w") as f:
            f.write("<html><head><title>x</title></head></html>")

        class Quiet(SimpleHTTPRequestHandler):
            def __init__(s, *a, **k):
                super().__init__(*a, directory=root, **k)

            def log_message(s, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"

    def close(self):
        self.httpd.shutdown()
        shutil.rmtree(self.root, ignore_errors=True)


class TestPages(unittest.TestCase):
    def test_scan_sites(self):
        sites = {s["name"]: s for s in pages.scan_sites(os.path.join(FIX, "sites"))}
        self.assertEqual(sorted(sites), ["alpha", "beta"])  # not .new-gamma, _icons, empty
        self.assertEqual(sites["alpha"]["title"], "Alpha & Co")
        self.assertEqual(sites["alpha"]["desc"], "First test site.")
        self.assertEqual(sites["alpha"]["icon"], "/alpha/icon.svg")
        self.assertEqual(sites["beta"]["title"], "Beta Drucker")  # the <title> in <body> is ignored
        self.assertEqual(sites["beta"]["icon"], "")

    def test_site_icon_addresses(self):
        self.assertEqual(pages.site_icon("x", "./logo.svg"), "/x/logo.svg")
        self.assertEqual(pages.site_icon("x", "/logo.svg"), "/logo.svg")
        self.assertEqual(pages.site_icon("x", "https://a.example/i.png"), "https://a.example/i.png")
        for bad in ("javascript:alert(1)", "data:image/png;base64,xx", "//evil.example/i.png", ""):
            self.assertEqual(pages.site_icon("x", bad), "", bad)

    def test_best_icon(self):
        head = pages.parse_head('<link rel="icon" href="a.ico"><link rel="icon" sizes="96x96" href="b.png">'
                                '<link rel="mask-icon" href="m.svg"><link rel="apple-touch-icon" href="t.png">')
        self.assertEqual(head.best_icon(), "t.png")
        head = pages.parse_head('<link rel="apple-touch-icon" sizes="180x180" href="t.png">'
                                '<link rel="icon" type="image/svg+xml" href="i.svg">')
        self.assertEqual(head.best_icon(), "i.svg")


class TestChecks(unittest.TestCase):
    def test_link(self):
        link = clean_link({"title": " A  b ", "url": "192.168.1.5:8080/x", "section": "network"})
        self.assertEqual(link, {"section": "network", "title": "A b", "url": "http://192.168.1.5:8080/x",
                                "desc": "", "icon": "auto"})
        for bad in ({"title": "x", "url": "javascript:alert(1)"}, {"title": "x", "url": "ftp://a"},
                    {"title": "", "url": "http://a"}, {"title": "x", "url": "http://a b"},
                    {"title": "x" * 81, "url": "http://a"}, {"title": "x", "url": "http://a", "icon": "sym:<b>"},
                    {"title": "x", "url": "http://a", "section": "sites"}, {"title": 5, "url": "http://a"}, []):
            with self.assertRaises(Invalid, msg=bad):
                clean_link(bad)

    def test_config(self):
        doc = clean_config(json.load(open(os.path.join(HERE, "..", "config.example.json"))))
        self.assertEqual(len(doc["links"]), 4)
        self.assertTrue(all(len(x["id"]) == 12 for x in doc["links"]))
        self.assertEqual(doc["links"][2]["icon_file"], "smart-home.png")
        self.assertEqual(clean_config({})["settings"]["sections"]["mine"]["name"], "My links")
        for bad in ({"sites": {"../x": {}}}, {"links": [{"title": "x", "url": "x", "icon_file": "../etc"}]},
                    {"settings": {"title": 3}}, {"links": "no"}, {"order": {"sites": [1]}}):
            with self.assertRaises(Invalid, msg=bad):
                clean_config(bad)

    def test_image_type(self):
        self.assertEqual(image_type(PNG), "image/png")
        self.assertEqual(image_type(b"\x00\x00\x01\x00rest"), "image/x-icon")
        self.assertEqual(image_type(b'<?xml version="1.0"?><svg xmlns="x"></svg>'), "image/svg+xml")
        self.assertIsNone(image_type(b"<html><body>not an image</body></html>"))
        self.assertIsNone(image_type(b"<svgfoo>"))


class TestIcons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.web = IconPages()

    @classmethod
    def tearDownClass(cls):
        cls.web.close()

    def test_page_icon(self):
        self.assertEqual(find_icon(self.web.base + "/"), ("image/png", PNG))

    def test_no_icon(self):
        self.assertIsNone(find_icon(self.web.base + "/noicon/"))

    def test_unreachable_is_quick(self):
        t = time.time()
        self.assertIsNone(find_icon(f"http://127.0.0.1:{closed_port()}/"))
        self.assertLess(time.time() - t, 2)


class TestStatus(unittest.TestCase):
    def test_hex_address(self):
        self.assertEqual(status.hex_address("0100007F"), "127.0.0.1")
        self.assertEqual(status.hex_address("00000000"), "0.0.0.0")
        self.assertEqual(status.hex_address("00000000000000000000000001000000"), "::1")
        self.assertEqual(status.hex_address("00000000000000000000000000000000"), "::")

    def test_services_from_cgroups(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        for unit, procs in (("web.service", f"{os.getpid()}\n"), ("idle.service", ""), ("x.scope", "1\n")):
            os.makedirs(os.path.join(root, unit))
            with open(os.path.join(root, unit, "cgroup.procs"), "w") as f:
                f.write(procs)
        with open(os.path.join(root, "web.service", "memory.current"), "w") as f:
            f.write("4096\n")
        out = status.services(root)
        self.assertEqual([(s["name"], s["processes"], s["memory"]) for s in out], [("web", 1, 4096)])
        if os.path.exists("/proc/stat"):
            self.assertLess(abs(out[0]["since"] - time.time()), 3600 * 24 * 365)

    def test_health_without_web_server(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        os.makedirs(os.path.join(root, "site"))
        with open(os.path.join(root, "site", "index.html"), "w") as f:
            f.write("<title>Site</title>")
        d = status.health(root, {}, f"http://127.0.0.1:{closed_port()}", [])
        self.assertFalse(d["ok"])
        self.assertFalse(d["web_server_ok"])
        self.assertEqual((d["sites_total"], d["sites_ok"]), (1, 0))
        self.assertIsNone(d["sites"]["site"]["status"])
        self.assertIn("site site: no answer", d["problems"])

    def test_ports_on_this_machine(self):
        for p in status.ports():
            self.assertIn(p["open"], ("all", "local", "some"))


class TestDeploy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.sites = os.path.join(self.tmp, "sites")
        os.makedirs(self.sites)

    def make_site(self, title, extra=()):
        src = tempfile.mkdtemp(dir=self.tmp)
        os.makedirs(os.path.join(src, "assets"))
        os.makedirs(os.path.join(src, ".git"))
        files = {"index.html": f"<title>{title}</title>", "assets/app.js": "x", ".git/config": "secret", **dict(extra)}
        for rel, text in files.items():
            with open(os.path.join(src, rel), "w") as f:
                f.write(text)
        os.chmod(os.path.join(src, "assets", "app.js"), 0o600)
        return src

    def tar_of(self, src, names=None):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for n in names or os.listdir(src):
                tar.add(os.path.join(src, n), arcname=n)
        buf.seek(0)
        return buf

    def test_folder_then_replace(self):
        self.assertEqual(deploy.deploy(self.sites, "shop", self.make_site("One"))[0::2], (2, False))
        live = os.path.join(self.sites, "shop")
        self.assertFalse(os.path.exists(os.path.join(live, ".git")))  # hidden files stay behind
        self.assertEqual(os.stat(os.path.join(live, "assets", "app.js")).st_mode & 0o777, 0o644)
        files, _size, replaced = deploy.deploy(self.sites, "shop", self.make_site("Two"))
        self.assertTrue(replaced)
        self.assertEqual(pages.scan_sites(self.sites)[0]["title"], "Two")
        self.assertEqual(sorted(os.listdir(self.sites)), ["shop"])  # no .new-/.old- left

    def test_tar_on_stdin(self):
        src = self.make_site("Tar")
        files, _size, replaced = deploy.deploy(self.sites, "tarred", "-", stdin=self.tar_of(src))
        self.assertEqual((files, replaced), (2, False))
        self.assertTrue(os.path.isfile(os.path.join(self.sites, "tarred", "assets", "app.js")))

    def test_refused(self):
        src = self.make_site("X")
        for name in ("Bad", "-x", "../x", ".x", ""):
            with self.assertRaises(deploy.DeployError, msg=name):
                deploy.deploy(self.sites, name, src)
        empty = tempfile.mkdtemp(dir=self.tmp)
        with self.assertRaisesRegex(deploy.DeployError, "index.html"):
            deploy.deploy(self.sites, "empty", empty)
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            info = tarfile.TarInfo("../evil.html")
            info.size = 1
            tar.addfile(info, io.BytesIO(b"x"))
        buf.seek(0)
        with self.assertRaisesRegex(deploy.DeployError, "unsafe"):
            deploy.deploy(self.sites, "evil", "-", stdin=buf)
        with self.assertRaisesRegex(deploy.DeployError, "not a tar"):
            deploy.deploy(self.sites, "junk", "-", stdin=io.BytesIO(b"no archive"))
        self.assertEqual(os.listdir(self.sites), [])  # nothing half-made left over
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "evil.html")))

    def test_failed_update_keeps_the_old_site(self):
        deploy.deploy(self.sites, "keep", self.make_site("Old"))
        with self.assertRaises(deploy.DeployError):
            deploy.deploy(self.sites, "keep", tempfile.mkdtemp(dir=self.tmp))
        self.assertEqual(pages.scan_sites(self.sites)[0]["title"], "Old")

    def test_remove_and_command_line(self):
        src = self.make_site("Cli")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["--sites", self.sites, "deploy", "cli", src]), 0)
            self.assertEqual(main(["--sites", self.sites, "remove", "cli"]), 0)
        self.assertIn("added /cli/: 2 files", out.getvalue())
        self.assertEqual(os.listdir(self.sites), [])
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["--sites", self.sites, "remove", "cli"]), 1)


def zip_of(files, folder=""):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(folder + name, text)
    return buf.getvalue()


class TestUploads(unittest.TestCase):
    PW = "correct horse"

    @classmethod
    def setUpClass(cls):
        cls.pauses = (uploads.PAUSE_PER_FAILURE, uploads.PAUSE_AFTER_FAILURE)
        uploads.PAUSE_PER_FAILURE = uploads.PAUSE_AFTER_FAILURE = 0.01  # the real pauses only slow the tests
        cls.tmp = tempfile.mkdtemp()
        cls.sites = os.path.join(cls.tmp, "sites")
        shutil.copytree(os.path.join(FIX, "sites"), cls.sites)
        cls.key = os.path.join(cls.tmp, "upload-password")
        uploads.write_key(cls.key, cls.PW)
        cls.srv = Server(sites=cls.sites, extra=["--upload-key", cls.key, "--max-upload", "1"])

    @classmethod
    def tearDownClass(cls):
        uploads.PAUSE_PER_FAILURE, uploads.PAUSE_AFTER_FAILURE = cls.pauses
        cls.srv.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def put(self, name, body, password=PW, ctype="application/zip", headers=None):
        h = {"Content-Type": ctype, "X-Upload-Password": password, **(headers or {})}
        return self.srv.call("PUT", f"/api/sites/{name}/files", body, headers=h)

    def test_password_hash(self):
        stored = uploads.make_hash("secret pw")
        self.assertTrue(uploads.check_hash(stored, "secret pw"))
        self.assertFalse(uploads.check_hash(stored, "Secret pw"))
        self.assertFalse(uploads.check_hash("garbage", "secret pw"))
        self.assertNotIn("secret", stored)

    def test_add_update_remove(self):
        self.assertEqual(self.srv.call("GET", "/api/data")[1]["uploads"], "on")
        st, d = self.put("fresh", zip_of({"index.html": "<title>Fresh</title>", "a/b.js": "x"}, "dist/"))
        self.assertEqual((st, d["files"], d["replaced"]), (200, 2, False))
        self.assertEqual(self.srv.call("GET", "/fresh/a/b.js")[0], 200)  # dist/ was lifted
        st, d = self.put("fresh", zip_of({"index.html": "<title>Fresh 2</title>"}))
        self.assertEqual((st, d["replaced"]), (200, True))
        titles = {s["name"]: s["title"] for s in self.srv.call("GET", "/api/data")[1]["sites"]}
        self.assertEqual(titles["fresh"], "Fresh 2")
        st, _ = self.srv.call("DELETE", "/api/sites/fresh", headers={"X-Upload-Password": self.PW})
        self.assertEqual(st, 204)
        self.assertFalse(os.path.exists(os.path.join(self.sites, "fresh")))
        self.assertEqual([n for n in os.listdir(self.sites) if n.startswith(".upload")], [])

    def test_refused(self):
        ok_zip = zip_of({"index.html": "x"})
        self.assertEqual(self.put("nope", ok_zip, password="wrong")[0], 401)
        self.assertEqual(self.srv.call("POST", "/api/uploads/check", headers={"X-Upload-Password": "x"})[0], 401)
        self.assertEqual(self.srv.call("POST", "/api/uploads/check", headers={"X-Upload-Password": self.PW})[0], 204)
        self.assertEqual(self.put("nope", ok_zip, ctype="application/octet-stream")[0], 415)
        self.assertEqual(self.put("nope", ok_zip, headers={"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.put("nope", b"x" * (1024 * 1024 + 1))[0], 413)  # --max-upload 1
        st, d = self.put("nope", zip_of({"readme.txt": "x"}))
        self.assertEqual(st, 400)
        self.assertIn("index.html", d["error"])
        st, d = self.put("nope", zip_of({"../../evil.html": "x", "index.html": "x"}))
        self.assertEqual((st, "unsafe" in d["error"]), (400, True))
        self.assertEqual(self.put("nope", b"not a zip")[0], 400)
        self.assertFalse(os.path.exists(os.path.join(self.sites, "nope")))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "evil.html")))
        st, _ = self.srv.call("DELETE", "/api/sites/alpha", headers={"X-Upload-Password": "wrong"})
        self.assertEqual(st, 401)
        self.assertTrue(os.path.isdir(os.path.join(self.sites, "alpha")))

    def test_off_without_password_file(self):
        srv = Server()  # its --upload-key does not exist
        try:
            self.assertEqual(srv.call("GET", "/api/data")[1]["uploads"], "off")
            st, d = srv.call("PUT", "/api/sites/x/files", b"PK", headers={"Content-Type": "application/zip",
                                                                       "X-Upload-Password": "x"})
            self.assertEqual(st, 403)
            self.assertIn("set-upload-password", d["error"])
        finally:
            srv.close()

    def test_zip_details(self):
        root = os.path.join(self.tmp, "zipsites")
        os.makedirs(root)
        path = os.path.join(self.tmp, "mac.zip")
        with open(path, "wb") as f:
            f.write(zip_of({"index.html": "x", "__MACOSX/._index.html": "junk", ".DS_Store": "junk"}))
        self.assertEqual(deploy.deploy(root, "mac", path)[0], 1)
        self.assertEqual(os.listdir(os.path.join(root, "mac")), ["index.html"])

    def test_set_password_command(self):
        key = os.path.join(self.tmp, "cli-key")
        with mock.patch("sys.stdin", io.StringIO("long enough pw\n")), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--upload-key", key, "--sites", self.tmp, "set-upload-password"]), 0)
        self.assertTrue(uploads.check_hash(open(key).read(), "long enough pw"))
        self.assertEqual(os.stat(key).st_mode & 0o777, 0o640)
        with mock.patch("sys.stdin", io.StringIO("short\n")), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["--upload-key", key, "set-upload-password"]), 1)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--upload-key", key, "set-upload-password", "--off"]), 0)
        self.assertFalse(os.path.exists(key))


class TestServer(unittest.TestCase):
    """Each test gets a fresh server (and state) of its own."""

    @classmethod
    def setUpClass(cls):
        cls.web = IconPages()

    @classmethod
    def tearDownClass(cls):
        cls.web.close()

    def setUp(self):
        self.srv = Server()

    def tearDown(self):
        self.srv.close()

    def data(self):
        status, d = self.srv.call("GET", "/api/data")
        self.assertEqual(status, 200)
        return d

    def test_page_and_static(self):
        status, hdrs, body = self.srv.call("GET", "/", raw=True)
        self.assertEqual(status, 200)
        self.assertIn(f"app.js?v={__version__}".encode(), body)
        for path in ("/_overview/app.js", "/_overview/style.css", "/_overview/icon.svg",
                     "/_overview/settings.html", "/_overview/settings.js", "/_overview/status.html"):
            self.assertEqual(self.srv.call("GET", path)[0], 200, path)
        for path in ("/_overview/../lan_overview/server.py", "/_overview/%2e%2e/README.md", "/_overview/x.py",
                     "/.new-gamma/index.html", "/alpha/../../config.json", "/nope/"):
            self.assertEqual(self.srv.call("GET", path)[0], 404, path)
        self.assertEqual(self.srv.call("GET", "/alpha/")[0], 200)

    def test_status(self):
        st, d = self.srv.call("GET", "/api/status")
        self.assertEqual(st, 200)
        self.assertEqual(d["server"]["version"], __version__)
        sites = {s["name"]: s for s in d["sites"]}
        self.assertEqual(sorted(sites), ["alpha", "beta", "empty"])  # not _icons or .new-gamma
        self.assertEqual((sites["beta"]["title"], sites["beta"]["index"]), ("Beta renamed", True))
        self.assertFalse(sites["empty"]["index"])
        self.assertEqual((sites["alpha"]["files"], sites["empty"]["files"]), (2, 0))  # .keep is hidden
        self.assertGreater(sites["alpha"]["size"], 0)
        self.assertIsInstance(d["services"], list)
        self.assertIsInstance(d["ports"], list)

    def test_health(self):
        st, d = self.srv.call("GET", "/api/health")
        self.assertEqual(st, 200)
        self.assertTrue(d["web_server_ok"])
        self.assertEqual((d["overview"]["ok"], d["overview"]["status"]), (True, 200))
        self.assertEqual(d["sites"]["alpha"]["path"], "/alpha/")
        self.assertEqual(sorted(d["sites"]), ["alpha", "beta"])  # empty/ has no index.html: no site
        self.assertEqual((d["sites_total"], d["sites_ok"]), (2, 2))
        self.assertEqual((d["sites"]["alpha"]["status"], d["sites"]["beta"]["title"]), (200, "Beta renamed"))
        self.assertRegex(d["sites"]["alpha"]["changed"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
        self.assertEqual(d["version"], __version__)
        if d["services"]:  # the default watch list; nginx is not running for the tests
            self.assertIn("service nginx: not running", d["problems"])
        self.assertEqual(d["ok"], not d["problems"])

    def test_starting_config(self):
        d = self.data()
        self.assertEqual(d["settings"]["title"], "Test overview")
        self.assertEqual(d["settings"]["sections"]["sites"]["name"], "Sites on this server")
        net = [x for x in d["links"] if x["section"] == "network"]
        self.assertEqual([x["title"] for x in net][:2], ["Net one", "Router two"])
        self.assertEqual(net[0]["favicon"], "image/png")  # from icons/net.png next to the config
        status, hdrs, body = self.srv.call("GET", f"/api/icon/{net[0]['id']}?v=1", raw=True)
        self.assertEqual((status, body), (200, PNG))
        self.assertIn("sandbox", hdrs["Content-Security-Policy"])
        beta = next(s for s in d["sites"] if s["name"] == "beta")
        self.assertEqual((beta["title"], beta["own"]["title"], beta["choice"]),
                         ("Beta renamed", "Beta Drucker", "sym:printer"))

    def test_link_lifecycle(self):
        status, link = self.srv.call("POST", "/api/links", {"title": "Icon page", "url": self.web.base + "/",
                                                             "section": "mine"})
        self.assertEqual(status, 201)
        self.assertEqual(link["favicon"], "image/png")
        status, link2 = self.srv.call("PUT", f"/api/links/{link['id']}",
                                      {"title": "Moved", "url": self.web.base + "/noicon/", "section": "network",
                                       "icon": "sym:tv"})
        self.assertEqual((status, link2["section"], link2["favicon"], link2["icon"]), (200, "network", "", "sym:tv"))
        self.assertEqual(self.srv.call("GET", f"/api/icon/{link['id']}")[0], 404)
        self.assertEqual(self.srv.call("DELETE", f"/api/links/{link['id']}")[0], 204)
        self.assertEqual(self.srv.call("DELETE", f"/api/links/{link['id']}")[0], 404)
        self.assertNotIn(link["id"], [x["id"] for x in self.data()["links"]])

    def test_bad_requests(self):
        c = self.srv.call
        self.assertEqual(c("POST", "/api/links", {"title": "x", "url": "javascript:alert(1)"})[0], 400)
        self.assertEqual(c("POST", "/api/links", b"{not json", {"Content-Type": "application/json"})[0], 400)
        self.assertEqual(c("POST", "/api/links", b'{"title":"x","url":"http://a"}',
                           {"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(c("PUT", "/api/links/000000000000", {"title": "x", "url": "http://a"})[0], 404)
        self.assertEqual(c("PUT", "/api/sites/../x", {})[0], 404)
        self.assertEqual(c("PUT", "/api/order", {"section": "nope", "keys": []})[0], 400)
        self.assertEqual(c("PUT", "/api/settings", {"title": "x" * 81})[0], 400)

    def test_foreign_pages_cannot_change(self):
        link = {"title": "x", "url": "http://a"}
        for headers in ({"Origin": "http://evil.example"}, {"Sec-Fetch-Site": "cross-site"}):
            for method, path, body in (("POST", "/api/links", link), ("PUT", "/api/settings", {}),
                                       ("PUT", "/api/order", {"section": "sites", "keys": []}),
                                       ("PUT", "/api/config", {}), ("PUT", "/api/sites/alpha", {}),
                                       ("DELETE", "/api/links/000000000000", None)):
                self.assertEqual(self.srv.call(method, path, body, headers)[0], 403, (method, path, headers))
        same = {"Origin": self.srv.base, "Sec-Fetch-Site": "same-origin"}
        self.assertEqual(self.srv.call("PUT", "/api/order", {"section": "sites", "keys": []}, same)[0], 204)

    def test_settings_sites_order(self):
        c = self.srv.call
        status, s = c("PUT", "/api/settings", {"title": "Home", "subtitle": "",
                                               "sections": {"network": {"name": "LAN", "hidden": True}}})
        self.assertEqual(status, 200)
        d = self.data()
        self.assertEqual((d["settings"]["title"], d["settings"]["sections"]["network"]),
                         ("Home", {"name": "LAN", "hidden": True}))
        self.assertEqual(d["settings"]["sections"]["mine"]["name"], "My links")  # missing: default
        self.assertEqual(d["settings"]["theme"], "auto")
        self.assertEqual(c("PUT", "/api/settings", {"title": "Home", "theme": "dark"})[1]["theme"], "dark")
        self.assertEqual(c("PUT", "/api/settings", {"title": "Home", "theme": "pink"})[0], 400)
        self.assertEqual(c("PUT", "/api/sites/alpha", {"title": "", "desc": "Mine", "icon": "letter",
                                                       "hidden": True})[0], 200)
        alpha = next(s for s in self.data()["sites"] if s["name"] == "alpha")
        self.assertEqual((alpha["title"], alpha["desc"], alpha["hidden"]), ("Alpha & Co", "Mine", True))
        self.assertEqual(c("PUT", "/api/order", {"section": "sites", "keys": ["beta", "alpha", "beta"]})[0], 204)
        self.assertEqual(self.data()["order"]["sites"], ["beta", "alpha"])

    def test_config_round_trip(self):
        status, hdrs, body = self.srv.call("GET", "/api/config", raw=True)
        self.assertIn("attachment", hdrs["Content-Disposition"])
        doc = json.loads(body)
        self.assertTrue(all("favicon" not in x for x in doc["links"]))
        doc["settings"]["title"] = "Loaded"
        self.assertEqual(self.srv.call("PUT", "/api/config", doc)[0], 204)
        d = self.data()
        self.assertEqual(d["settings"]["title"], "Loaded")
        self.assertEqual([x["id"] for x in d["links"]], [x["id"] for x in doc["links"]])  # ids kept: order stays valid
        self.assertEqual(self.srv.call("PUT", "/api/config", {"links": "x"})[0], 400)


class TestOlderState(unittest.TestCase):
    def test_settings_get_new_defaults(self):
        """A config saved before a setting existed (1.0.0 had no theme) gets its default."""
        tmp = tempfile.mkdtemp()
        try:
            with open(os.path.join(tmp, "config.json"), "w") as f:
                json.dump({"settings": {"title": "Old", "subtitle": "",
                                        "sections": {"mine": {"name": "Mine", "hidden": True}}},
                           "sites": {}, "links": [], "order": {}}, f)
            from lan_overview.store import Store
            s = Store(tmp).read()["settings"]
            self.assertEqual((s["title"], s["theme"]), ("Old", "auto"))
            self.assertEqual(s["sections"]["mine"], {"name": "Mine", "hidden": True})
            self.assertEqual(s["sections"]["sites"]["name"], "Sites on this server")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestCommandLine(unittest.TestCase):
    def test_export_import(self):
        tmp = tempfile.mkdtemp()
        try:
            state = os.path.join(tmp, "state")
            conf = os.path.join(FIX, "config.json")
            out = os.path.join(tmp, "out.json")
            import contextlib
            import io
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(main(["--state", state, "--config", conf, "export"]), 0)
            exported = json.loads(buf.getvalue())
            self.assertEqual(exported["settings"]["title"], "Test overview")
            exported["settings"]["title"] = "Imported"
            json.dump(exported, open(out, "w"))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--state", state, "import", out]), 0)
                self.assertEqual(main(["check", out]), 0)
            self.assertEqual(json.load(open(os.path.join(state, "config.json")))["settings"]["title"], "Imported")
            with open(out, "w") as f:
                f.write('{"links": 1}')
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["check", out]), 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
