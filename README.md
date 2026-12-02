# HackPulse — AI Hackathon Planner & Live Countdown Assistant

**HackPulse** is a multi-user hackathon management, discovery, and AI planning web application built with **Python (FastAPI + PostgreSQL/SQLite + APScheduler)** and a **Rose & Cream Spatial Liquid Glassmorphism** frontend (**HTML, CSS, Vanilla JavaScript**) using the **Sansation** font family.

It authenticates users via **Email/Password** or **Google SSO (OAuth 2.0)**, tracks each user's registered hackathons with continuous 1-second live countdown timers, scans daily for upcoming hackathons matching their interests, and integrates an AI Monitor & Schedule Planner agent to detect date conflicts, flag urgent deadlines, and generate step-by-step execution plans.

---

## Key Features

### 1. Multi-User Authentication & Google SSO
- **Dedicated Auth Gate (`/auth`)**: Unauthenticated visits to `/` automatically redirect (`302`) to `/auth`, featuring a product showcase, **Sign Up / Login** tabs (defaulting to **Login** for returning users), and a **Show / Hide** password toggle.
- **Google Sign-In (OAuth 2.0 / OIDC)**: Supports signing in directly with a Google account via `/api/auth/google/login` and `/api/auth/google/callback`, using server-side single-use CSRF `state` validation.
- **Security & Isolation**: Passwords are hashed with `scrypt` + per-user random salt, sessions use `HttpOnly` cookies (`hp_session`), and all hackathons, schedules, interests, discovery matches, and AI logs are isolated per `user_id`.

### 2. Live Running Countdown Timers & Card Dashboard
- **Master Next-Hackathon Timer**: Displays a continuous 1-second ticking countdown (`DAYS : HRS : MIN : SEC`) for your closest upcoming or currently live hackathon.
- **Registered Hackathon Cards**: Every registered hackathon is rendered as an interactive Liquid Glassmorphism card showing its live status (`UPCOMING`, `LIVE NOW`, `ENDED`), organizer, location, date range, tags, schedule completion progress bar, and individual live countdown timer.
- **Click-to-View Detail Modal**: Clicking any card opens a frosted-glass modal with full event details, external event link, live timer, manual milestone creation, interactive task checkboxes, and one-click AI schedule generation.

### 3. Daily Hackathon Discovery Engine
- **Automated Daily Background Scan**: Powered by `APScheduler`, scans every 24 hours (plus an on-demand **Scan Now** button) for upcoming hackathons.
- **Interest-Based Filtering**: Manage custom interest keywords (e.g., `AI`, `Web`, `Python`, `Cloud`, `Open Source`) per user to filter discovered events.
- **Live + Fallback Sources**: Fetches upcoming public hackathons from the Devpost API (`https://devpost.com/api/hackathons`) with a curated future-dated fallback catalog, deduplicating against already-registered events.
- **One-Click Registration**: Promote any discovered hackathon directly into **My Hackathons** with an active live timer.

### 4. Automated Deadline Email Alerts & Calendar Export
- **Proactive Email Reminders (`notifications.py`)**:
  - Background `APScheduler` job checks all registered hackathons every **30 minutes** and sends one-time email alerts (deduplicated in `sent_notifications`) at **48h & 24h before start** and **24h, 6h & 2h before the submission deadline ends**.
  - Supports **Brevo** (`BREVO_API_KEY`) and **Resend** (`RESEND_API_KEY`) over **HTTPS (port 443)** for full compatibility with Render's free tier, with `SMTP_*` fallback.
  - Includes **Send Test Email** and **Check Deadlines Now** controls in the **AI Monitor** tab.
- **One-Click Calendar Export (`.ics` & Google Calendar)**:
  - Every hackathon's detail modal includes **Download `.ics`** (an RFC 5545 calendar file with both the event and a `[DEADLINE] Submission Due` event carrying **24-hour** and **2-hour** `VALARM` reminders) and a pre-filled **Google Calendar** link.

### 5. AI Agent Monitor & Schedule Planner
- **Site & Schedule Monitoring**:
  - Runs periodic health checks (every 6 hours and on-demand) to detect **overlapping hackathon dates** (schedule conflicts), **urgent deadlines** (< 48 hours), and **unplanned hackathons**.
  - Records all system, discovery, conflict, and planner events in a live **Agent Activity Log**.
