"""Putting sites on the server: `lan-overview deploy` and `lan-overview remove`.

Run as root on the server itself, or through the overview page when uploads are on
(the service may then write the site folder). A new version is
unpacked next to the old one (.new-<name>, which nginx and the overview skip)
and swapped in with two renames, so visitors see the old or the new site,
never a half-copied one.
"""

import os
import shutil
import stat
import sys
import tarfile
import zipfile

from .pages import SITE_NAME


MAX_FILES = 50000
MAX_BYTES = 2 * 1024 ** 3  # unpacked; an archive that claims more is refused


class DeployError(Exception):
    pass


def _skip(name):
    return name.startswith(".") or name == "__MACOSX"  # .git, .DS_Store, editor files, macOS zip extras


def _member_parts(name):
    """The path parts of an archive member; refuses anything that would land outside the site."""
    if name.startswith(("/", "\\")) or (len(name) > 1 and name[1] == ":"):
        raise DeployError(f"unsafe path in the archive: {name}")
    parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
    if ".." in parts:
        raise DeployError(f"unsafe path in the archive: {name}")
    return parts


class _Budget:
    def __init__(self):
        self.files = self.bytes = 0

    def add(self, size):
        self.files += 1
        self.bytes += size
        if self.files > MAX_FILES or self.bytes > MAX_BYTES:
            raise DeployError(f"too big: more than {MAX_FILES} files or {MAX_BYTES // 1024 ** 3} GB unpacked")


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
    budget = _Budget()
    try:
        with tarfile.open(fileobj=stream, mode="r|*") as tar:
            for member in tar:
                parts = _member_parts(member.name)
                if not parts or any(_skip(p) for p in parts):
                    continue
                target = os.path.join(dst, *parts)
                if member.isdir():
                    os.makedirs(target, mode=0o755, exist_ok=True)
                elif member.isfile():
                    budget.add(member.size)
                    os.makedirs(os.path.dirname(target), mode=0o755, exist_ok=True)
                    with tar.extractfile(member) as f, open(target, "wb") as out:
                        shutil.copyfileobj(f, out)
                # links, devices and the like are left out
    except tarfile.TarError as e:
        raise DeployError(f"not a tar archive: {e}") from None
    return budget.files


def _unpack_zip(path, dst):
    """A zip archive; nothing may land outside dst, links are left out."""
    budget = _Budget()
    try:
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                parts = _member_parts(info.filename)
                if not parts or any(_skip(p) for p in parts):
                    continue
                target = os.path.join(dst, *parts)
                if info.is_dir():
                    os.makedirs(target, mode=0o755, exist_ok=True)
                    continue
                if stat.S_ISLNK(info.external_attr >> 16):
                    continue
                budget.add(info.file_size)
                os.makedirs(os.path.dirname(target), mode=0o755, exist_ok=True)
                with z.open(info) as f, open(target, "wb") as out:
                    copied = 0
                    while chunk := f.read(1024 * 1024):
                        copied += len(chunk)
                        if copied > info.file_size + 1024:  # the entry lies about its size
                            raise DeployError(f"broken archive entry: {info.filename}")
                        out.write(chunk)
    except (zipfile.BadZipFile, EOFError) as e:
        raise DeployError(f"not a zip archive: {e}") from None
    return budget.files


def _lift_single_folder(root):
    """An archive of the folder itself (dist/index.html, …): use what is inside that folder."""
    if os.path.isfile(os.path.join(root, "index.html")):
        return
    entries = os.listdir(root)
    if len(entries) == 1 and os.path.isfile(os.path.join(root, entries[0], "index.html")):
        inner = os.path.join(root, entries[0])
        lifted = root + ".lift"
        os.rename(inner, lifted)
        os.rmdir(root)
        os.rename(lifted, root)


def _tidy(root):
    """Readable for the web server: folders 755, files 644, whatever the source had."""
    for top, _dirs, names in os.walk(root):
        os.chmod(top, 0o755)  # noqa: S103 - nginx runs as another user and must read the site
        for n in names:
            os.chmod(os.path.join(top, n), stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)


def _give_to_owner_of(root, folder):
    """Run as root, make the new site belong to whoever owns the site folder, so that uploads from
    the page (the service's user) can replace it later."""
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return
    st = os.stat(folder)
    if st.st_uid == 0 and st.st_gid == 0:
        return
    for top, _dirs, names in os.walk(root):
        os.chown(top, st.st_uid, st.st_gid)
        for n in names:
            os.chown(os.path.join(top, n), st.st_uid, st.st_gid)


def _size(root):
    return sum(os.path.getsize(os.path.join(t, n)) for t, _d, names in os.walk(root) for n in names)


def deploy(sites_dir, name, source, stdin=None):
    """Put the folder `source`, a zip or tar archive, or a tar archive on stdin ("-") on the server
    as /<name>/.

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
        elif os.path.isfile(source) and zipfile.is_zipfile(source):
            files = _unpack_zip(source, new)
        elif os.path.isfile(source):
            with open(source, "rb") as f:
                files = _unpack_tar(f, new)
        else:
            raise DeployError(f"{source}: no such folder or archive")
        _lift_single_folder(new)
        if not os.path.isfile(os.path.join(new, "index.html")):
            raise DeployError("there is no index.html at the top: is it the built site's folder?")
        _tidy(new)
        _give_to_owner_of(new, sites_dir)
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
