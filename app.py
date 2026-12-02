import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlencode

import httpx
from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ai_agent import ask_agent, generate_schedule_plan, run_site_health_check
from database import (
    add_agent_log,
    create_session,
    get_db,
    get_user_by_session,
    hash_password,
    init_db,
    seed_user_defaults,
    utc_now_iso,
    verify_password,
)
from discovery import run_daily_discovery
from notifications import (
    build_ics_calendar,
    check_and_send_deadline_emails,
    is_smtp_configured,
    send_test_email,
)

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"
SESSION_COOKIE = "hp_session"
_OAUTH_STATES: dict[str, float] = {}
scheduler = BackgroundScheduler()


def _load_dotenv():
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and v:
            os.environ.setdefault(k, v)


_load_dotenv()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    scheduler.add_job(
        lambda: run_daily_discovery(trigger="daily"),
        "interval",
        hours=24,
        id="daily_discovery",
        replace_existing=True,
    )
    scheduler.add_job(
        lambda: run_site_health_check(log_findings=True),
        "interval",
        hours=6,
        id="agent_monitor",
        replace_existing=True,
    )
    scheduler.add_job(
        lambda: check_and_send_deadline_emails(),
        "interval",
        minutes=30,
        id="deadline_email_alerts",
        replace_existing=True,
    )
    scheduler.start()
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)


app = FastAPI(title="HackPulse — AI Hackathon Planner", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# --- Auth Dependency ---
def get_optional_user(request: Request) -> Optional[dict]:
    token = request.cookies.get(SESSION_COOKIE)
    return get_user_by_session(token)


def require_user(request: Request) -> dict:
    user = get_optional_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


# --- Pydantic Models ---
class SignUpRequest(BaseModel):
    name: str
    email: str
    password: str


class LoginRequest(BaseModel):
    email: str
    password: str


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


def _set_session_cookie(response: Response, token: str):
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=14 * 86400,
        path="/",
    )


# --- Page Routes ---
@app.get("/")
def serve_index(request: Request):
    if not get_optional_user(request):
        return RedirectResponse(url="/auth", status_code=302, headers={"Cache-Control": "no-store"})
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/auth")
def serve_auth(request: Request):
    if get_optional_user(request):
        return RedirectResponse(url="/", status_code=302, headers={"Cache-Control": "no-store"})
    return FileResponse(STATIC_DIR / "auth.html", headers={"Cache-Control": "no-store"})


# --- Auth Endpoints ---
@app.get("/api/auth/me")
def auth_me(user: dict = Depends(require_user)):
    return user


@app.post("/api/auth/signup", status_code=201)
def auth_signup(payload: SignUpRequest, response: Response):
    email = payload.email.strip().lower()
    name = payload.name.strip()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    if len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")

    with get_db() as conn:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="An account with this email already exists. Please log in.")
        cur = conn.execute(
            """
            INSERT INTO users (email, name, password_hash, auth_provider, created_at)
            VALUES (?, ?, ?, 'local', ?)
            """,
            (email, name or email.split("@")[0], hash_password(payload.password), utc_now_iso()),
        )
        user_id = cur.lastrowid

    seed_user_defaults(user_id)
    run_daily_discovery(trigger="signup", user_id=user_id)
    token = create_session(user_id)
    _set_session_cookie(response, token)
    return {"id": user_id, "email": email, "name": name or email.split("@")[0], "auth_provider": "local"}


@app.post("/api/auth/login")
def auth_login(payload: LoginRequest, response: Response):
    email = payload.email.strip().lower()
    with get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if not row or not row["password_hash"] or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    token = create_session(row["id"])
    _set_session_cookie(response, token)
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"] or email.split("@")[0],
        "avatar_url": row["avatar_url"],
        "auth_provider": row["auth_provider"],
    }


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with get_db() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"logged_out": True}


def _google_redirect_uri(request: Request) -> str:
    explicit = os.getenv("GOOGLE_REDIRECT_URI", "").strip()
    if explicit:
        return explicit
    uri = str(request.url_for("google_sso_callback"))
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    if proto == "https" and uri.startswith("http://"):
        uri = "https://" + uri[len("http://"):]
    return uri


