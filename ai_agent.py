import json
import os
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
import httpx

from database import get_db, add_agent_log, utc_now_iso


def _parse_iso(dt_str: str) -> Optional[datetime]:
    if not dt_str:
        return None
    try:
        dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
        return dt.replace(tzinfo=None)
    except ValueError:
        return None


def run_site_health_check(log_findings: bool = False, user_id: int = 1) -> Dict[str, Any]:
    """
    AI Monitor: inspects registered hackathons, schedule coverage,
    date conflicts, and upcoming urgent deadlines.
    """
    now = datetime.now()
    with get_db() as conn:
        hackathons = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM hackathons WHERE user_id = ? ORDER BY start_date ASC", (user_id,)
            ).fetchall()
        ]
        hack_ids = {h["id"] for h in hackathons}
        all_schedules = [dict(r) for r in conn.execute("SELECT * FROM schedules").fetchall()]
        schedules = [s for s in all_schedules if s["hackathon_id"] in hack_ids]
        discovered_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM discovered_hackathons WHERE user_id = ? AND is_dismissed = 0 AND is_registered = 0",
            (user_id,),
        ).fetchone()["cnt"]
        logs = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM agent_logs WHERE user_id = ? ORDER BY id DESC LIMIT 25", (user_id,)
            ).fetchall()
        ]

    schedule_by_hack: Dict[int, List[Dict[str, Any]]] = {}
    for s in schedules:
        schedule_by_hack.setdefault(s["hackathon_id"], []).append(s)

    conflicts: List[Dict[str, Any]] = []
    urgent_deadlines: List[Dict[str, Any]] = []
    unplanned: List[Dict[str, Any]] = []

    parsed_hacks = []
    for h in hackathons:
        start_dt = _parse_iso(h["start_date"])
        end_dt = _parse_iso(h["end_date"])
        parsed_hacks.append((h, start_dt, end_dt))

        if start_dt and end_dt:
            if start_dt > now and (start_dt - now) <= timedelta(hours=48):
                hours_left = round((start_dt - now).total_seconds() / 3600, 1)
                urgent_deadlines.append(
                    {
                        "hackathon_id": h["id"],
                        "title": h["title"],
                        "type": "starts_soon",
                        "hours_left": hours_left,
                        "message": f"'{h['title']}' starts in {hours_left}h.",
                    }
                )
            elif start_dt <= now <= end_dt:
                hours_left = round((end_dt - now).total_seconds() / 3600, 1)
                urgent_deadlines.append(
                    {
                        "hackathon_id": h["id"],
                        "title": h["title"],
                        "type": "active_now",
                        "hours_left": hours_left,
                        "message": f"'{h['title']}' is LIVE now ({hours_left}h left until end).",
                    }
                )

        if h["id"] not in schedule_by_hack and (not end_dt or end_dt > now):
            unplanned.append({"hackathon_id": h["id"], "title": h["title"]})

    # Conflict detection for overlapping dates
    for i in range(len(parsed_hacks)):
        h1, s1, e1 = parsed_hacks[i]
        if not s1 or not e1:
            continue
        for j in range(i + 1, len(parsed_hacks)):
            h2, s2, e2 = parsed_hacks[j]
            if not s2 or not e2:
                continue
            if s1 < e2 and s2 < e1:
                conflicts.append(
                    {
                        "hackathon_a": h1["title"],
                        "hackathon_b": h2["title"],
                        "message": f"Schedule overlap detected between '{h1['title']}' and '{h2['title']}'.",
                    }
                )

    status = "healthy"
    if conflicts:
        status = "warning"
    elif urgent_deadlines or unplanned:
        status = "attention"

    if log_findings:
        if conflicts:
            add_agent_log(
                f"Monitor detected {len(conflicts)} schedule conflict(s): {conflicts[0]['message']}",
                level="warning",
                category="conflict",
                user_id=user_id,
            )
        elif unplanned:
            add_agent_log(
                f"Monitor check: {len(unplanned)} registered hackathon(s) need a schedule plan.",
                level="info",
                category="monitor",
                user_id=user_id,
            )

    return {
        "status": status,
        "checked_at": utc_now_iso(),
        "stats": {
            "registered_count": len(hackathons),
            "discovered_count": discovered_count,
            "total_milestones": len(schedules),
            "completed_milestones": sum(1 for s in schedules if s["completed"]),
        },
        "conflicts": conflicts,
        "urgent_deadlines": urgent_deadlines,
        "unplanned_hackathons": unplanned,
        "logs": logs,
    }


