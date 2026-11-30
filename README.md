# HackPulse — AI Hackathon Planner & Live Countdown Assistant

**HackPulse** is a personal hackathon management, discovery, and AI planning web application built with **Python (FastAPI + SQLite + APScheduler)** and a **Spatial Liquid Glassmorphism** frontend (**HTML, CSS, Vanilla JavaScript**).

It tracks all your registered hackathons with continuous 1-second live countdown timers, scans daily for upcoming hackathons matching your interests, and integrates an AI Monitor & Schedule Planner agent to detect date conflicts, flag urgent deadlines, and generate step-by-step execution plans.

---

## Key Features

### 1. Live Running Countdown Timers & Card Dashboard
- **Master Next-Hackathon Timer**: Displays a continuous 1-second ticking countdown (`DAYS : HRS : MIN : SEC`) for your closest upcoming or currently live hackathon.
- **Registered Hackathon Cards**: Every registered hackathon is rendered as an interactive Liquid Glassmorphism card showing its live status (`UPCOMING`, `LIVE NOW`, `ENDED`), organizer, location, date range, tags, schedule completion progress bar, and individual live countdown timer.
- **Click-to-View Detail Modal**: Clicking any card opens a frosted-glass modal with full event details, external event link, live timer, manual milestone creation, interactive task checkboxes, and one-click AI schedule generation.

### 2. Daily Hackathon Discovery Engine
- **Automated Daily Background Scan**: Powered by `APScheduler`, scans every 24 hours (plus an on-demand **Scan Now** button) for upcoming hackathons.
- **Interest-Based Filtering**: Manage custom interest keywords (e.g., `AI`, `Web`, `Python`, `Cloud`, `Open Source`) to filter discovered events.
- **Live + Fallback Sources**: Fetches upcoming public hackathons from the Devpost API (`https://devpost.com/api/hackathons`) with a curated future-dated fallback catalog, deduplicating against already-registered events.
- **One-Click Registration**: Promote any discovered hackathon directly into **My Hackathons** with an active live timer.

### 3. AI Agent Monitor & Schedule Planner
- **Site & Schedule Monitoring**:
  - Runs periodic health checks (every 6 hours and on-demand) to detect **overlapping hackathon dates** (schedule conflicts), **urgent deadlines** (< 48 hours), and **unplanned hackathons**.
  - Records all system, discovery, conflict, and planner events in a live **Agent Activity Log**.
- **AI Schedule Generator**:
  - Generates a 6-phase preparation and execution timeline (*Pre-Hackathon Prep*, *Ideation & Scope Lock*, *Core MVP Build*, *Frontend Integration*, *Demo & Pitch Prep*, and *Final Submission Buffer*) tailored to each hackathon's duration and tags.
  - Supports **Google Gemini** (`gemini-2.5-flash`) when `GEMINI_API_KEY` is set, with an automatic deterministic local planner fallback so all features work out-of-the-box.
- **Interactive AI Planner Q&A**: Ask the agent about schedule conflicts, upcoming priorities, or prep advice in the **AI Monitor** tab.

### 4. Spatial Liquid Glassmorphism UI & Background Video Controls
- **Liquid Glassmorphism Theme**: Multi-layered `backdrop-filter: blur(24px) saturate(180%)` cards with specular inner highlights, dual-tone light/dark glass contrast, SVG circular progress rings, and black circular analytics badges.
- **Apple System Typography**: Uses `-apple-system, BlinkMacSystemFont, "SF Pro Text", "SF Pro Display", system-ui, sans-serif` with `tabular-nums` on timers.
- **Dashboard-Only Background Videos**: Includes two local looping background videos (`hackpulse-1.mp4` and `hackpulse-2.mp4`) visible behind the cards only on the main **Dashboard** view, with bottom pill controls to:
  - **Switch Video** (`Video 1/2` ↔ `Video 2/2`)
  - **Adjust Blur** (`Blur: Off` → `Soft` → `Med` → `High`)
  - Preferences persist in `localStorage`.

---

## Architecture & Tech Stack

