"""The status page: what this server runs.

Everything is read from /proc, the cgroup tree and the unit files, so it works
inside the service's sandbox: no D-Bus, no privileges, no other programs. On a
system without them (development on another OS) the parts are simply empty.
"""

import os
import socket
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import __version__
from .pages import SITE_NAME, scan_sites

CGROUP = "/sys/fs/cgroup/system.slice"
UNIT_DIRS = ("/etc/systemd/system", "/run/systemd/system", "/usr/lib/systemd/system", "/lib/systemd/system")
MAX_FILES = 20000  # per site; bigger folders are counted up to here
PORT_NAMES = {21: "FTP", 22: "SSH", 25: "mail (SMTP)", 53: "DNS", 80: "web (HTTP)", 443: "web (HTTPS)",
              587: "mail (submission)", 631: "printing (CUPS)",
              3306: "MySQL", 5432: "PostgreSQL", 6379: "Redis", 8080: "web (HTTP)"}


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


# ---------------------------------------------------------------- server
def os_name(root="/"):
    for line in read(os.path.join(root, "etc/os-release")).splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip().strip('"')
    return ""


def meminfo():
    vals = {}
    for line in read("/proc/meminfo").splitlines():
        k, _, v = line.partition(":")
        if v.strip().endswith("kB"):
            vals[k] = int(v.split()[0]) * 1024
    if "MemTotal" not in vals:
        return None
    return {"total": vals["MemTotal"], "available": vals.get("MemAvailable", vals.get("MemFree", 0))}


def disks(paths):
    out, seen = [], set()
    for path in paths:
        try:
            st, vfs = os.stat(path), os.statvfs(path)
        except OSError:
            continue
        if st.st_dev in seen:
            continue
        seen.add(st.st_dev)
        total = vfs.f_blocks * vfs.f_frsize
        out.append({"path": path, "total": total, "used": total - vfs.f_bfree * vfs.f_frsize})
    return out


def server(sites_dir):
    up = read("/proc/uptime").split()
    load = read("/proc/loadavg").split()
    return {
        "host": socket.gethostname(),
        "version": __version__,
        "os": os_name(),
        "uptime": float(up[0]) if up else None,
        "load": [float(x) for x in load[:3]] if len(load) >= 3 else None,
        "cpus": os.cpu_count(),
        "memory": meminfo(),
        "disks": disks(["/", sites_dir]),
    }


# ---------------------------------------------------------------- pages
def folder_stats(path):
    """Size, number of files and the newest change of a folder (hidden files left out)."""
    size = files = 0
    newest = 0.0
    for top, dirs, names in os.walk(path):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for n in names:
            if n.startswith("."):
                continue
            try:
                st = os.stat(os.path.join(top, n))
            except OSError:
                continue
            size += st.st_size
            files += 1
            newest = max(newest, st.st_mtime)
            if files >= MAX_FILES:
                return {"size": size, "files": files, "changed": newest, "more": True}
    return {"size": size, "files": files, "changed": newest or None, "more": False}


def sites(sites_dir, overrides):
    """Every site folder: the ones the overview shows, and folders it skips (no index.html)."""
    found = {s["name"]: s for s in scan_sites(sites_dir)}
    try:
        names = sorted(n for n in os.listdir(sites_dir)
                       if SITE_NAME.fullmatch(n) and os.path.isdir(os.path.join(sites_dir, n)))
    except OSError:
        names = []
    out = []
    for name in names:
        site = found.get(name)
        o = overrides.get(name, {})
        out.append({"name": name,
                    "title": o.get("title") or (site["title"] if site else name),
                    "index": site is not None,
                    "hidden": bool(o.get("hidden")),
                    **folder_stats(os.path.join(sites_dir, name))})
    return out


# ---------------------------------------------------------------- services
def unit_description(unit):
    names = [unit]
    if "@" in unit:  # an instance: the template has the description
        names.append(unit.split("@", 1)[0] + "@.service")
    for d in UNIT_DIRS:
        for n in names:
            for line in read(os.path.join(d, n)).splitlines():
                if line.startswith("Description="):
                    return line.split("=", 1)[1].strip()
    return ""


def boot_time():
    for line in read("/proc/stat").splitlines():
        if line.startswith("btime "):
            return int(line.split()[1])
    return None


def process_start(pid, btime, hz):
    """When a process started (seconds since 1970), from /proc/<pid>/stat."""
    stat = read(f"/proc/{pid}/stat")
    if not stat or btime is None:
        return None
    fields = stat.rsplit(")", 1)[-1].split()
    try:
        return btime + int(fields[19]) / hz  # field 22 of the line: start time in clock ticks after boot
    except (IndexError, ValueError):
        return None


def services(root=CGROUP):
    """The running systemd services: each has a cgroup with at least one process in it."""
    try:
        units = sorted(n for n in os.listdir(root) if n.endswith(".service"))
    except OSError:
        return []
    btime, hz = boot_time(), os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
    out = []
    for unit in units:
        pids = []
        for top, _dirs, _names in os.walk(os.path.join(root, unit)):
            pids += [int(p) for p in read(os.path.join(top, "cgroup.procs")).split() if p.isdigit()]
        if not pids:
            continue
        mem = read(os.path.join(root, unit, "memory.current")).strip()
        starts = [s for s in (process_start(p, btime, hz) for p in pids) if s]
        out.append({"name": unit.removesuffix(".service"),
                    "desc": unit_description(unit),
                    "processes": len(pids),
                    "memory": int(mem) if mem.isdigit() else None,
                    "since": min(starts) if starts else None})
    return out


