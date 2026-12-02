import os
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, Dict, List, Optional

import httpx

from database import add_agent_log, get_db, utc_now_iso


def get_email_provider() -> str:
    if os.getenv("BREVO_API_KEY", "").strip():
        return "Brevo HTTPS"
    if os.getenv("RESEND_API_KEY", "").strip():
        return "Resend HTTPS"
    if os.getenv("SMTP_HOST", "").strip() and os.getenv("SMTP_USER", "").strip() and os.getenv("SMTP_PASS", "").strip():
        return "SMTP"
    return "Not configured"


def is_smtp_configured() -> bool:
    return get_email_provider() != "Not configured"


def _parse_dt(dt_str: str) -> Optional[datetime]:
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _send_via_brevo(to_email: str, subject: str, text_body: str, html_body: str) -> tuple[bool, str]:
    api_key = os.getenv("BREVO_API_KEY", "").strip()
    sender = os.getenv("EMAIL_FROM", "").strip() or os.getenv("SMTP_FROM", "").strip() or os.getenv("SMTP_USER", "").strip() or to_email
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={"api-key": api_key, "Content-Type": "application/json", "Accept": "application/json"},
                json={
                    "sender": {"name": "HackPulse Alerts", "email": sender},
                    "to": [{"email": to_email}],
                    "subject": subject,
                    "htmlContent": html_body,
                    "textContent": text_body,
                },
            )
            if 200 <= resp.status_code < 300:
                return True, "Email sent via Brevo HTTPS API."
            return False, f"Brevo API error ({resp.status_code}): {resp.text[:200]}"
    except Exception as exc:
        return False, f"Brevo request error: {exc}"


def _send_via_resend(to_email: str, subject: str, text_body: str, html_body: str) -> tuple[bool, str]:
    api_key = os.getenv("RESEND_API_KEY", "").strip()
    sender = os.getenv("RESEND_FROM", "").strip() or os.getenv("EMAIL_FROM", "").strip() or "onboarding@resend.dev"
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "from": f"HackPulse Alerts <{sender}>",
                    "to": [to_email],
                    "subject": subject,
                    "html": html_body,
                    "text": text_body,
                },
            )
            if 200 <= resp.status_code < 300:
                return True, "Email sent via Resend HTTPS API."
            return False, f"Resend API error ({resp.status_code}): {resp.text[:200]}"
    except Exception as exc:
        return False, f"Resend request error: {exc}"


def _send_email(to_email: str, subject: str, text_body: str, html_body: str) -> tuple[bool, str]:
    if os.getenv("BREVO_API_KEY", "").strip():
        return _send_via_brevo(to_email, subject, text_body, html_body)
    if os.getenv("RESEND_API_KEY", "").strip():
        return _send_via_resend(to_email, subject, text_body, html_body)

    host = os.getenv("SMTP_HOST", "").strip()
    port = int(os.getenv("SMTP_PORT", "587").strip() or "587")
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASS", "").strip()
    sender = os.getenv("SMTP_FROM", "").strip() or user

    if not (host and user and password):
        return False, "No email provider configured (set BREVO_API_KEY, RESEND_API_KEY, or SMTP_* in .env / Render)."

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"HackPulse Alerts <{sender}>"
    msg["To"] = to_email
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=15) as server:
                server.login(user, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=15) as server:
                server.starttls()
                server.login(user, password)
                server.send_message(msg)
        return True, "Email sent successfully."
    except Exception as exc:
        return False, f"SMTP error: {exc}"


