import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from http import HTTPStatus
from threading import BoundedSemaphore

from cryptography.fernet import Fernet


OWNER = "owner"
SESSION_SECONDS = 30 * 86400
COOKIE = "snowball_session"
LOGIN_NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{2,31}")
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
PASSWORD_WORKERS = BoundedSemaphore(2)


class ActionError(ValueError):
    def __init__(self, message, status=HTTPStatus.BAD_REQUEST):
        super().__init__(message)
        self.status = status


def password_hash(password, salt):
    with PASSWORD_WORKERS:
        return hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=5)


def cookie(token, age=SESSION_SECONDS):
    return f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={age}"


def session_digest(token):
    return hashlib.sha256(token.encode("ascii")).digest()


class Access:
    def __init__(self, db, encryption_key, setup_code, origin):
        self.db = db
        self.cipher = Fernet(encryption_key)
        self.setup_code = setup_code
        self.origin = origin
        self.origins = {item.strip() for item in origin.split(",") if item.strip()}
        self.dummy_salt = secrets.token_bytes(16)
        with self.connection() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    name TEXT UNIQUE NOT NULL,
                    salt BLOB NOT NULL,
                    password_hash BLOB NOT NULL,
                    broker_token BLOB
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    digest BLOB PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id),
                    expires INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS attempts (
                    scope TEXT NOT NULL,
                    source TEXT NOT NULL,
                    count INTEGER NOT NULL,
                    expires INTEGER NOT NULL,
                    PRIMARY KEY (scope, source)
                );
            """)

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.db, timeout=4)) as conn, conn:
            conn.execute("PRAGMA foreign_keys=ON")
            yield conn

    def setup_pending(self):
        with self.connection() as conn:
            return conn.execute("SELECT 1 FROM users WHERE id=?", (OWNER,)).fetchone() is None

    def throttle(self, scope, source, limit, seconds):
        now = int(time.time())
        with self.connection() as conn:
            conn.execute("DELETE FROM attempts WHERE expires<=?", (now,))
            count, = conn.execute("""
                INSERT INTO attempts VALUES (?, ?, 1, ?)
                ON CONFLICT(scope, source) DO UPDATE SET count=count+1
                RETURNING count
            """, (scope, source, now + seconds)).fetchone()
        if count > limit:
            raise ActionError("Слишком много попыток. Попробуй чуть позже.", HTTPStatus.TOO_MANY_REQUESTS)

    def register(self, name, password, setup_code=None):
        name = name.lower()
        if not LOGIN_NAME.fullmatch(name):
            raise ActionError("Логин: от 3 до 32 латинских букв, цифр, точек, дефисов или подчёркиваний.")
        if not 12 <= len(password) <= 128:
            raise ActionError("Пароль должен содержать от 12 до 128 символов.")
        if setup_code is not None and not (
            self.setup_code and hmac.compare_digest(setup_code.encode(), self.setup_code)
        ):
            raise ActionError("Неверный код настройки.", HTTPStatus.FORBIDDEN)
        if (setup_code is not None) != self.setup_pending():
            raise ActionError("Состояние настройки изменилось. Обнови страницу.", HTTPStatus.CONFLICT)
        salt = secrets.token_bytes(16)
        secret = password_hash(password, salt)
        user_id = OWNER if setup_code is not None else secrets.token_hex(16)
        with self.connection() as conn:
            try:
                conn.execute(
                    "INSERT INTO users (id, name, salt, password_hash) VALUES (?, ?, ?, ?)",
                    (user_id, name, salt, secret),
                )
            except sqlite3.IntegrityError as error:
                raise ActionError("Логин занят или владелец уже настроен.", HTTPStatus.CONFLICT) from error
        return user_id

    def authenticate(self, name, password):
        name = name.lower()
        if not LOGIN_NAME.fullmatch(name) or not 1 <= len(password) <= 128:
            raise ActionError("Неверный логин или пароль.", HTTPStatus.UNAUTHORIZED)
        with self.connection() as conn:
            row = conn.execute("SELECT id, salt, password_hash FROM users WHERE name=?", (name,)).fetchone()
        actual = password_hash(password, row[1] if row else self.dummy_salt)
        if not row or not hmac.compare_digest(actual, row[2]):
            raise ActionError("Неверный логин или пароль.", HTTPStatus.UNAUTHORIZED)
        return row[0]

    def create_session(self, user_id, previous_token):
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        with self.connection() as conn:
            conn.execute("DELETE FROM sessions WHERE expires<=?", (now,))
            if previous_token:
                conn.execute("DELETE FROM sessions WHERE digest=?", (session_digest(previous_token),))
            conn.execute("INSERT INTO sessions VALUES (?, ?, ?)", (session_digest(token), user_id, now + SESSION_SECONDS))
        return token

    def user(self, token):
        if not token:
            return None
        with self.connection() as conn:
            return conn.execute("""
                SELECT users.id, users.name, users.broker_token IS NOT NULL
                FROM sessions JOIN users ON users.id=sessions.user_id
                WHERE sessions.digest=? AND sessions.expires>?
            """, (session_digest(token), int(time.time()))).fetchone()

    def logout(self, token):
        if token:
            with self.connection() as conn:
                conn.execute("DELETE FROM sessions WHERE digest=?", (session_digest(token),))

    def set_broker_token(self, user_id, token):
        with self.connection() as conn:
            conn.execute("UPDATE users SET broker_token=? WHERE id=?", (self.cipher.encrypt(token.encode("ascii")), user_id))

    def broker_sources(self):
        with self.connection() as conn:
            return dict(conn.execute("SELECT id, broker_token FROM users WHERE broker_token IS NOT NULL"))
