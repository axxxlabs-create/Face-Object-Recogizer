"""Local single-administrator authentication; no network dependencies."""
import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
import fcntl

ITERATIONS = 600_000
SESSION_SECONDS = 12 * 60 * 60
FAIL_LIMIT = 5
LOCKOUT_SECONDS = 60

@contextmanager
def database_lock(db):
    """Keep the advisory lock for the life of the process; never unlink it."""
    path = Path(str(Path(db).expanduser().resolve()) + '.instance.lock')
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('People Organizer is already running for this database. Stop the existing process first.') from None
        yield
    finally:
        os.close(fd)

class AdminAuth:
    def __init__(self, db):
        self.db = Path(db)
        self.lock = threading.RLock()
        self.sessions = {}
        self.failures = []
        with self.connect() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS po_admin_credentials (
                id INTEGER PRIMARY KEY CHECK(id=1), salt BLOB NOT NULL,
                digest BLOB NOT NULL, iterations INTEGER NOT NULL)''')
        os.chmod(self.db, 0o600)

    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.db, timeout=30)
        try:
            with c:
                yield c
        finally:
            c.close()

    def configured(self):
        with self.connect() as c:
            return c.execute('SELECT 1 FROM po_admin_credentials WHERE id=1').fetchone() is not None

    @staticmethod
    def derive(password, salt, iterations):
        return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, iterations)

    def set_password(self, password):
        if not isinstance(password, str) or not 12 <= len(password) <= 256:
            raise ValueError('Password must contain 12–256 characters.')
        salt = secrets.token_bytes(32)
        digest = self.derive(password, salt, ITERATIONS)
        with self.lock, self.connect() as c:
            c.execute('INSERT OR REPLACE INTO po_admin_credentials VALUES (1,?,?,?)', (salt, digest, ITERATIONS))
            self.sessions.clear()
            self.failures.clear()

    def login(self, username, password):
        """Returns (session token or None, retry-after seconds)."""
        with self.lock:
            now = time.monotonic()
            self.failures = [t for t in self.failures if now - t < LOCKOUT_SECONDS]
            if len(self.failures) >= FAIL_LIMIT:
                return None, max(1, int(LOCKOUT_SECONDS - (now - self.failures[0])) + 1)
            with self.connect() as c:
                row = c.execute('SELECT salt,digest,iterations FROM po_admin_credentials WHERE id=1').fetchone()
            if row and isinstance(password,str) and len(password)<=256:
                valid = hmac.compare_digest(self.derive(password,row[0],row[2]),row[1])
            else:
                valid = False
            if username != 'admin' or not valid:
                self.failures.append(time.monotonic())
                return None, 0
            self.failures.clear()
            self.sessions = {k:v for k,v in self.sessions.items() if v > now}
            # Limit active sessions; all tokens are random and memory-only.
            while len(self.sessions) >= 32:
                del self.sessions[next(iter(self.sessions))]
            token = secrets.token_urlsafe(32)
            self.sessions[self.token_key(token)] = now + SESSION_SECONDS
            return token, 0

    @staticmethod
    def token_key(token):
        return hashlib.sha256(token.encode('utf-8')).digest()

    def authorized(self, token):
        if not isinstance(token,str) or not 1<=len(token)<=128:
            return False
        with self.lock:
            key = self.token_key(token)
            expiry = self.sessions.get(key,0)
            if expiry <= time.monotonic():
                self.sessions.pop(key,None)
                return False
            return True

    def logout(self, token):
        if isinstance(token,str) and 1<=len(token)<=128:
            with self.lock:
                self.sessions.pop(self.token_key(token),None)

    def revoke_all(self):
        """Invalidate all sessions without changing the administrator credential."""
        with self.lock:
            self.sessions.clear()