def send_test_email(user: Dict[str, Any]) -> Dict[str, Any]:
    to_email = user["email"]
    subject = "HackPulse Test Alert — Deadline Notifications Active"
    text_body = (
        f"Hi {user['name']},\n\n"
        "Your HackPulse email deadline alerts are working! You will automatically receive reminders "
        "before your registered hackathons start (48h, 24h) and before their submission deadlines end (24h, 6h, 2h).\n\n"
        "— HackPulse AI Monitor"
    )
    html_body = (
        f"<div style='font-family:sans-serif;padding:20px;background:#FFF1E4;color:#2b1820;border-radius:14px;'>"
        f"<h2 style='color:#CB7087;margin-top:0;'>HackPulse Deadline Alerts Active</h2>"
        f"<p>Hi <strong>{user['name']}</strong>,</p>"
        f"<p>Your email alerts are configured! HackPulse will automatically notify you:</p>"
        f"<ul><li><strong>48h &amp; 24h</strong> before a hackathon starts</li>"
        f"<li><strong>24h, 6h &amp; 2h</strong> before a submission deadline ends</li></ul>"
        f"<p style='color:#7e5966;font-size:13px;'>— HackPulse AI Monitor</p></div>"
    )
    ok, detail = _send_email(to_email, subject, text_body, html_body)
    add_agent_log(
        f"Test deadline email to {to_email}: {'sent' if ok else detail}",
        level="success" if ok else "warning",
        category="monitor",
        user_id=user["id"],
    )
    return {"sent": ok, "email": to_email, "message": detail}


def check_and_send_deadline_emails(user_id: Optional[int] = None) -> Dict[str, Any]:
    """Check upcoming start/end deadlines and send one-time email alerts for each threshold."""
    if not is_smtp_configured():
        return {"checked": 0, "sent": 0, "smtp_configured": False}

    now = datetime.now()
    with get_db() as conn:
        if user_id is None:
            users = [dict(r) for r in conn.execute("SELECT id, email, name FROM users").fetchall()]
        else:
            users = [dict(r) for r in conn.execute("SELECT id, email, name FROM users WHERE id = ?", (user_id,)).fetchall()]

    sent_total = 0
    checked_total = 0

    for u in users:
        uid = u["id"]
        with get_db() as conn:
            hacks = [dict(r) for r in conn.execute("SELECT * FROM hackathons WHERE user_id = ?", (uid,)).fetchall()]
            sent_rows = conn.execute(
                "SELECT hackathon_id, alert_type FROM sent_notifications WHERE user_id = ?", (uid,)
            ).fetchall()
            already_sent = {(r["hackathon_id"], r["alert_type"]) for r in sent_rows}

        for h in hacks:
            checked_total += 1
            start_dt = _parse_dt(h["start_date"])
            end_dt = _parse_dt(h["end_date"])
            alerts_to_trigger: List[tuple[str, str, float]] = []

            if start_dt and start_dt > now:
                hrs_to_start = (start_dt - now).total_seconds() / 3600
                if hrs_to_start <= 24:
                    alerts_to_trigger.append(("start_24h", "starts in less than 24 hours", hrs_to_start))
                elif hrs_to_start <= 48:
                    alerts_to_trigger.append(("start_48h", "starts in less than 48 hours", hrs_to_start))

            if end_dt and end_dt > now:
                hrs_to_end = (end_dt - now).total_seconds() / 3600
                if hrs_to_end <= 2:
                    alerts_to_trigger.append(("end_2h", "submission deadline ends in ~2 hours!", hrs_to_end))
                elif hrs_to_end <= 6:
                    alerts_to_trigger.append(("end_6h", "submission deadline ends in less than 6 hours", hrs_to_end))
                elif hrs_to_end <= 24:
                    alerts_to_trigger.append(("end_24h", "submission deadline ends in less than 24 hours", hrs_to_end))

            for alert_type, desc, hrs in alerts_to_trigger:
                if (h["id"], alert_type) in already_sent:
                    continue
                hrs_fmt = f"{hrs:.1f}h"
                subject = f"[HackPulse Alert] {h['title']} — {desc}"
                text_body = (
                    f"Hi {u['name'] or u['email']},\n\n"
                    f"Reminder: '{h['title']}' {desc} (~{hrs_fmt} remaining).\n"
                    f"Location: {h.get('location') or 'Online'}\n"
                    f"Start: {h['start_date']}\n"
                    f"Deadline End: {h['end_date']}\n"
                    f"Link: {h.get('url') or 'Check your HackPulse dashboard'}\n\n"
                    "— HackPulse AI Monitor"
                )
                html_body = (
                    f"<div style='font-family:sans-serif;padding:20px;background:#FFF1E4;color:#2b1820;border-radius:14px;'>"
                    f"<h2 style='color:#CB7087;margin-top:0;'>Hackathon Deadline Alert</h2>"
                    f"<p>Hi <strong>{u['name'] or u['email']}</strong>,</p>"
                    f"<p><strong>{h['title']}</strong> {desc} (<strong>{hrs_fmt}</strong> remaining).</p>"
                    f"<p><strong>Start:</strong> {h['start_date']}<br>"
                    f"<strong>Deadline End:</strong> {h['end_date']}<br>"
                    f"<strong>Location:</strong> {h.get('location') or 'Online'}</p>"
                    f"<p style='color:#7e5966;font-size:13px;'>— HackPulse AI Monitor</p></div>"
                )
                ok, _ = _send_email(u["email"], subject, text_body, html_body)
                if ok:
                    with get_db() as conn:
                        conn.execute(
                            "INSERT INTO sent_notifications (user_id, hackathon_id, alert_type, sent_at) VALUES (?, ?, ?, ?)",
                            (uid, h["id"], alert_type, utc_now_iso()),
                        )
                    already_sent.add((h["id"], alert_type))
                    sent_total += 1
                    add_agent_log(
                        f"Sent email alert ({alert_type}) to {u['email']} for '{h['title']}'.",
                        level="success",
                        category="monitor",
                        user_id=uid,
                    )

    return {"checked": checked_total, "sent": sent_total, "smtp_configured": True}