- **AI Schedule Generator**:
  - Generates a 6-phase preparation and execution timeline (*Pre-Hackathon Prep*, *Ideation & Scope Lock*, *Core MVP Build*, *Frontend Integration*, *Demo & Pitch Prep*, and *Final Submission Buffer*) tailored to each hackathon's duration and tags.
  - Supports **Google Gemini** (`gemini-2.5-flash`) when `GEMINI_API_KEY` is set, with an automatic deterministic local planner fallback so all features work out-of-the-box.
- **Interactive AI Planner Q&A**: Ask the agent about schedule conflicts, upcoming priorities, or prep advice in the **AI Monitor** tab.

### 6. Rose & Cream Liquid Glassmorphism UI & Background Video Controls
- **Color Palette & Glassmorphism**: Styled with `#CB7087` (primary rose), `#EDBECA` (soft blossom), `#FFD6DC` (blush), and `#FFF1E4` (warm cream), using multi-layered `backdrop-filter: blur(24px) saturate(180%)` cards, specular inner highlights, SVG circular progress rings, and rose circular analytics badges.
- **Sansation Typography**: Bundled with the full **Sansation** font family (`Light`, `LightItalic`, `Regular`, `Italic`, `Bold`, `BoldItalic`) in `static/fonts/`.
- **Dashboard-Only Background Videos**: Includes two local looping background videos (`hackpulse-1.mp4` and `hackpulse-2.mp4`) visible behind the cards only on the main **Dashboard** view, with bottom pill controls to switch videos (`Video 1/2` ↔ `Video 2/2`) and cycle blur levels (`Off` → `Soft` → `Med` → `High`).

---

## Architecture & Tech Stack

| Layer | Technology |
| --- | --- |
| **Backend API** | Python 3.12, FastAPI, Uvicorn, Pydantic |
| **Database** | PostgreSQL (`psycopg[binary]`) via `DATABASE_URL` in production, or SQLite (`hackathon_planner.db`) locally |
| **Scheduler** | APScheduler (`BackgroundScheduler`) |
| **HTTP Client** | `httpx` (Google OAuth, Devpost API, & Gemini REST API) |
| **Frontend** | Semantic HTML5 (`<dialog>` modals), Modern CSS3 (Liquid Glassmorphism), Vanilla JS |

---

## Project Structure

```text
hackathon-planner/
├── app.py                  # FastAPI server, Auth/Google SSO, REST API, APScheduler
├── database.py             # Dual PostgreSQL/SQLite layer, auth hashing, schema init
├── discovery.py            # Daily hackathon discovery & interest matching engine
├── ai_agent.py             # AI site monitor, conflict detector, and schedule planner
├── notifications.py        # Brevo/Resend HTTPS & SMTP deadline emails + .ics calendar export
├── requirements.txt        # Python dependencies
├── .gitignore
└── static/
    ├── auth.html           # Sign Up / Login / Google SSO page
    ├── auth.js             # Auth mode switching, show-password toggle, form handling
    ├── index.html          # Main spatial dashboard & native <dialog> modals
    ├── styles.css          # Rose & Cream Liquid Glassmorphism theme & @font-face rules
    ├── app.js              # Live 1s timers, card rendering, discovery, video & AI UI
    ├── fonts/              # Sansation TTF font family (Light, Regular, Bold + Italics)
    ├── hackpulse-1.mp4     # Dashboard background video 1
    ├── hackpulse-2.mp4     # Dashboard background video 2
    └── bg-motion.mp4       # Generated monochrome wave motion fallback video
```

---

## Database Schema

`database.py` initializes seven tables (supporting both PostgreSQL `SERIAL` and SQLite `AUTOINCREMENT`):
1. `users` — User accounts (`email`, `name`, `password_hash`, `google_sub`, `avatar_url`, `auth_provider`, `created_at`).
2. `sessions` — Active login sessions (`token`, `user_id`, `created_at`, `expires_at`).
3. `hackathons` — Registered hackathons per user (`user_id`, `title`, `organizer`, `description`, `url`, `location`, `tags`, `start_date`, `end_date`, `registration_deadline`, `notes`, `status`, `created_at`).
4. `schedules` — Milestones per hackathon (`hackathon_id`, `title`, `description`, `start_time`, `end_time`, `completed`, `ai_generated`).
5. `discovered_hackathons` — Daily-discovered events per user (`user_id`, `external_id`, `title`, `organizer`, `url`, `tags`, `start_date`, `end_date`, `source`, `matched_interests`, `is_dismissed`, `is_registered`).
6. `interests` — User interest keywords (`user_id`, `keyword`).
7. `agent_logs` — Timestamped logs per user from the AI Monitor, Discovery Engine, and Schedule Planner.
8. `sent_notifications` — Tracks sent deadline email alerts (`user_id`, `hackathon_id`, `alert_type`, `sent_at`) to prevent duplicate emails.