| Layer | Technology |
| --- | --- |
| **Backend API** | Python 3.12, FastAPI, Uvicorn, Pydantic |
| **Database** | SQLite (`hackathon_planner.db`) |
| **Scheduler** | APScheduler (`BackgroundScheduler`) |
| **HTTP Client** | `httpx` (Devpost API & Gemini REST API) |
| **Frontend** | Semantic HTML5 (`<dialog>` modals), Modern CSS3 (Grid, Flexbox, Liquid Glassmorphism), Vanilla JS |

---

## Project Structure

```text
hackathon-planner/
├── app.py                  # FastAPI server, REST endpoints, APScheduler lifecycle
├── database.py             # SQLite schema, connection helper, initial seed data
├── discovery.py            # Daily hackathon discovery & interest matching engine
├── ai_agent.py             # AI site monitor, conflict detector, and schedule planner
├── requirements.txt        # Python dependencies
├── .gitignore
└── static/
    ├── index.html          # Main spatial dashboard & native <dialog> modals
    ├── styles.css          # Liquid Glassmorphism theme, Apple fonts, responsive layout
    ├── app.js              # Live 1s timers, card rendering, discovery & AI UI logic
    ├── hackpulse-1.mp4     # Dashboard background video 1
    ├── hackpulse-2.mp4     # Dashboard background video 2
    └── bg-motion.mp4       # Generated monochrome wave motion fallback video
```

---

## Database Schema

`database.py` initializes five SQLite tables:
1. `hackathons` — Registered hackathons (`title`, `organizer`, `description`, `url`, `location`, `tags`, `start_date`, `end_date`, `registration_deadline`, `notes`, `status`, `created_at`).
2. `schedules` — Milestones per hackathon (`hackathon_id`, `title`, `description`, `start_time`, `end_time`, `completed`, `ai_generated`).
3. `discovered_hackathons` — Daily-discovered events (`external_id`, `title`, `organizer`, `url`, `tags`, `start_date`, `end_date`, `source`, `matched_interests`, `is_dismissed`, `is_registered`).
4. `interests` — User interest keywords for filtering discovery scans.
5. `agent_logs` — Timestamped logs from the AI Monitor, Discovery Engine, and Schedule Planner.

---

## API Reference

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/` | Serve the web dashboard |
| `GET` | `/api/hackathons` | List all registered hackathons with their schedule milestones |
| `POST` | `/api/hackathons` | Register a new hackathon |
| `PATCH` | `/api/hackathons/{id}` | Update a registered hackathon |
| `DELETE` | `/api/hackathons/{id}` | Delete a registered hackathon |
| `POST` | `/api/hackathons/{id}/schedules` | Add a custom schedule milestone |
| `PATCH` | `/api/schedules/{id}` | Toggle milestone completion state |
| `DELETE` | `/api/schedules/{id}` | Delete a schedule milestone |
| `GET` | `/api/discovery` | List active discovered hackathons |
| `POST` | `/api/discovery/scan` | Manually trigger the daily discovery scan |
| `POST` | `/api/discovery/{id}/register` | Register a discovered hackathon onto the dashboard |
| `POST` | `/api/discovery/{id}/dismiss` | Dismiss a discovered hackathon |
| `GET` / `POST` / `DELETE` | `/api/interests` | Manage discovery interest keywords |
| `GET` | `/api/agent/monitor` | Get live site health, conflicts, urgent deadlines, and logs |
| `POST` | `/api/agent/plan/{id}` | Generate an AI schedule plan for a hackathon |
| `POST` | `/api/agent/ask` | Ask the AI Monitor & Planner agent a question |

---

## Getting Started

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

### 2. Optional: Enable Gemini AI Planning
By default, HackPulse uses a built-in deterministic planner and local monitor. To enable Google Gemini (`gemini-2.5-flash`) for schedule generation and Q&A, set `GEMINI_API_KEY`:

```powershell
# Windows PowerShell
$env:GEMINI_API_KEY="your-api-key-here"
```

### 3. Run the Server
```bash
uvicorn app:app --host 127.0.0.1 --port 8000
```
Open **http://127.0.0.1:8000** in your browser.
