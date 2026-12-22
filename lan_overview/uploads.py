"""The password for putting sites on the server from the overview page.

Uploads are off until `lan-overview set-upload-password` stores one. The file
keeps only a salted PBKDF2 hash; it belongs to root and is readable by the
service's group.
"""

import hashlib
import hmac
import os
import secrets
import threading
import time

ITERATIONS = 300_000
DEFAULT_KEY = "/etc/lan-overview/upload-password"
PAUSE_PER_FAILURE = 0.5  # seconds before each check, per recent wrong guess (at most 10)
PAUSE_AFTER_FAILURE = 1.0


def make_hash(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def check_hash(stored, password):
    try:
        algo, rounds, salt, digest = stored.strip().split("$")
        if algo != "pbkdf2_sha256":
            return False
        mine = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(rounds))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(mine.hex(), digest)


class Gate:
    """Checks the password of an upload; slows down guessing."""

    def __init__(self, key_file):
        self.key_file = key_file
        self.lock = threading.Lock()
        self.failures = 0
        self.last_failure = 0.0

    def stored(self):
        try:
            with open(self.key_file, encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            return ""

    def enabled(self):
        return bool(self.stored())

    def check(self, password):
        stored = self.stored()
        if not stored or not password:
            return False
        with self.lock:  # one check at a time, and a pause that grows with wrong guesses
            if self.failures and time.monotonic() - self.last_failure > 600:
                self.failures = 0
            time.sleep(min(self.failures, 10) * PAUSE_PER_FAILURE)
            ok = check_hash(stored, password)
            if ok:
                self.failures = 0
            else:
                self.failures += 1
                self.last_failure = time.monotonic()
                time.sleep(PAUSE_AFTER_FAILURE)
            return ok


def write_key(key_file, password, group=None):
    """Store the hash; readable by root and the service's group only."""
    os.makedirs(os.path.dirname(key_file), exist_ok=True)
    tmp = key_file + ".new"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
    with os.fdopen(fd, "w") as f:
        f.write(make_hash(password) + "\n")
    if group is not None:
        os.chown(tmp, 0, group)
    os.chmod(tmp, 0o640)
    os.replace(tmp, key_file)