---

## API Reference

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/` | Redirects to `/auth` if logged out; serves dashboard if logged in |
| `GET` | `/auth` | Serves the Sign Up / Login / Google SSO page |
| `POST` | `/api/auth/signup` | Register a new email/password account |
| `POST` | `/api/auth/login` | Log in with email & password |
| `POST` | `/api/auth/logout` | Clear session cookie and log out |
| `GET` | `/api/auth/me` | Get current authenticated user |
| `GET` | `/api/auth/google/login` | Initiate Google OAuth 2.0 sign-in |
| `GET` | `/api/auth/google/callback` | Handle Google OAuth 2.0 callback & issue session |
| `GET` / `POST` | `/api/hackathons` | List or register hackathons for the current user |
| `PATCH` / `DELETE` | `/api/hackathons/{id}` | Update or delete a registered hackathon |
| `POST` | `/api/hackathons/{id}/schedules` | Add a custom schedule milestone |
| `PATCH` / `DELETE` | `/api/schedules/{id}` | Toggle completion or delete a schedule milestone |
| `GET` | `/api/discovery` | List active discovered hackathons |
| `POST` | `/api/discovery/scan` | Manually trigger the daily discovery scan |
| `POST` | `/api/discovery/{id}/register` | Register a discovered hackathon onto the dashboard |
| `POST` | `/api/discovery/{id}/dismiss` | Dismiss a discovered hackathon |
| `GET` / `POST` / `DELETE` | `/api/interests` | Manage discovery interest keywords |
| `GET` | `/api/agent/monitor` | Get live site health, conflicts, urgent deadlines, and logs |
| `POST` | `/api/agent/plan/{id}` | Generate an AI schedule plan for a hackathon |
| `POST` | `/api/agent/ask` | Ask the AI Monitor & Planner agent a question |
| `GET` | `/api/hackathons/{id}/calendar.ics` | Download `.ics` calendar file with 24h & 2h deadline alarms |
| `GET` | `/api/notifications/status` | Check active email provider & recent sent alerts |
| `POST` | `/api/notifications/test` | Send a test deadline alert email to the signed-in user |
| `POST` | `/api/notifications/check` | Manually run deadline email checks now |

---

## Getting Started & Deployment (Render)

### 1. Clone & Install Dependencies

**Windows (PowerShell):**
```powershell
git clone https://github.com/quantum-nil/HackPulse.git
cd HackPulse
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS / Linux:**
```bash
git clone https://github.com/quantum-nil/HackPulse.git
cd HackPulse
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Environment Variables (`.env` / Render)
Create a `.env` file locally (excluded from Git) or add these in **Render → Environment**:
- `DATABASE_URL` — PostgreSQL connection string for persistent cloud storage (leave blank locally to use SQLite).
- `GOOGLE_CLIENT_ID` & `GOOGLE_CLIENT_SECRET` — Google Cloud OAuth 2.0 credentials for **Continue with Google**.
- `GOOGLE_REDIRECT_URI` — Optional explicit callback URL (auto-detected from request host if left blank; register `https://<your-app>.onrender.com/api/auth/google/callback` in Google Cloud Console).
- `GEMINI_API_KEY` — Optional Google Gemini API key for AI schedule generation & Q&A.
- `BREVO_API_KEY` / `RESEND_API_KEY` & `EMAIL_FROM` — HTTPS email API credentials for automated deadline alerts (recommended on Render Free Tier, which blocks outbound SMTP).
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM` — Optional SMTP fallback credentials.

### 3. Run Locally or on Render
- **Local**: `uvicorn app:app --host 127.0.0.1 --port 8000`
- **Render Build Command**: `pip install -r requirements.txt`
- **Render Start Command**: `uvicorn app:app --host 0.0.0.0 --port $PORT`