def _ics_escape(text: str) -> str:
    return (
        str(text or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def _format_ics_dt(dt_str: str) -> str:
    dt = _parse_dt(dt_str) or datetime.now()
    return dt.strftime("%Y%m%dT%H%M%S")


def build_ics_calendar(hackathon: Dict[str, Any]) -> str:
    """Generate an RFC 5545 .ics calendar file with 24h and 2h deadline alarms."""
    uid = f"hackpulse-{hackathon['id']}@hackpulse.app"
    now_utc = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dt_start = _format_ics_dt(hackathon["start_date"])
    dt_end = _format_ics_dt(hackathon["end_date"])
    summary = _ics_escape(hackathon["title"])
    desc = _ics_escape(hackathon.get("description") or f"Hackathon by {hackathon.get('organizer', '')}")
    loc = _ics_escape(hackathon.get("location") or "Online")
    url = hackathon.get("url") or ""

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//HackPulse//Hackathon Planner//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{now_utc}",
        f"DTSTART:{dt_start}",
        f"DTEND:{dt_end}",
        f"SUMMARY:{summary}",
        f"DESCRIPTION:{desc}",
        f"LOCATION:{loc}",
    ]
    if url:
        lines.append(f"URL:{url}")
    # Alarm 24 hours before start
    lines.extend([
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{summary} starts in 24 hours!",
        "TRIGGER:-PT24H",
        "END:VALARM",
        # Alarm 2 hours before start
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{summary} starts in 2 hours!",
        "TRIGGER:-PT2H",
        "END:VALARM",
        "END:VEVENT",
        # Separate Deadline End Reminder Event (30-min block at end_date with 24h & 2h alarms)
        "BEGIN:VEVENT",
        f"UID:{uid}-deadline",
        f"DTSTAMP:{now_utc}",
        f"DTSTART:{_format_ics_dt(((_parse_dt(hackathon['end_date']) or datetime.now()) - timedelta(minutes=30)).isoformat())}",
        f"DTEND:{dt_end}",
        f"SUMMARY:[DEADLINE] {summary} Submission Due",
        f"DESCRIPTION:Final submission deadline for {summary}.",
        f"LOCATION:{loc}",
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        f"DESCRIPTION:Submission deadline for {summary} is in 24 hours!",
        "TRIGGER:-PT24H",
        "END:VALARM",
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        f"DESCRIPTION:Submission deadline for {summary} is in 2 hours!",
        "TRIGGER:-PT2H",
        "END:VALARM",
        "END:VEVENT",
        "END:VCALENDAR",
    ])
    return "\r\n".join(lines) + "\r\n"
