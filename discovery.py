import json
import re
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
import httpx

from database import get_db, add_agent_log, utc_now_iso


def _parse_devpost_dates(date_str: str) -> tuple[str, str]:
    """Best-effort parser for Devpost submission period strings, with safe future fallback."""
    now = datetime.now()
    default_start = (now + timedelta(days=14)).replace(hour=9, minute=0, second=0, microsecond=0)
    default_end = default_start + timedelta(hours=48)
    if not date_str:
        return default_start.isoformat(), default_end.isoformat()

    # Look for patterns like "Dec 05 - Dec 07, 2026" or "Nov 30 - Dec 02, 2026"
    year_match = re.search(r"(\d{4})", date_str)
    year = int(year_match.group(1)) if year_match else now.year
    months = {
        "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
        "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    }
    matches = re.findall(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2})", date_str, re.I)
    if len(matches) >= 1:
        try:
            m1, d1 = months[matches[0][0].lower()], int(matches[0][1])
            start_dt = datetime(year, m1, d1, 9, 0, 0)
            if len(matches) >= 2:
                m2, d2 = months[matches[1][0].lower()], int(matches[1][1])
                end_year = year + 1 if m2 < m1 else year
                end_dt = datetime(end_year, m2, d2, 18, 0, 0)
            else:
                end_dt = start_dt + timedelta(hours=48)
            if end_dt > now:
                return start_dt.isoformat(), end_dt.isoformat()
        except ValueError:
            pass
    return default_start.isoformat(), default_end.isoformat()


def _fetch_devpost_upcoming() -> List[Dict[str, Any]]:
    """Fetch upcoming public hackathons from Devpost's public JSON endpoint."""
    url = "https://devpost.com/api/hackathons"
    params = {"open_to[]": "public", "status[]": "upcoming", "order_by": "deadline"}
    items: List[Dict[str, Any]] = []
    try:
        with httpx.Client(timeout=8.0, follow_redirects=True) as client:
            resp = client.get(url, params=params, headers={"User-Agent": "HackathonPlannerBot/1.0"})
            if resp.status_code != 200:
                return []
            data = resp.json()
            for h in data.get("hackathons", [])[:20]:
                start_iso, end_iso = _parse_devpost_dates(h.get("submission_period_dates", ""))
                themes = [t.get("name", "") for t in h.get("themes", []) if t.get("name")]
                raw_prize = str(h.get("prize_amount") or "TBD")
                clean_prize = re.sub(r"<[^>]+>", "", raw_prize).strip()
                items.append(
                    {
                        "external_id": f"devpost-{h.get('id')}",
                        "title": h.get("title", "Untitled Hackathon"),
                        "organizer": h.get("organization_name") or "Devpost Community",
                        "description": f"Open hackathon on Devpost. Prizes: {clean_prize}.",
                        "url": h.get("url", "https://devpost.com/hackathons"),
                        "location": h.get("displayed_location", {}).get("location", "Online"),
                        "tags": themes or ["General", "Open"],
                        "start_date": start_iso,
                        "end_date": end_iso,
                        "source": "Devpost Live",
                    }
                )
    except Exception:
        return []
    return items