# ---------------------------------------------------------------- ports
def hex_address(text):
    raw = bytes.fromhex(text)
    if len(raw) == 4:
        return socket.inet_ntop(socket.AF_INET, raw[::-1])
    # IPv6: four 32-bit words, each in the machine's byte order (little endian)
    return socket.inet_ntop(socket.AF_INET6, b"".join(raw[i:i + 4][::-1] for i in range(0, 16, 4)))


def scope(addr):
    if addr in ("0.0.0.0", "::"):
        return "all"
    if addr.startswith("127.") or addr in ("::1", "::ffff:127.0.0.1"):
        return "local"
    return addr


def ports(own_port=None):
    """TCP ports that accept connections, and on which addresses."""
    found = {}
    for name in ("tcp", "tcp6"):
        for line in read(f"/proc/net/{name}").splitlines()[1:]:
            f = line.split()
            if len(f) < 4 or f[3] != "0A":  # 0A: LISTEN
                continue
            addr, port = f[1].split(":")
            port = int(port, 16)
            try:
                where = scope(hex_address(addr))
            except ValueError:
                continue
            found.setdefault(port, set()).add(where)
    out = []
    for port in sorted(found):
        where = found[port]
        out.append({"port": port,
                    "open": "all" if "all" in where else "local" if where == {"local"} else "some",
                    "addresses": sorted(where),
                    "name": "lan-overview" if port == own_port else PORT_NAMES.get(port, "")})
    return out


def collect(sites_dir, overrides, own_port=None):
    return {"time": time.time(), "server": server(sites_dir), "sites": sites(sites_dir, overrides),
            "services": services(), "ports": ports(own_port)}


# ---------------------------------------------------------------- health (for Home Assistant and the like)
NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # the web server is local


def check_page(url, timeout=5):
    """Ask the web server for a page: (HTTP status or None, milliseconds)."""
    t0 = time.monotonic()
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": f"lan-overview/{__version__} health"})
    try:
        with NO_PROXY.open(req, timeout=timeout) as r:
            status = r.status
    except urllib.error.HTTPError as e:
        status = e.code
    except (OSError, ValueError):
        status = None
    return status, round((time.monotonic() - t0) * 1000)


def iso(t):
    return datetime.fromtimestamp(t).astimezone().isoformat(timespec="seconds") if t else None


def health(sites_dir, overrides, web_url, watch, own_port=None):
    """A flat summary that a home automation polls: one request, simple values, one overall state."""
    now = time.time()
    srv = server(sites_dir)
    folders = [s for s in sites(sites_dir, overrides) if s["index"]]  # a folder without index.html is no site
    running = {s["name"]: s for s in services()}
    base = web_url.rstrip("/")
    paths = ["/"] + [f"/{s['name']}/" for s in folders]
    with ThreadPoolExecutor(max_workers=8) as pool:
        checks = dict(zip(paths, pool.map(lambda p: check_page(base + p), paths), strict=True))

    problems = []
    web_ok = checks["/"][0] is not None and checks["/"][0] < 400
    if not web_ok:
        problems.append(f"overview: {checks['/'][0] or 'no answer'} from {base}/")
    out_sites = {}
    for s in folders:
        status, ms = checks[f"/{s['name']}/"]
        ok = status is not None and status < 400
        if not ok:
            problems.append(f"site {s['name']}: {status or 'no answer'}")
        out_sites[s["name"]] = {"ok": ok, "status": status, "ms": ms, "path": f"/{s['name']}/",
                                "title": s["title"], "size": s["size"],
                                "files": s["files"], "changed": iso(s["changed"]), "hidden": s["hidden"]}
    out_services = {}
    for name in watch:
        if running:  # empty: the services cannot be read here, so do not report them as stopped
            out_services[name] = name in running
            if name not in running:
                problems.append(f"service {name}: not running")
    disk = next((d for d in srv["disks"] if d["path"] == "/"), srv["disks"][0] if srv["disks"] else None)
    mem = srv["memory"]
    pct = lambda used, total: round(used * 100 / total, 1) if total else None  # noqa: E731
    return {
        "ok": not problems,
        "problems": problems,
        "host": srv["host"],
        "version": srv["version"],
        "time": iso(now),
        "booted": iso(now - srv["uptime"]) if srv["uptime"] is not None else None,
        "uptime": round(srv["uptime"]) if srv["uptime"] is not None else None,
        "load_1m": srv["load"][0] if srv["load"] else None,
        "load_5m": srv["load"][1] if srv["load"] else None,
        "load_15m": srv["load"][2] if srv["load"] else None,
        "memory_used_percent": pct(mem["total"] - mem["available"], mem["total"]) if mem else None,
        "disk_used_percent": pct(disk["used"], disk["total"]) if disk else None,
        "disk_free": disk["total"] - disk["used"] if disk else None,
        "web_server_ok": web_ok,
        "overview_ms": checks["/"][1],
        "overview": {"ok": web_ok, "status": checks["/"][0], "ms": checks["/"][1], "path": "/"},
        "sites_total": len(folders),
        "sites_ok": sum(1 for s in out_sites.values() if s["ok"]),
        "sites": out_sites,
        "services_running": len(running),
        "services": out_services,
        "ports": [p["port"] for p in ports(own_port) if p["open"] != "local"],
    }
