import hashlib
import hmac
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

DB_PATH = Path(__file__).parent / "hackathon_planner.db"
_TABLES_WITH_ID = ("users", "hackathons", "schedules", "discovered_hackathons", "interests", "agent_logs", "sent_notifications")


def _get_database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


def is_postgres() -> bool:
    return bool(_get_database_url())


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
    return f"{salt.hex()}:{derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt_hex, key_hex = stored_hash.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(key_hex)
        derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
        return hmac.compare_digest(derived, expected)
    except Exception:
        return False


class _PgCursorWrapper:
    """Wraps a psycopg cursor so .lastrowid works like sqlite3 for tables with an id column."""

    def __init__(self, cur: Any, lastrowid: Optional[int] = None):
        self._cur = cur
        self.lastrowid = lastrowid
        self.rowcount = getattr(cur, "rowcount", -1)

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()


class _PgConnectionWrapper:
    """Translates sqlite3 '?' placeholders and INSERT lastrowid to PostgreSQL seamlessly."""

    def __init__(self, conn: Any):
        self._conn = conn

    def execute(self, sql: str, params: tuple | list = ()) -> _PgCursorWrapper:
        pg_sql = sql.replace("?", "%s")
        lastrowid = None
        m = re.match(r"^\s*INSERT\s+INTO\s+(\w+)", pg_sql, re.IGNORECASE)
        wants_id = bool(m and m.group(1).lower() in _TABLES_WITH_ID and "RETURNING" not in pg_sql.upper())
        if wants_id:
            pg_sql = pg_sql.rstrip().rstrip(";") + " RETURNING id"

        cur = self._conn.execute(pg_sql, params)
        if wants_id:
            row = cur.fetchone()
            if row is not None:
                lastrowid = row["id"]
        return _PgCursorWrapper(cur, lastrowid=lastrowid)

    def executescript(self, sql: str):
        self._conn.execute(sql)


