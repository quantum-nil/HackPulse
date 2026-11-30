import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ai_agent import ask_agent, generate_schedule_plan, run_site_health_check
from database import add_agent_log, get_db, init_db, utc_now_iso
from discovery import run_daily_discovery

STATIC_DIR = Path(__file__).parent / "static"
scheduler = BackgroundScheduler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with get_db() as conn:
        disc_count = conn.execute("SELECT COUNT(*) FROM discovered_hackathons").fetchone()[0]
    if disc_count == 0:
        run_daily_discovery(trigger="startup")

    scheduler.add_job(lambda: run_daily_discovery(trigger="daily"), "interval", hours=24, id="daily_discovery", replace_existing=True)
    scheduler.add_job(lambda: run_site_health_check(log_findings=True), "interval", hours=6, id="agent_monitor", replace_existing=True)
    scheduler.start()
    add_agent_log("Background scheduler started (daily discovery + AI site monitor).", level="info", category="monitor")
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Hackathon Planner Assistant", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# --- Pydantic Models ---
class HackathonCreate(BaseModel):
    title: str
    organizer: str = ""
    description: str = ""
    url: str = ""
    location: str = "Online"
    tags: List[str] = []
    start_date: str
    end_date: str
    registration_deadline: str = ""
    notes: str = ""


class HackathonUpdate(BaseModel):
    title: Optional[str] = None
    organizer: Optional[str] = None
    description: Optional[str] = None
    url: Optional[str] = None
    location: Optional[str] = None
    tags: Optional[List[str]] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    registration_deadline: Optional[str] = None
    notes: Optional[str] = None
    status: Optional[str] = None


class ScheduleItemCreate(BaseModel):
    title: str
    description: str = ""
    start_time: str
    end_time: str


class ScheduleItemToggle(BaseModel):
    completed: bool


class InterestCreate(BaseModel):
    keyword: str


class PlanRequest(BaseModel):
    prompt: str = ""


class AgentAskRequest(BaseModel):
    message: str
    hackathon_id: Optional[int] = None


def _row_to_hackathon(row) -> dict:
    d = dict(row)
    try:
        d["tags"] = json.loads(d.get("tags") or "[]")
    except Exception:
        d["tags"] = []
    return d


@app.get("/")
def serve_index():
    return FileResponse(STATIC_DIR / "index.html")


# --- Registered Hackathons ---
@app.get("/api/hackathons")
def list_hackathons():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM hackathons ORDER BY start_date ASC").fetchall()
        schedules = conn.execute("SELECT * FROM schedules ORDER BY start_time ASC").fetchall()
    sched_map = {}
    for s in schedules:
        sched_map.setdefault(s["hackathon_id"], []).append(dict(s))
    result = []
    for r in rows:
        item = _row_to_hackathon(r)
        item["schedules"] = sched_map.get(item["id"], [])
        result.append(item)
    return result