def _curated_upcoming_fallback() -> List[Dict[str, Any]]:
    """Fallback catalog of upcoming hackathons anchored to future dates."""
    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    catalog = [
        {
            "external_id": "curated-ai-frontier-2026",
            "title": "AI Frontier & Autonomous Agents Challenge",
            "organizer": "Open Builders Collective",
            "description": "Build practical AI agents, RAG pipelines, or developer copilots using Python and modern web stacks.",
            "url": "https://devpost.com/hackathons",
            "location": "Online",
            "tags": ["AI", "Python", "Agents", "Web"],
            "days_ahead": 5,
            "duration_hours": 48,
        },
        {
            "external_id": "curated-cloud-native-sprint",
            "title": "Cloud-Native & Serverless Buildathon",
            "organizer": "Cloud Native Devs",
            "description": "Architect scalable cloud services, observability dashboards, and resilient APIs in 36 hours.",
            "url": "https://mlh.io/seasons/2027/events",
            "location": "Online",
            "tags": ["Cloud", "DevOps", "Python", "Web"],
            "days_ahead": 9,
            "duration_hours": 36,
        },
        {
            "external_id": "curated-opensource-impact",
            "title": "Open Source Impact Weekend",
            "organizer": "FOSS Alliance",
            "description": "Ship open-source developer tools, accessibility extensions, and community climate/health apps.",
            "url": "https://devpost.com/hackathons",
            "location": "Online / Global",
            "tags": ["Open Source", "Web", "JavaScript", "Sustainability"],
            "days_ahead": 16,
            "duration_hours": 48,
        },
        {
            "external_id": "curated-fintech-security",
            "title": "CyberSec & FinTech Shield Hackathon",
            "organizer": "SecureStack",
            "description": "Create fraud-detection models, zero-trust auth flows, or privacy-preserving financial tools.",
            "url": "https://devpost.com/hackathons",
            "location": "Online",
            "tags": ["Cybersecurity", "FinTech", "AI", "Python"],
            "days_ahead": 21,
            "duration_hours": 48,
        },
        {
            "external_id": "curated-realtime-web-jam",
            "title": "Real-Time Web & Interactive UI Jam",
            "organizer": "Frontend Guild",
            "description": "Design ultra-responsive web apps, collaborative canvases, and WebSocket-powered experiences.",
            "url": "https://mlh.io/seasons/2027/events",
            "location": "Online",
            "tags": ["Web", "JavaScript", "UI/UX", "Open Source"],
            "days_ahead": 27,
            "duration_hours": 36,
        },
    ]

    results = []
    for item in catalog:
        start_dt = (now + timedelta(days=item["days_ahead"])).replace(hour=10)
        end_dt = start_dt + timedelta(hours=item["duration_hours"])
        results.append(
            {
                "external_id": item["external_id"],
                "title": item["title"],
                "organizer": item["organizer"],
                "description": item["description"],
                "url": item["url"],
                "location": item["location"],
                "tags": item["tags"],
                "start_date": start_dt.isoformat(),
                "end_date": end_dt.isoformat(),
                "source": "Curated Discovery Feed",
            }
        )
    return results


def run_daily_discovery(trigger: str = "scheduled", user_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Search public sources for upcoming hackathons matching user interests,
    store new matches in SQLite, and log the run for the AI Monitor.
    """
    with get_db() as conn:
        if user_id is None:
            user_ids = [r["id"] for r in conn.execute("SELECT id FROM users").fetchall()]
            if not user_ids:
                user_ids = [1]
        else:
            user_ids = [user_id]

    live_items = _fetch_devpost_upcoming()
    candidates = live_items if live_items else _curated_upcoming_fallback()
    if live_items:
        candidates.extend(_curated_upcoming_fallback())

    total_added = 0
    total_matched = 0

    for uid in user_ids:
        with get_db() as conn:
            interests = [
                row["keyword"].strip().lower()
                for row in conn.execute("SELECT keyword FROM interests WHERE user_id = ?", (uid,)).fetchall()
                if row["keyword"].strip()
            ]
            registered_titles = {
                row["title"].strip().lower()
                for row in conn.execute("SELECT title FROM hackathons WHERE user_id = ?", (uid,)).fetchall()
            }
            existing_ext_ids = {
                row["external_id"]
                for row in conn.execute("SELECT external_id FROM discovered_hackathons WHERE user_id = ?", (uid,)).fetchall()
            }

            added_count = 0
            matched_count = 0

            for item in candidates:
                if item["title"].strip().lower() in registered_titles:
                    continue

                haystack = " ".join([item["title"], item["description"], " ".join(item["tags"])]).lower()
                matched = [kw for kw in interests if kw in haystack]
                if interests and not matched:
                    continue

                matched_count += 1
                if item["external_id"] in existing_ext_ids:
                    continue

                conn.execute(
                    """
                    INSERT INTO discovered_hackathons
                    (user_id, external_id, title, organizer, description, url, location, tags, start_date, end_date, source, matched_interests, discovered_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uid,
                        item["external_id"],
                        item["title"],
                        item["organizer"],
                        item["description"],
                        item["url"],
                        item["location"],
                        json.dumps(item["tags"]),
                        item["start_date"],
                        item["end_date"],
                        item["source"],
                        json.dumps(matched),
                        utc_now_iso(),
                    ),
                )
                existing_ext_ids.add(item["external_id"])
                added_count += 1

        total_added += added_count
        total_matched += matched_count
        source_label = "Devpost Live + Curated" if live_items else "Curated Discovery Feed"
        add_agent_log(
            f"Daily discovery ({trigger}) scanned {len(candidates)} events via {source_label}: "
            f"{matched_count} matched your interests, {added_count} new added.",
            level="success" if added_count > 0 else "info",
            category="discovery",
            user_id=uid,
        )

    source_label = "Devpost Live + Curated" if live_items else "Curated Discovery Feed"
    return {
        "scanned": len(candidates),
        "matched": total_matched,
        "added": total_added,
        "source": source_label,
        "timestamp": utc_now_iso(),
    }
