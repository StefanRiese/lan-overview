"""Putting sites on the server: `lan-overview deploy` and `lan-overview remove`.

Run as root (or a user who may write the site folder) on the server itself; the
service does not do this, its sandbox cannot write there. A new version is
unpacked next to the old one (.new-<name>, which nginx and the overview skip)
and swapped in with two renames, so visitors see the old or the new site,
never a half-copied one.
"""

import os
import shutil
import stat
import sys
import tarfile

from .pages import SITE_NAME


class DeployError(Exception):
    pass


def _skip(name):
    return name.startswith(".")  # .git, .DS_Store, editor files


def _copy_dir(src, dst):
    files = 0
    for top, dirs, names in os.walk(src):
        dirs[:] = sorted(d for d in dirs if not _skip(d) and not os.path.islink(os.path.join(top, d)))
        rel = os.path.relpath(top, src)
        os.makedirs(os.path.join(dst, rel), mode=0o755, exist_ok=True)
        for n in names:
            path = os.path.join(top, n)
            if _skip(n) or not os.path.isfile(path):  # symlinks to files are copied, others skipped
                continue
            shutil.copyfile(path, os.path.join(dst, rel, n))
            files += 1
    return files


def _unpack_tar(stream, dst):
    """A tar archive (plain or compressed) from a stream; nothing may land outside dst."""
    files = 0
    try:
        with tarfile.open(fileobj=stream, mode="r|*") as tar:
            for member in tar:
                parts = [p for p in member.name.replace("\\", "/").split("/") if p not in ("", ".")]
                if not parts:
                    continue
                if ".." in parts or member.name.startswith("/"):
                    raise DeployError(f"unsafe path in the archive: {member.name}")
                if any(_skip(p) for p in parts):
                    continue
                target = os.path.join(dst, *parts)
                if member.isdir():
                    os.makedirs(target, mode=0o755, exist_ok=True)
                elif member.isfile():
                    os.makedirs(os.path.dirname(target), mode=0o755, exist_ok=True)
                    with tar.extractfile(member) as f, open(target, "wb") as out:
                        shutil.copyfileobj(f, out)
                    files += 1
                # links, devices and the like are left out
    except tarfile.TarError as e:
        raise DeployError(f"not a tar archive: {e}") from None
    return files


def _tidy(root):
    """Readable for the web server: folders 755, files 644, whatever the source had."""
    for top, _dirs, names in os.walk(root):
        os.chmod(top, 0o755)  # noqa: S103 - nginx runs as another user and must read the site
        for n in names:
            os.chmod(os.path.join(top, n), stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)


def _size(root):
    return sum(os.path.getsize(os.path.join(t, n)) for t, _d, names in os.walk(root) for n in names)


def deploy(sites_dir, name, source, stdin=None):
    """Put the folder `source` (or a tar archive on stdin with source "-") on the server as /<name>/.

    Returns (files, bytes, replaced)."""
    if not SITE_NAME.fullmatch(name):
        raise DeployError(f"not a site name: {name!r} (small letters, digits and -, not first)")
    if not os.path.isdir(sites_dir):
        raise DeployError(f"site folder {sites_dir} does not exist")
    new = os.path.join(sites_dir, f".new-{name}")
    old = os.path.join(sites_dir, f".old-{name}")
    live = os.path.join(sites_dir, name)
    for leftover in (new, old):
        shutil.rmtree(leftover, ignore_errors=True)
    os.makedirs(new, mode=0o755)
    try:
        if source == "-":
            files = _unpack_tar(stdin if stdin is not None else sys.stdin.buffer, new)
        elif os.path.isdir(source):
            files = _copy_dir(source, new)
        elif os.path.isfile(source):
            with open(source, "rb") as f:
                files = _unpack_tar(f, new)
        else:
            raise DeployError(f"{source}: no such folder or archive")
        if not os.path.isfile(os.path.join(new, "index.html")):
            raise DeployError("there is no index.html at the top: is it the built site's folder?")
        _tidy(new)
        size = _size(new)
        replaced = os.path.isdir(live)
        if replaced:
            os.rename(live, old)
        os.rename(new, live)
    except BaseException:
        shutil.rmtree(new, ignore_errors=True)
        raise
    shutil.rmtree(old, ignore_errors=True)
    return files, size, replaced


def remove(sites_dir, name):
    if not SITE_NAME.fullmatch(name):
        raise DeployError(f"not a site name: {name!r}")
    live = os.path.join(sites_dir, name)
    if not os.path.isdir(live):
        raise DeployError(f"there is no site {name}")
    gone = os.path.join(sites_dir, f".old-{name}")
    shutil.rmtree(gone, ignore_errors=True)
    os.rename(live, gone)  # off the web at once, then deleted
    shutil.rmtree(gone, ignore_errors=True)
