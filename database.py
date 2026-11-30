import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB_PATH = Path(__file__).parent / "hackathon_planner.db"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS hackathons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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
                external_id TEXT UNIQUE,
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
                keyword TEXT UNIQUE NOT NULL
            );

            CREATE TABLE IF NOT EXISTS agent_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level TEXT DEFAULT 'info',
                category TEXT DEFAULT 'monitor',
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )

        # Seed default interests if empty
        existing_interests = conn.execute("SELECT COUNT(*) FROM interests").fetchone()[0]
        if existing_interests == 0:
            for kw in ["AI", "Web", "Python", "Cloud", "Open Source"]:
                conn.execute("INSERT OR IGNORE INTO interests (keyword) VALUES (?)", (kw,))

        # Seed sample registered hackathons if empty so live timers work immediately
        existing_hackathons = conn.execute("SELECT COUNT(*) FROM hackathons").fetchone()[0]
        if existing_hackathons == 0:
            now = datetime.now()
            sample_1_start = (now + timedelta(days=3, hours=14)).replace(minute=0, second=0, microsecond=0)
            sample_1_end = sample_1_start + timedelta(hours=48)
            sample_2_start = (now + timedelta(days=12, hours=9)).replace(minute=0, second=0, microsecond=0)
            sample_2_end = sample_2_start + timedelta(hours=36)

            conn.execute(
                """
                INSERT INTO hackathons (title, organizer, description, url, location, tags, start_date, end_date, registration_deadline, notes, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "Global AI Agents Hack",
                    "Devpost / Cloud Community",
                    "Build autonomous multi-agent systems that solve real-world productivity and developer workflow challenges.",
                    "https://devpost.com/hackathons",
                    "Online",
                    json.dumps(["AI", "Python", "Agents"]),
                    sample_1_start.isoformat(),
                    sample_1_end.isoformat(),
                    (sample_1_start - timedelta(hours=12)).isoformat(),
                    "Focus on a clean demo + live agent monitoring.",
                    "registered",
                    utc_now_iso(),
                ),
            )
            conn.execute(
                """
                INSERT INTO hackathons (title, organizer, description, url, location, tags, start_date, end_date, registration_deadline, notes, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "Full-Stack Web & Cloud Sprint",
                    "MLH Partner Event",
                    "A 36-hour sprint building resilient web applications with modern APIs, real-time dashboards, and cloud automation.",
                    "https://mlh.io/seasons/2027/events",
                    "Online / Hybrid",
                    json.dumps(["Web", "Cloud", "JavaScript"]),
                    sample_2_start.isoformat(),
                    sample_2_end.isoformat(),
                    (sample_2_start - timedelta(days=2)).isoformat(),
                    "Prepare starter repo & deployment scripts beforehand.",
                    "registered",
                    utc_now_iso(),
                ),
            )
            conn.execute(
                """
                INSERT INTO agent_logs (level, category, message, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    "info",
                    "monitor",
                    "Hackathon Planner AI Agent initialized and monitoring 2 registered hackathons.",
                    utc_now_iso(),
                ),
            )


def add_agent_log(message: str, level: str = "info", category: str = "monitor"):
    with get_db() as conn:
        conn.execute(
            "INSERT INTO agent_logs (level, category, message, created_at) VALUES (?, ?, ?, ?)",
            (level, category, message, utc_now_iso()),
        )