# --- Google SSO (OAuth 2.0 / OpenID Connect) ---
@app.get("/api/auth/google/login")
def google_sso_login(request: Request):
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        return RedirectResponse(url="/auth?error=google_not_configured", status_code=302)

    redirect_uri = _google_redirect_uri(request)
    state = secrets.token_urlsafe(24)
    now = time.time()
    # Prune expired states and store new single-use state for 10 minutes
    for k, exp in list(_OAUTH_STATES.items()):
        if exp < now:
            _OAUTH_STATES.pop(k, None)
    _OAUTH_STATES[state] = now + 600

    params = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "access_type": "online",
            "prompt": "select_account",
        }
    )
    return RedirectResponse(url=f"https://accounts.google.com/o/oauth2/v2/auth?{params}", status_code=302)


@app.get("/api/auth/google/callback", name="google_sso_callback")
def google_sso_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if error or not code:
        return RedirectResponse(url="/auth?error=google_cancelled", status_code=302)

    exp = _OAUTH_STATES.pop(state, None)
    if not exp or exp < time.time():
        return RedirectResponse(url="/auth?error=invalid_state", status_code=302)

    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    redirect_uri = _google_redirect_uri(request)

    try:
        with httpx.Client(timeout=10.0) as client:
            token_resp = client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            if token_resp.status_code != 200:
                return RedirectResponse(url="/auth?error=google_token_failed", status_code=302)
            access_token = token_resp.json().get("access_token")

            info_resp = client.get(
                "https://www.googleapis.com/oauth2/v3/userinfo",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if info_resp.status_code != 200:
                return RedirectResponse(url="/auth?error=google_profile_failed", status_code=302)
            profile = info_resp.json()
    except Exception:
        return RedirectResponse(url="/auth?error=google_network_error", status_code=302)

    email = str(profile.get("email", "")).strip().lower()
    if not email:
        return RedirectResponse(url="/auth?error=google_no_email", status_code=302)
    name = profile.get("name") or email.split("@")[0]
    google_sub = str(profile.get("sub", ""))
    avatar_url = str(profile.get("picture", ""))

    is_new_user = False
    with get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if row:
            user_id = row["id"]
            conn.execute(
                "UPDATE users SET google_sub = ?, avatar_url = ?, name = COALESCE(NULLIF(name, ''), ?) WHERE id = ?",
                (google_sub, avatar_url, name, user_id),
            )
        else:
            is_new_user = True
            cur = conn.execute(
                """
                INSERT INTO users (email, name, google_sub, avatar_url, auth_provider, created_at)
                VALUES (?, ?, ?, ?, 'google', ?)
                """,
                (email, name, google_sub, avatar_url, utc_now_iso()),
            )
            user_id = cur.lastrowid

    if is_new_user:
        seed_user_defaults(user_id)
        run_daily_discovery(trigger="google_signup", user_id=user_id)

    session_token = create_session(user_id)
    resp = RedirectResponse(url="/", status_code=302)
    _set_session_cookie(resp, session_token)
    return resp


# --- Registered Hackathons ---
@app.get("/api/hackathons")
def list_hackathons(user: dict = Depends(require_user)):
    uid = user["id"]
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM hackathons WHERE user_id = ? ORDER BY start_date ASC", (uid,)
        ).fetchall()
        hack_ids = [r["id"] for r in rows]
        schedules = []
        if hack_ids:
            placeholders = ",".join("?" for _ in hack_ids)
            schedules = conn.execute(
                f"SELECT * FROM schedules WHERE hackathon_id IN ({placeholders}) ORDER BY start_time ASC",
                hack_ids,
            ).fetchall()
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
def create_hackathon(payload: HackathonCreate, user: dict = Depends(require_user)):
    uid = user["id"]
    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO hackathons
            (user_id, title, organizer, description, url, location, tags, start_date, end_date, registration_deadline, notes, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'registered', ?)
            """,
            (
                uid,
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
    add_agent_log(f"Registered new hackathon: '{payload.title}'.", level="success", category="monitor", user_id=uid)
    item = _row_to_hackathon(row)
    item["schedules"] = []
    return item


@app.patch("/api/hackathons/{hackathon_id}")
def update_hackathon(hackathon_id: int, payload: HackathonUpdate, user: dict = Depends(require_user)):
    uid = user["id"]
    with get_db() as conn:
        existing = conn.execute(
            "SELECT * FROM hackathons WHERE id = ? AND user_id = ?", (hackathon_id, uid)
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Hackathon not found")
        updates = payload.model_dump(exclude_unset=True)
        if "tags" in updates and updates["tags"] is not None:
            updates["tags"] = json.dumps(updates["tags"])
        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
            conn.execute(
                f"UPDATE hackathons SET {set_clause} WHERE id = ? AND user_id = ?",
                (*updates.values(), hackathon_id, uid),
            )
        row = conn.execute("SELECT * FROM hackathons WHERE id = ?", (hackathon_id,)).fetchone()
    return _row_to_hackathon(row)


@app.delete("/api/hackathons/{hackathon_id}")
def delete_hackathon(hackathon_id: int, user: dict = Depends(require_user)):
    uid = user["id"]
    with get_db() as conn:
        row = conn.execute(
            "SELECT title FROM hackathons WHERE id = ? AND user_id = ?", (hackathon_id, uid)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Hackathon not found")
        conn.execute("DELETE FROM hackathons WHERE id = ? AND user_id = ?", (hackathon_id, uid))
    add_agent_log(f"Removed hackathon '{row['title']}' from dashboard.", level="info", category="monitor", user_id=uid)
    return {"deleted": hackathon_id}


# --- Schedules ---
@app.post("/api/hackathons/{hackathon_id}/schedules", status_code=201)
def add_schedule_item(hackathon_id: int, payload: ScheduleItemCreate, user: dict = Depends(require_user)):
    uid = user["id"]
    with get_db() as conn:
        exists = conn.execute(
            "SELECT id FROM hackathons WHERE id = ? AND user_id = ?", (hackathon_id, uid)
        ).fetchone()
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
def toggle_schedule_item(schedule_id: int, payload: ScheduleItemToggle, user: dict = Depends(require_user)):
    uid = user["id"]
    with get_db() as conn:
        exists = conn.execute(
            """
            SELECT s.id FROM schedules s
            JOIN hackathons h ON h.id = s.hackathon_id
            WHERE s.id = ? AND h.user_id = ?
            """,
            (schedule_id, uid),
        ).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Schedule item not found")
        conn.execute("UPDATE schedules SET completed = ? WHERE id = ?", (1 if payload.completed else 0, schedule_id))
        row = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
    return dict(row)


@app.delete("/api/schedules/{schedule_id}")
def delete_schedule_item(schedule_id: int, user: dict = Depends(require_user)):
    uid = user["id"]
    with get_db() as conn:
        conn.execute(
            """
            DELETE FROM schedules WHERE id = ? AND hackathon_id IN (
                SELECT id FROM hackathons WHERE user_id = ?
            )
            """,
            (schedule_id, uid),
        )
    return {"deleted": schedule_id}


# --- Daily Discovery & Interests ---
@app.get("/api/discovery")
def list_discovered(user: dict = Depends(require_user)):
    uid = user["id"]
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM discovered_hackathons WHERE user_id = ? AND is_dismissed = 0 AND is_registered = 0 ORDER BY start_date ASC",
            (uid,),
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
def trigger_discovery_scan(user: dict = Depends(require_user)):
    return run_daily_discovery(trigger="manual", user_id=user["id"])


@app.post("/api/discovery/{discovered_id}/register")
def register_discovered_hackathon(discovered_id: int, user: dict = Depends(require_user)):
    uid = user["id"]
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM discovered_hackathons WHERE id = ? AND user_id = ?", (discovered_id, uid)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Discovered hackathon not found")
        cur = conn.execute(
            """
            INSERT INTO hackathons
            (user_id, title, organizer, description, url, location, tags, start_date, end_date, registration_deadline, notes, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'registered', ?)
            """,
            (
                uid,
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
        conn.execute("UPDATE discovered_hackathons SET is_registered = 1 WHERE id = ? AND user_id = ?", (discovered_id, uid))
        created = conn.execute("SELECT * FROM hackathons WHERE id = ?", (new_id,)).fetchone()
    add_agent_log(f"Registered '{row['title']}' from Daily Discovery.", level="success", category="discovery", user_id=uid)
    item = _row_to_hackathon(created)
    item["schedules"] = []
    return item


@app.post("/api/discovery/{discovered_id}/dismiss")
def dismiss_discovered_hackathon(discovered_id: int, user: dict = Depends(require_user)):
    uid = user["id"]
    with get_db() as conn:
        conn.execute("UPDATE discovered_hackathons SET is_dismissed = 1 WHERE id = ? AND user_id = ?", (discovered_id, uid))
    return {"dismissed": discovered_id}


@app.get("/api/interests")
def list_interests(user: dict = Depends(require_user)):
    uid = user["id"]
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM interests WHERE user_id = ? ORDER BY keyword ASC", (uid,)).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/interests", status_code=201)
def add_interest(payload: InterestCreate, user: dict = Depends(require_user)):
    uid = user["id"]
    kw = payload.keyword.strip()
    if not kw:
        raise HTTPException(status_code=400, detail="Keyword cannot be empty")
    with get_db() as conn:
        existing = conn.execute(
            "SELECT * FROM interests WHERE user_id = ? AND LOWER(keyword) = LOWER(?)", (uid, kw)
        ).fetchone()
        if not existing:
            conn.execute("INSERT INTO interests (user_id, keyword) VALUES (?, ?)", (uid, kw))
            existing = conn.execute(
                "SELECT * FROM interests WHERE user_id = ? AND LOWER(keyword) = LOWER(?)", (uid, kw)
            ).fetchone()
    return dict(existing)


@app.delete("/api/interests/{interest_id}")
def delete_interest(interest_id: int, user: dict = Depends(require_user)):
    uid = user["id"]
    with get_db() as conn:
        conn.execute("DELETE FROM interests WHERE id = ? AND user_id = ?", (interest_id, uid))
    return {"deleted": interest_id}


# --- AI Agent Monitor & Planner ---
@app.get("/api/agent/monitor")
def get_agent_monitor(user: dict = Depends(require_user)):
    health = run_site_health_check(log_findings=False, user_id=user["id"])
    job = scheduler.get_job("daily_discovery")
    health["next_discovery_run"] = job.next_run_time.isoformat() if job and job.next_run_time else None
    return health


@app.post("/api/agent/plan/{hackathon_id}")
def create_ai_schedule(hackathon_id: int, payload: PlanRequest, user: dict = Depends(require_user)):
    try:
        return generate_schedule_plan(hackathon_id, payload.prompt, user_id=user["id"])
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/agent/ask")
def ask_ai_agent(payload: AgentAskRequest, user: dict = Depends(require_user)):
    return ask_agent(payload.message, payload.hackathon_id, user_id=user["id"])


# --- Calendar Export (.ics) & Email Deadline Alerts ---
@app.get("/api/hackathons/{hackathon_id}/calendar.ics")
def export_hackathon_calendar(hackathon_id: int, user: dict = Depends(require_user)):
    uid = user["id"]
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM hackathons WHERE id = ? AND user_id = ?", (hackathon_id, uid)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Hackathon not found")
        hackathon = dict(row)

    ics_content = build_ics_calendar(hackathon)
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in hackathon["title"]).strip("_") or "hackathon"
    return Response(
        content=ics_content,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.ics"'},
    )


@app.get("/api/notifications/status")
def notifications_status(user: dict = Depends(require_user)):
    uid = user["id"]
    with get_db() as conn:
        sent_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT hackathon_id, alert_type, sent_at FROM sent_notifications WHERE user_id = ? ORDER BY id DESC LIMIT 15",
                (uid,),
            ).fetchall()
        ]
    return {
        "smtp_configured": is_smtp_configured(),
        "user_email": user["email"],
        "recent_alerts": sent_rows,
    }


@app.post("/api/notifications/test")
def notifications_test(user: dict = Depends(require_user)):
    return send_test_email(user)


@app.post("/api/notifications/check")
def notifications_check_now(user: dict = Depends(require_user)):
    return check_and_send_deadline_emails(user_id=user["id"])


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=False)