@app.post("/api/hackathons", status_code=201)
def create_hackathon(payload: HackathonCreate):
    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO hackathons
            (title, organizer, description, url, location, tags, start_date, end_date, registration_deadline, notes, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'registered', ?)
            """,
            (
                payload.title,
                payload.organizer,
                payload.description,
                payload.url,
                payload.location,
                json.dumps(payload.tags),
                payload.start_date,
                payload.end_date,
                payload.registration_deadline,
                payload.notes,
                utc_now_iso(),
            ),
        )
        new_id = cur.lastrowid
        row = conn.execute("SELECT * FROM hackathons WHERE id = ?", (new_id,)).fetchone()
    add_agent_log(f"Registered new hackathon: '{payload.title}'.", level="success", category="monitor")
    item = _row_to_hackathon(row)
    item["schedules"] = []
    return item


@app.patch("/api/hackathons/{hackathon_id}")
def update_hackathon(hackathon_id: int, payload: HackathonUpdate):
    with get_db() as conn:
        existing = conn.execute("SELECT * FROM hackathons WHERE id = ?", (hackathon_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Hackathon not found")
        updates = payload.model_dump(exclude_unset=True)
        if "tags" in updates and updates["tags"] is not None:
            updates["tags"] = json.dumps(updates["tags"])
        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
            conn.execute(f"UPDATE hackathons SET {set_clause} WHERE id = ?", (*updates.values(), hackathon_id))
        row = conn.execute("SELECT * FROM hackathons WHERE id = ?", (hackathon_id,)).fetchone()
    return _row_to_hackathon(row)


@app.delete("/api/hackathons/{hackathon_id}")
def delete_hackathon(hackathon_id: int):
    with get_db() as conn:
        row = conn.execute("SELECT title FROM hackathons WHERE id = ?", (hackathon_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Hackathon not found")
        conn.execute("DELETE FROM hackathons WHERE id = ?", (hackathon_id,))
    add_agent_log(f"Removed hackathon '{row['title']}' from dashboard.", level="info", category="monitor")
    return {"deleted": hackathon_id}


# --- Schedules ---
@app.post("/api/hackathons/{hackathon_id}/schedules", status_code=201)
def add_schedule_item(hackathon_id: int, payload: ScheduleItemCreate):
    with get_db() as conn:
        exists = conn.execute("SELECT id FROM hackathons WHERE id = ?", (hackathon_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Hackathon not found")
        cur = conn.execute(
            """
            INSERT INTO schedules (hackathon_id, title, description, start_time, end_time, completed, ai_generated)
            VALUES (?, ?, ?, ?, ?, 0, 0)
            """,
            (hackathon_id, payload.title, payload.description, payload.start_time, payload.end_time),
        )
        row = conn.execute("SELECT * FROM schedules WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


@app.patch("/api/schedules/{schedule_id}")
def toggle_schedule_item(schedule_id: int, payload: ScheduleItemToggle):
    with get_db() as conn:
        exists = conn.execute("SELECT id FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Schedule item not found")
        conn.execute("UPDATE schedules SET completed = ? WHERE id = ?", (1 if payload.completed else 0, schedule_id))
        row = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
    return dict(row)


@app.delete("/api/schedules/{schedule_id}")
def delete_schedule_item(schedule_id: int):
    with get_db() as conn:
        conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
    return {"deleted": schedule_id}


# --- Daily Discovery & Interests ---
@app.get("/api/discovery")
def list_discovered():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM discovered_hackathons WHERE is_dismissed = 0 AND is_registered = 0 ORDER BY start_date ASC"
        ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        for col in ("tags", "matched_interests"):
            try:
                d[col] = json.loads(d.get(col) or "[]")
            except Exception:
                d[col] = []
        result.append(d)
    return result


@app.post("/api/discovery/scan")
def trigger_discovery_scan():
    return run_daily_discovery(trigger="manual")


@app.post("/api/discovery/{discovered_id}/register")
def register_discovered_hackathon(discovered_id: int):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM discovered_hackathons WHERE id = ?", (discovered_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Discovered hackathon not found")
        cur = conn.execute(
            """
            INSERT INTO hackathons
            (title, organizer, description, url, location, tags, start_date, end_date, registration_deadline, notes, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'registered', ?)
            """,
            (
                row["title"],
                row["organizer"],
                row["description"],
                row["url"],
                row["location"],
                row["tags"],
                row["start_date"],
                row["end_date"],
                row["start_date"],
                utc_now_iso(),
            ),
        )
        new_id = cur.lastrowid
        conn.execute("UPDATE discovered_hackathons SET is_registered = 1 WHERE id = ?", (discovered_id,))
        created = conn.execute("SELECT * FROM hackathons WHERE id = ?", (new_id,)).fetchone()
    add_agent_log(f"Registered '{row['title']}' from Daily Discovery.", level="success", category="discovery")
    item = _row_to_hackathon(created)
    item["schedules"] = []
    return item


@app.post("/api/discovery/{discovered_id}/dismiss")
def dismiss_discovered_hackathon(discovered_id: int):
    with get_db() as conn:
        conn.execute("UPDATE discovered_hackathons SET is_dismissed = 1 WHERE id = ?", (discovered_id,))
    return {"dismissed": discovered_id}


@app.get("/api/interests")
def list_interests():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM interests ORDER BY keyword ASC").fetchall()
    return [dict(r) for r in rows]


@app.post("/api/interests", status_code=201)
def add_interest(payload: InterestCreate):
    kw = payload.keyword.strip()
    if not kw:
        raise HTTPException(status_code=400, detail="Keyword cannot be empty")
    with get_db() as conn:
        conn.execute("INSERT OR IGNORE INTO interests (keyword) VALUES (?)", (kw,))
        row = conn.execute("SELECT * FROM interests WHERE keyword = ?", (kw,)).fetchone()
    return dict(row)


@app.delete("/api/interests/{interest_id}")
def delete_interest(interest_id: int):
    with get_db() as conn:
        conn.execute("DELETE FROM interests WHERE id = ?", (interest_id,))
    return {"deleted": interest_id}


# --- AI Agent Monitor & Planner ---
@app.get("/api/agent/monitor")
def get_agent_monitor():
    health = run_site_health_check(log_findings=False)
    job = scheduler.get_job("daily_discovery")
    health["next_discovery_run"] = job.next_run_time.isoformat() if job and job.next_run_time else None
    return health


@app.post("/api/agent/plan/{hackathon_id}")
def create_ai_schedule(hackathon_id: int, payload: PlanRequest):
    try:
        return generate_schedule_plan(hackathon_id, payload.prompt)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/agent/ask")
def ask_ai_agent(payload: AgentAskRequest):
    return ask_agent(payload.message, payload.hackathon_id)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=False)