@contextmanager
def get_db():
    db_url = _get_database_url()
    if db_url:
        import psycopg
        from psycopg.rows import dict_row

        conn = psycopg.connect(db_url, row_factory=dict_row)
        try:
            yield _PgConnectionWrapper(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str):
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db():
    if is_postgres():
        with get_db() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id SERIAL PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    name TEXT DEFAULT '',
                    password_hash TEXT DEFAULT '',
                    google_sub TEXT DEFAULT '',
                    avatar_url TEXT DEFAULT '',
                    auth_provider TEXT DEFAULT 'local',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS hackathons (
                    id SERIAL PRIMARY KEY,
                    user_id INTEGER DEFAULT 1,
                    title TEXT NOT NULL,
                    organizer TEXT DEFAULT '',
                    description TEXT DEFAULT '',
                    url TEXT DEFAULT '',
                    location TEXT DEFAULT 'Online',
                    tags TEXT DEFAULT '[]',
                    start_date TEXT NOT NULL,
                    end_date TEXT NOT NULL,
                    registration_deadline TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    status TEXT DEFAULT 'registered',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS schedules (
                    id SERIAL PRIMARY KEY,
                    hackathon_id INTEGER NOT NULL REFERENCES hackathons(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    completed INTEGER DEFAULT 0,
                    ai_generated INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS discovered_hackathons (
                    id SERIAL PRIMARY KEY,
                    user_id INTEGER DEFAULT 1,
                    external_id TEXT,
                    title TEXT NOT NULL,
                    organizer TEXT DEFAULT '',
                    description TEXT DEFAULT '',
                    url TEXT DEFAULT '',
                    location TEXT DEFAULT 'Online',
                    tags TEXT DEFAULT '[]',
                    start_date TEXT NOT NULL,
                    end_date TEXT NOT NULL,
                    source TEXT DEFAULT '',
                    matched_interests TEXT DEFAULT '[]',
                    is_dismissed INTEGER DEFAULT 0,
                    is_registered INTEGER DEFAULT 0,
                    discovered_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS interests (
                    id SERIAL PRIMARY KEY,
                    user_id INTEGER DEFAULT 1,
                    keyword TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_logs (
                    id SERIAL PRIMARY KEY,
                    user_id INTEGER DEFAULT 1,
                    level TEXT DEFAULT 'info',
                    category TEXT DEFAULT 'monitor',
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sent_notifications (
                    id SERIAL PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    hackathon_id INTEGER NOT NULL REFERENCES hackathons(id) ON DELETE CASCADE,
                    alert_type TEXT NOT NULL,
                    sent_at TEXT NOT NULL
                );
                """
            )
        return

    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                name TEXT DEFAULT '',
                password_hash TEXT DEFAULT '',
                google_sub TEXT DEFAULT '',
                avatar_url TEXT DEFAULT '',
                auth_provider TEXT DEFAULT 'local',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS hackathons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER DEFAULT 1,
                title TEXT NOT NULL,
                organizer TEXT DEFAULT '',
                description TEXT DEFAULT '',
                url TEXT DEFAULT '',
                location TEXT DEFAULT 'Online',
                tags TEXT DEFAULT '[]',
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                registration_deadline TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                status TEXT DEFAULT 'registered',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS schedules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                hackathon_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                description TEXT DEFAULT '',
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                completed INTEGER DEFAULT 0,
                ai_generated INTEGER DEFAULT 0,
                FOREIGN KEY (hackathon_id) REFERENCES hackathons(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS discovered_hackathons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER DEFAULT 1,
                external_id TEXT,
                title TEXT NOT NULL,
                organizer TEXT DEFAULT '',
                description TEXT DEFAULT '',
                url TEXT DEFAULT '',
                location TEXT DEFAULT 'Online',
                tags TEXT DEFAULT '[]',
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                source TEXT DEFAULT '',
                matched_interests TEXT DEFAULT '[]',
                is_dismissed INTEGER DEFAULT 0,
                is_registered INTEGER DEFAULT 0,
                discovered_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS interests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER DEFAULT 1,
                keyword TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS agent_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER DEFAULT 1,
                level TEXT DEFAULT 'info',
                category TEXT DEFAULT 'monitor',
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sent_notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                hackathon_id INTEGER NOT NULL,
                alert_type TEXT NOT NULL,
                sent_at TEXT NOT NULL,
                FOREIGN KEY (hackathon_id) REFERENCES hackathons(id) ON DELETE CASCADE
            );
            """
        )

        for tbl in ("hackathons", "discovered_hackathons", "interests", "agent_logs"):
            _ensure_column(conn, tbl, "user_id", "INTEGER DEFAULT 1")


def seed_user_defaults(user_id: int):
    """Ensure a newly registered user starts with default interests and welcome log."""
    with get_db() as conn:
        existing_interests = conn.execute(
            "SELECT COUNT(*) AS cnt FROM interests WHERE user_id = ?", (user_id,)
        ).fetchone()["cnt"]
        if existing_interests == 0:
            for kw in ["AI", "Web", "Python", "Cloud", "Open Source"]:
                conn.execute(
                    "INSERT INTO interests (user_id, keyword) VALUES (?, ?)", (user_id, kw)
                )

        existing_hacks = conn.execute(
            "SELECT COUNT(*) AS cnt FROM hackathons WHERE user_id = ?", (user_id,)
        ).fetchone()["cnt"]
        if existing_hacks == 0:
            now = datetime.now()
            s1_start = (now + timedelta(days=4, hours=10)).replace(minute=0, second=0, microsecond=0)
            s1_end = s1_start + timedelta(hours=48)
            conn.execute(
                """
                INSERT INTO hackathons
                (user_id, title, organizer, description, url, location, tags, start_date, end_date, registration_deadline, notes, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'registered', ?)
                """,
                (
                    user_id,
                    "Global AI Agents Hack",
                    "Devpost / Cloud Community",
                    "Build autonomous multi-agent systems that solve real-world productivity and developer workflow challenges.",
                    "https://devpost.com/hackathons",
                    "Online",
                    json.dumps(["AI", "Python", "Agents"]),
                    s1_start.isoformat(),
                    s1_end.isoformat(),
                    (s1_start - timedelta(hours=12)).isoformat(),
                    "Sample hackathon to get your live timer started.",
                    utc_now_iso(),
                ),
            )
        conn.execute(
            "INSERT INTO agent_logs (user_id, level, category, message, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, "info", "monitor", "Welcome to HackPulse! AI Monitor is active for your account.", utc_now_iso()),
        )


def create_session(user_id: int, days: int = 14) -> str:
    token = os.urandom(24).hex()
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=days)
    with get_db() as conn:
        conn.execute(
            "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token, user_id, now.isoformat(), expires.isoformat()),
        )
    return token


def get_user_by_session(token: Optional[str]) -> Optional[dict]:
    if not token:
        return None
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.email, u.name, u.avatar_url, u.auth_provider, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
        if not row:
            return None
        try:
            exp = datetime.fromisoformat(row["expires_at"])
            if exp < datetime.now(timezone.utc):
                conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
                return None
        except Exception:
            return None
        return {
            "id": row["id"],
            "email": row["email"],
            "name": row["name"] or row["email"].split("@")[0],
            "avatar_url": row["avatar_url"],
            "auth_provider": row["auth_provider"],
        }


def add_agent_log(message: str, level: str = "info", category: str = "monitor", user_id: int = 1):
    with get_db() as conn:
        conn.execute(
            "INSERT INTO agent_logs (user_id, level, category, message, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, level, category, message, utc_now_iso()),
        )