def _call_gemini_json(prompt: str) -> Optional[str]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4},
    }
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(url, json=payload)
            if resp.status_code != 200:
                return None
            data = resp.json()
            return data["candidates"][0]["content"]["parts"][0]["text"]
    except Exception:
        return None


def _build_deterministic_plan(hackathon: Dict[str, Any], user_prompt: str = "") -> List[Dict[str, str]]:
    start_dt = _parse_iso(hackathon["start_date"]) or datetime.now() + timedelta(days=1)
    end_dt = _parse_iso(hackathon["end_date"]) or (start_dt + timedelta(hours=48))
    total_hours = max(6.0, (end_dt - start_dt).total_seconds() / 3600)

    tags = []
    try:
        tags = json.loads(hackathon.get("tags") or "[]")
    except Exception:
        pass
    theme_str = ", ".join(tags[:3]) if tags else "core tech stack"

    prep_start = start_dt - timedelta(hours=12)
    prep_end = start_dt - timedelta(hours=2)

    p1_end = start_dt + timedelta(hours=total_hours * 0.15)
    p2_end = start_dt + timedelta(hours=total_hours * 0.50)
    p3_end = start_dt + timedelta(hours=total_hours * 0.80)
    p4_end = start_dt + timedelta(hours=total_hours * 0.92)

    focus_note = f" (Focus: {user_prompt})" if user_prompt else ""

    return [
        {
            "title": "Pre-Hackathon Prep & Environment Setup",
            "description": f"Review rules, set up Git repo, starter boilerplate for {theme_str}, and align team roles.{focus_note}",
            "start_time": prep_start.isoformat(),
            "end_time": prep_end.isoformat(),
        },
        {
            "title": "Ideation, Scope Lock & Architecture",
            "description": "Finalize problem statement, MVP feature list, API/data schema, and UI wireframe.",
            "start_time": start_dt.isoformat(),
            "end_time": p1_end.isoformat(),
        },
        {
            "title": "Core MVP Build — Backend & Engine",
            "description": f"Implement primary {theme_str} logic, data models, and core endpoints.",
            "start_time": p1_end.isoformat(),
            "end_time": p2_end.isoformat(),
        },
        {
            "title": "Frontend Integration & Feature Polish",
            "description": "Connect UI to backend, handle edge cases, and verify end-to-end user flow.",
            "start_time": p2_end.isoformat(),
            "end_time": p3_end.isoformat(),
        },
        {
            "title": "Demo Video, Pitch Deck & Testing",
            "description": "Record a crisp 2-3 min demo video, write README, and test live deployment.",
            "start_time": p3_end.isoformat(),
            "end_time": p4_end.isoformat(),
        },
        {
            "title": "Final Submission Buffer",
            "description": "Submit project on platform 1-2 hours early to avoid last-minute upload issues.",
            "start_time": p4_end.isoformat(),
            "end_time": end_dt.isoformat(),
        },
    ]


def generate_schedule_plan(hackathon_id: int, user_prompt: str = "", user_id: int = 1) -> Dict[str, Any]:
    """Generate and persist a tailored schedule plan for a registered hackathon."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM hackathons WHERE id = ? AND user_id = ?", (hackathon_id, user_id)
        ).fetchone()
        if not row:
            raise ValueError("Hackathon not found")
        hackathon = dict(row)

    plan_items: Optional[List[Dict[str, str]]] = None
    used_gemini = False

    gemini_prompt = (
        f"You are an expert hackathon planner AI. Create a 5 to 6 phase schedule plan as a raw JSON array "
        f"(no markdown fences) for this hackathon:\n"
        f"Title: {hackathon['title']}\n"
        f"Tags: {hackathon['tags']}\n"
        f"Start: {hackathon['start_date']}\n"
        f"End: {hackathon['end_date']}\n"
        f"Description: {hackathon['description']}\n"
        f"User preference: {user_prompt or 'Balanced MVP build with early submission buffer'}\n"
        f"Each object must have keys: title, description, start_time (ISO 8601), end_time (ISO 8601)."
    )

    raw = _call_gemini_json(gemini_prompt)
    if raw:
        try:
            cleaned = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            parsed = json.loads(cleaned)
            if isinstance(parsed, list) and len(parsed) >= 3:
                plan_items = parsed
                used_gemini = True
        except Exception:
            plan_items = None

    if not plan_items:
        plan_items = _build_deterministic_plan(hackathon, user_prompt)

    with get_db() as conn:
        conn.execute("DELETE FROM schedules WHERE hackathon_id = ? AND ai_generated = 1", (hackathon_id,))
        for item in plan_items:
            conn.execute(
                """
                INSERT INTO schedules (hackathon_id, title, description, start_time, end_time, completed, ai_generated)
                VALUES (?, ?, ?, ?, ?, 0, 1)
                """,
                (
                    hackathon_id,
                    item.get("title", "Milestone"),
                    item.get("description", ""),
                    item.get("start_time", hackathon["start_date"]),
                    item.get("end_time", hackathon["end_date"]),
                ),
            )
        saved = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM schedules WHERE hackathon_id = ? ORDER BY start_time ASC", (hackathon_id,)
            ).fetchall()
        ]

    engine = "Gemini AI" if used_gemini else "Smart Planner Engine"
    add_agent_log(
        f"{engine} generated a {len(plan_items)}-phase schedule for '{hackathon['title']}'.",
        level="success",
        category="planner",
        user_id=user_id,
    )
    return {"hackathon_id": hackathon_id, "engine": engine, "schedules": saved}


def ask_agent(message: str, hackathon_id: Optional[int] = None, user_id: int = 1) -> Dict[str, Any]:
    """Conversational AI assistant that monitors the site and advises on hackathon schedules."""
    health = run_site_health_check(log_findings=False, user_id=user_id)
    with get_db() as conn:
        hackathons = [
            dict(r)
            for r in conn.execute(
                "SELECT id, title, start_date, end_date, tags FROM hackathons WHERE user_id = ? ORDER BY start_date ASC",
                (user_id,),
            ).fetchall()
        ]

    context = {
        "now": datetime.now().isoformat(),
        "registered_hackathons": hackathons,
        "conflicts": health["conflicts"],
        "urgent_deadlines": health["urgent_deadlines"],
        "unplanned_hackathons": health["unplanned_hackathons"],
    }

    gemini_reply = _call_gemini_json(
        f"You are the AI Monitor & Planner Agent for a personal Hackathon Planner website. "
        f"Answer concisely and helpfully based on this live site state:\n{json.dumps(context)}\n\n"
        f"User question: {message}"
    )

    if gemini_reply:
        reply = gemini_reply.strip()
        engine = "Gemini AI"
    else:
        engine = "Local AI Monitor"
        parts = []
        if health["conflicts"]:
            parts.append(f"⚠️ **Conflict Alert**: {health['conflicts'][0]['message']}")
        if health["urgent_deadlines"]:
            parts.append(f"⏱️ **Urgent**: {health['urgent_deadlines'][0]['message']}")
        if health["unplanned_hackathons"]:
            names = ", ".join(u["title"] for u in health["unplanned_hackathons"][:3])
            parts.append(f"📋 **Needs Schedule**: {names} — click any card and press **AI Generate Schedule**.")
        if not parts:
            if hackathons:
                next_h = hackathons[0]
                parts.append(
                    f"✅ All systems healthy. You have {len(hackathons)} registered hackathon(s). "
                    f"Next up: **{next_h['title']}** (starts {next_h['start_date'][:16].replace('T', ' ')})."
                )
            else:
                parts.append("No hackathons registered yet. Check the **Discover** tab or click **+ Add Hackathon**!")
        reply = "\n\n".join(parts)

    add_agent_log(f"Agent responded to query: \"{message[:60]}\"", level="info", category="planner", user_id=user_id)
    return {"reply": reply, "engine": engine, "health": health}
