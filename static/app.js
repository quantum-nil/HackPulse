const state = {
  hackathons: [],
  discovered: [],
  interests: [],
  monitor: null,
  activeHackathonId: null,
};

const pad2 = (n) => String(Math.max(0, Math.floor(n))).padStart(2, "0");

function formatBreakdown(ms) {
  if (ms <= 0) return { d: "00", h: "00", m: "00", s: "00", totalMs: 0 };
  const totalSec = Math.floor(ms / 1000);
  const d = Math.floor(totalSec / 86400);
  const h = Math.floor((totalSec % 86400) / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  return { d: pad2(d), h: pad2(h), m: pad2(m), s: pad2(s), totalMs: ms };
}

function getHackathonTiming(h) {
  const now = Date.now();
  const start = new Date(h.start_date).getTime();
  const end = new Date(h.end_date).getTime();

  if (now < start) {
    return { phase: "UPCOMING", label: "Starts in", targetMs: start - now, badgeClass: "" };
  }
  if (now >= start && now <= end) {
    return { phase: "LIVE NOW", label: "Ends in", targetMs: end - now, badgeClass: "live" };
  }
  return { phase: "ENDED", label: "Completed", targetMs: 0, badgeClass: "ended" };
}

function formatDateRange(startIso, endIso) {
  const opts = { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" };
  const s = new Date(startIso).toLocaleString(undefined, opts);
  const e = new Date(endIso).toLocaleString(undefined, opts);
  return `${s} → ${e}`;
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (res.status === 401) {
    window.location.href = "/auth";
    throw new Error("Authentication required");
  }
  if (!res.ok) {
    const err = await res.text();
    throw new Error(err || `HTTP ${res.status}`);
  }
  return res.json();
}

// --- Render Functions ---
function renderHackathons() {
  const grid = document.getElementById("hackathons-grid");
  const empty = document.getElementById("hackathons-empty");
  grid.innerHTML = "";

  if (!state.hackathons.length) {
    empty.classList.remove("hidden");
    return;
  }
  empty.classList.add("hidden");

  for (const h of state.hackathons) {
    const timing = getHackathonTiming(h);
    const totalMs = (h.schedules || []).length;
    const doneMs = (h.schedules || []).filter((s) => s.completed).length;
    const pct = totalMs ? Math.round((doneMs / totalMs) * 100) : 0;

    const card = document.createElement("article");
    card.className = "hack-card";
    card.tabIndex = 0;
    card.dataset.id = h.id;

    const tagsHtml = (h.tags || [])
      .slice(0, 4)
      .map((t) => `<span class="chip">${escapeHtml(t)}</span>`)
      .join("");

    card.innerHTML = `
      <div class="card-top">
        <span class="status-badge ${timing.badgeClass}" data-badge-id="${h.id}">${timing.phase}</span>
        <span class="muted">${escapeHtml(h.location || "Online")}</span>
      </div>
      <div>
        <h3 class="card-title">${escapeHtml(h.title)}</h3>
        <p class="card-org">${escapeHtml(h.organizer || "Community Event")}</p>
      </div>
      <div class="muted">${formatDateRange(h.start_date, h.end_date)}</div>
      <div class="card-timer">
        <span class="muted" data-timer-label="${h.id}">${timing.label}</span>
        <span class="mono-timer" data-timer-id="${h.id}">--d : --h : --m : --s</span>
      </div>
      <div class="chips-row">${tagsHtml}</div>
      <div class="progress-wrap">
        <div class="card-top">
          <span class="muted">Schedule Plan</span>
          <span class="muted">${doneMs}/${totalMs} tasks</span>
        </div>
        <div class="progress-bar"><div class="progress-fill" style="width:${pct}%"></div></div>
      </div>
    `;

    card.addEventListener("click", () => openDetailModal(h.id));
    card.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        openDetailModal(h.id);
      }
    });
    grid.appendChild(card);
  }
  tickTimers();
}

function renderDiscovery() {
  const grid = document.getElementById("discovery-grid");
  const empty = document.getElementById("discovery-empty");
  document.getElementById("badge-discovered").textContent = state.discovered.length;
  grid.innerHTML = "";

  if (!state.discovered.length) {
    empty.classList.remove("hidden");
    return;
  }
  empty.classList.add("hidden");

  for (const d of state.discovered) {
    const card = document.createElement("article");
    card.className = "hack-card discovery-card";
    const matchedHtml = (d.matched_interests || [])
      .map((t) => `<span class="chip">★ ${escapeHtml(t)}</span>`)
      .join("");
    const tagsHtml = (d.tags || [])
      .slice(0, 3)
      .map((t) => `<span class="chip">${escapeHtml(t)}</span>`)
      .join("");

    card.innerHTML = `
      <div class="card-top">
        <span class="status-badge">${escapeHtml(d.source || "Discovery")}</span>
        <span class="muted">${escapeHtml(d.location || "Online")}</span>
      </div>
      <div>
        <h3 class="card-title">${escapeHtml(d.title)}</h3>
        <p class="card-org">${escapeHtml(d.organizer || "")}</p>
      </div>
      <div class="muted">${formatDateRange(d.start_date, d.end_date)}</div>
      <p class="muted">${escapeHtml((d.description || "").replace(/<[^>]+>/g, ""))}</p>
      <div class="chips-row">${matchedHtml}${tagsHtml}</div>
      <div class="detail-actions-row">
        <button type="button" class="btn btn-primary" data-reg="${d.id}">Register &amp; Track</button>
        <button type="button" class="btn btn-ghost" data-dismiss="${d.id}">Dismiss</button>
      </div>
    `;

    card.querySelector(`[data-reg="${d.id}"]`).addEventListener("click", async () => {
      await api(`/api/discovery/${d.id}/register`, { method: "POST" });
      await refreshAll();
    });
    card.querySelector(`[data-dismiss="${d.id}"]`).addEventListener("click", async () => {
      await api(`/api/discovery/${d.id}/dismiss`, { method: "POST" });
      await refreshAll();
    });
    grid.appendChild(card);
  }
}

function renderInterests() {
  const row = document.getElementById("interests-chips");
  row.innerHTML = "";
  for (const item of state.interests) {
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.innerHTML = `${escapeHtml(item.keyword)} <button type="button" aria-label="Remove ${escapeHtml(item.keyword)}">&times;</button>`;
    chip.querySelector("button").addEventListener("click", async () => {
      await api(`/api/interests/${item.id}`, { method: "DELETE" });
      await loadInterests();
    });
    row.appendChild(chip);
  }
}

function renderMonitor() {
  const m = state.monitor;
  if (!m) return;

  // Topbar status pill
  const pill = document.getElementById("agent-status-pill");
  const pillText = document.getElementById("agent-status-text");
  pill.className = `status-pill status-${m.status}`;
  const labelMap = { healthy: "Healthy", attention: "Attention Needed", warning: "Conflict Warning" };
  pillText.textContent = `AI Monitor: ${labelMap[m.status] || m.status}`;

  // KPIs
  document.getElementById("kpi-registered").textContent = m.stats.registered_count;
  document.getElementById("kpi-milestones").textContent = `${m.stats.completed_milestones}/${m.stats.total_milestones}`;
  document.getElementById("kpi-discovered").textContent = m.stats.discovered_count;
  document.getElementById("kpi-conflicts").textContent = m.conflicts.length;

  // Update SVG Circular Progress Rings (circumference = 2 * pi * 32 ≈ 201)
  const msPct = m.stats.total_milestones
    ? Math.round((m.stats.completed_milestones / m.stats.total_milestones) * 100)
    : 0;
  const plannedCount = Math.max(0, m.stats.registered_count - m.unplanned_hackathons.length);
  const planPct = m.stats.registered_count
    ? Math.round((plannedCount / m.stats.registered_count) * 100)
    : 0;
  const setRing = (id, pctId, pct) => {
    const circle = document.getElementById(id);
    const label = document.getElementById(pctId);
    if (circle) circle.style.strokeDashoffset = 201 - (201 * pct) / 100;
    if (label) label.textContent = `${pct}%`;
  };
  setRing("ring-milestones", "ring-milestones-pct", msPct);
  setRing("ring-planned", "ring-planned-pct", planPct);

  const nextScanEl = document.getElementById("next-scan-info");
  nextScanEl.textContent = m.next_discovery_run
    ? `Next daily discovery scan: ${new Date(m.next_discovery_run).toLocaleString()}`
    : "Daily discovery scheduler active.";

  const alertsEl = document.getElementById("monitor-alerts");
  alertsEl.innerHTML = "";
  const alerts = [
    ...m.conflicts.map((c) => ({ cls: "alert", msg: c.message })),
    ...m.urgent_deadlines.map((u) => ({ cls: "warning", msg: u.message })),
    ...m.unplanned_hackathons.map((u) => ({ cls: "", msg: `'${u.title}' has no schedule plan yet. Click its card to generate one.` })),
  ];
  if (!alerts.length) {
    alertsEl.innerHTML = `<div class="alert-item">No conflicts or urgent warnings. All registered hackathons are on track.</div>`;
  } else {
    for (const a of alerts) {
      const div = document.createElement("div");
      div.className = `alert-item ${a.cls}`;
      div.textContent = a.msg;
      alertsEl.appendChild(div);
    }
  }

  const logsEl = document.getElementById("agent-logs");
  logsEl.innerHTML = "";
  for (const log of m.logs || []) {
    const div = document.createElement("div");
    div.className = `log-item ${log.level}`;
    div.innerHTML = `${escapeHtml(log.message)}<span class="log-time">${new Date(log.created_at).toLocaleString()} • ${escapeHtml(log.category)}</span>`;
    logsEl.appendChild(div);
  }
}

// --- Continuous 1-Second Live Timers ---
function tickTimers() {
  // 1. Update each registered hackathon card timer
  for (const h of state.hackathons) {
    const timing = getHackathonTiming(h);
    const b = formatBreakdown(timing.targetMs);
    const timerEl = document.querySelector(`[data-timer-id="${h.id}"]`);
    const labelEl = document.querySelector(`[data-timer-label="${h.id}"]`);
    const badgeEl = document.querySelector(`[data-badge-id="${h.id}"]`);
    if (timerEl) {
      timerEl.textContent = timing.targetMs > 0 ? `${b.d}d : ${b.h}h : ${b.m}m : ${b.s}s` : "00d : 00h : 00m : 00s";
    }
    if (labelEl) labelEl.textContent = timing.label;
    if (badgeEl) {
      badgeEl.textContent = timing.phase;
      badgeEl.className = `status-badge ${timing.badgeClass}`;
    }
  }

  // 2. Update Master Next Hackathon Timer
  const upcoming = state.hackathons
    .map((h) => ({ h, timing: getHackathonTiming(h) }))
    .filter((x) => x.timing.targetMs > 0)
    .sort((a, b) => a.timing.targetMs - b.timing.targetMs);

  const masterTitle = document.getElementById("master-timer-title");
  const clock = document.getElementById("master-timer-clock");
  if (upcoming.length) {
    const next = upcoming[0];
    const b = formatBreakdown(next.timing.targetMs);
    masterTitle.textContent = `${next.h.title} (${next.timing.label.toLowerCase()})`;
    clock.querySelector('[data-unit="d"]').textContent = b.d;
    clock.querySelector('[data-unit="h"]').textContent = b.h;
    clock.querySelector('[data-unit="m"]').textContent = b.m;
    clock.querySelector('[data-unit="s"]').textContent = b.s;
  } else {
    masterTitle.textContent = "No active or upcoming hackathons";
    ["d", "h", "m", "s"].forEach((u) => (clock.querySelector(`[data-unit="${u}"]`).textContent = "00"));
  }

  // 3. Update Open Detail Modal Timer
  if (state.activeHackathonId !== null) {
    const active = state.hackathons.find((x) => x.id === state.activeHackathonId);
    if (active) {
      const t = getHackathonTiming(active);
      const b = formatBreakdown(t.targetMs);
      document.getElementById("detail-countdown").textContent =
        t.targetMs > 0 ? `${b.d}d : ${b.h}h : ${b.m}m : ${b.s}s` : "00d : 00h : 00m : 00s";
    }
  }
}

// --- Detail Modal ---
function openDetailModal(hackathonId) {
  const h = state.hackathons.find((x) => x.id === hackathonId);
  if (!h) return;
  state.activeHackathonId = hackathonId;

  const timing = getHackathonTiming(h);
  const badge = document.getElementById("detail-status-badge");
  badge.textContent = timing.phase;
  badge.className = `status-badge ${timing.badgeClass}`;

  document.getElementById("detail-title").textContent = h.title;
  document.getElementById("detail-meta").textContent = `${h.organizer || "Community"} • ${h.location || "Online"} • ${formatDateRange(h.start_date, h.end_date)}`;
  document.getElementById("detail-description").textContent = h.description || "No description provided.";

  const urlBtn = document.getElementById("detail-url");
  if (h.url) {
    urlBtn.href = h.url;
    urlBtn.classList.remove("hidden");
  } else {
    urlBtn.classList.add("hidden");
  }

  // Calendar Export (.ics + Google Calendar)
  const icsLink = document.getElementById("detail-ics-link");
  if (icsLink) icsLink.href = `/api/hackathons/${h.id}/calendar.ics`;

  const gcalLink = document.getElementById("detail-gcal-link");
  if (gcalLink) {
    const toGcalDt = (iso) => new Date(iso).toISOString().replace(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z");
    const params = new URLSearchParams({
      action: "TEMPLATE",
      text: h.title,
      dates: `${toGcalDt(h.start_date)}/${toGcalDt(h.end_date)}`,
      details: h.description || `Hackathon by ${h.organizer || "Community"}`,
      location: h.location || "Online",
    });
    gcalLink.href = `https://calendar.google.com/calendar/render?${params.toString()}`;
  }

  const tagsEl = document.getElementById("detail-tags");
  tagsEl.innerHTML = (h.tags || []).map((t) => `<span class="chip">${escapeHtml(t)}</span>`).join("");

  renderDetailSchedules(h);
  tickTimers();
  document.getElementById("detail-dialog").showModal();
}

function renderDetailSchedules(h) {
  const list = document.getElementById("detail-schedule-list");
  list.innerHTML = "";
  const items = h.schedules || [];
  if (!items.length) {
    list.innerHTML = `<li class="empty-state">No schedule milestones yet. Click "AI Generate Schedule" above!</li>`;
    return;
  }
  for (const s of items) {
    const li = document.createElement("li");
    li.className = `schedule-item ${s.completed ? "done" : ""}`;
    li.innerHTML = `
      <div class="schedule-left">
        <input type="checkbox" ${s.completed ? "checked" : ""} aria-label="Mark ${escapeHtml(s.title)} complete" />
        <div>
          <strong class="ms-title-text">${escapeHtml(s.title)}</strong>
          ${s.ai_generated ? '<span class="chip">AI Plan</span>' : ""}
          <p class="muted">${escapeHtml(s.description || "")}</p>
          <span class="log-time">${formatDateRange(s.start_time, s.end_time)}</span>
        </div>
      </div>
      <button type="button" class="icon-btn" aria-label="Delete milestone">&times;</button>
    `;

    li.querySelector('input[type="checkbox"]').addEventListener("change", async (e) => {
      await api(`/api/schedules/${s.id}`, {
        method: "PATCH",
        body: JSON.stringify({ completed: e.target.checked }),
      });
      await refreshAll(true);
    });
    li.querySelector("button").addEventListener("click", async () => {
      await api(`/api/schedules/${s.id}`, { method: "DELETE" });
      await refreshAll(true);
    });
    list.appendChild(li);
  }
}

// --- Data Loaders ---
async function loadHackathons() {
  state.hackathons = await api("/api/hackathons");
  renderHackathons();
  if (state.activeHackathonId !== null) {
    const active = state.hackathons.find((x) => x.id === state.activeHackathonId);
    if (active) renderDetailSchedules(active);
  }
}

async function loadDiscovery() {
  state.discovered = await api("/api/discovery");
  renderDiscovery();
}

async function loadInterests() {
  state.interests = await api("/api/interests");
  renderInterests();
}

async function loadMonitor() {
  state.monitor = await api("/api/agent/monitor");
  renderMonitor();
  try {
    const notif = await api("/api/notifications/status");
    const statusEl = document.getElementById("email-alert-status");
    if (statusEl) {
      statusEl.textContent = notif.smtp_configured
        ? `Active — automatic reminders will be emailed to ${notif.user_email} (48h/24h before start & 24h/6h/2h before deadline).`
        : `SMTP not configured yet for ${notif.user_email}. Add SMTP_USER & SMTP_PASS in .env / Render to enable automatic emails.`;
    }
  } catch {}
}

async function refreshAll(keepModal = false) {
  await Promise.all([loadHackathons(), loadDiscovery(), loadInterests(), loadMonitor()]);
  if (!keepModal) state.activeHackathonId = null;
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// --- Event Listeners & Init ---
document.addEventListener("DOMContentLoaded", () => {
  // Fallback for browsers without <dialog closedby="any">
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const outside = (e, dialog) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    for (const dialog of document.querySelectorAll('dialog[closedby="any"]')) {
      let pressedOutside = false;
      dialog.addEventListener("pointerdown", (e) => { pressedOutside = outside(e, dialog); });
      dialog.addEventListener("pointerup", (e) => {
        if (pressedOutside && outside(e, dialog)) dialog.close();
      });
    }
  }

  const detailDialog = document.getElementById("detail-dialog");
  detailDialog.addEventListener("close", () => {
    detailDialog.returnValue = "";
    state.activeHackathonId = null;
  });

  const addDialog = document.getElementById("add-dialog");
  addDialog.addEventListener("close", () => {
    addDialog.returnValue = "";
  });

  // Tabs (Bottom Pill Nav + Left Vertical Dock)
  const switchTab = (tabName) => {
    document.querySelectorAll(".pill-tab").forEach((b) => {
      const active = b.dataset.tab === tabName;
      b.classList.toggle("active", active);
      b.setAttribute("aria-selected", String(active));
    });
    document.querySelectorAll(".dock-icon[data-tab-trigger]").forEach((d) => {
      d.classList.toggle("active", d.dataset.tabTrigger === tabName);
    });
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.add("hidden"));
    document.getElementById(`tab-${tabName}`).classList.remove("hidden");

    const bgVideo = document.getElementById("dashboard-bg-video");
    const bgControls = document.getElementById("bg-video-controls");
    const isMainDashboard = tabName === "registered";
    if (bgControls) bgControls.classList.toggle("hidden", !isMainDashboard);
    if (bgVideo) {
      bgVideo.classList.toggle("hidden-video", !isMainDashboard);
      if (isMainDashboard) {
        bgVideo.play().catch(() => {});
      } else {
        bgVideo.pause();
      }
    }
  };

  document.querySelectorAll(".pill-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  document.querySelectorAll(".dock-icon[data-tab-trigger]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tabTrigger));
  });
  document.getElementById("dock-scan-btn")?.addEventListener("click", async () => {
    await api("/api/discovery/scan", { method: "POST" });
    await refreshAll();
    switchTab("discovery");
  });

  // Add Hackathon Modal
  document.getElementById("btn-open-add").addEventListener("click", () => addDialog.showModal());
  document.getElementById("btn-cancel-add").addEventListener("click", () => addDialog.close());
  document.getElementById("add-hackathon-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const tags = String(fd.get("tags") || "")
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean);
    await api("/api/hackathons", {
      method: "POST",
      body: JSON.stringify({
        title: fd.get("title"),
        organizer: fd.get("organizer"),
        location: fd.get("location"),
        start_date: fd.get("start_date"),
        end_date: fd.get("end_date"),
        url: fd.get("url"),
        tags,
        description: fd.get("description"),
      }),
    });
    e.target.reset();
    addDialog.close();
    await refreshAll();
  });

  // Detail Modal Actions
  document.getElementById("btn-delete-hackathon").addEventListener("click", async () => {
    if (state.activeHackathonId === null) return;
    await api(`/api/hackathons/${state.activeHackathonId}`, { method: "DELETE" });
    detailDialog.close();
    await refreshAll();
  });

  document.getElementById("btn-ai-plan").addEventListener("click", async () => {
    if (state.activeHackathonId === null) return;
    const btn = document.getElementById("btn-ai-plan");
    btn.disabled = true;
    btn.textContent = "Generating...";
    try {
      const prompt = document.getElementById("ai-plan-prompt").value.trim();
      await api(`/api/agent/plan/${state.activeHackathonId}`, {
        method: "POST",
        body: JSON.stringify({ prompt }),
      });
      await refreshAll(true);
    } finally {
      btn.disabled = false;
      btn.textContent = "AI Generate Schedule";
    }
  });

  document.getElementById("manual-milestone-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (state.activeHackathonId === null) return;
    await api(`/api/hackathons/${state.activeHackathonId}/schedules`, {
      method: "POST",
      body: JSON.stringify({
        title: document.getElementById("ms-title").value,
        start_time: document.getElementById("ms-start").value,
        end_time: document.getElementById("ms-end").value,
      }),
    });
    e.target.reset();
    await refreshAll(true);
  });

  // Discovery Scan & Interests
  document.getElementById("btn-scan-now").addEventListener("click", async () => {
    const btn = document.getElementById("btn-scan-now");
    btn.disabled = true;
    btn.textContent = "Scanning...";
    try {
      await api("/api/discovery/scan", { method: "POST" });
      await refreshAll();
    } finally {
      btn.disabled = false;
      btn.textContent = "Scan Daily Feed";
    }
  });

  document.getElementById("interest-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("interest-input");
    await api("/api/interests", {
      method: "POST",
      body: JSON.stringify({ keyword: input.value.trim() }),
    });
    input.value = "";
    await loadInterests();
  });

  // AI Monitor & Ask
  document.getElementById("btn-refresh-monitor").addEventListener("click", loadMonitor);
  document.getElementById("btn-test-email")?.addEventListener("click", async () => {
    const statusEl = document.getElementById("email-alert-status");
    const res = await api("/api/notifications/test", { method: "POST" });
    if (statusEl) statusEl.textContent = res.message;
    await loadMonitor();
  });
  document.getElementById("btn-check-alerts")?.addEventListener("click", async () => {
    const statusEl = document.getElementById("email-alert-status");
    const res = await api("/api/notifications/check", { method: "POST" });
    if (statusEl) {
      statusEl.textContent = res.smtp_configured
        ? `Checked ${res.checked} hackathon(s) — sent ${res.sent} new deadline alert(s).`
        : "SMTP not configured yet. Add SMTP_USER & SMTP_PASS in .env / Render.";
    }
    await loadMonitor();
  });
  document.getElementById("agent-ask-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("agent-ask-input");
    const box = document.getElementById("agent-reply-box");
    box.classList.remove("hidden");
    box.textContent = "AI Agent is analyzing your hackathons...";
    const res = await api("/api/agent/ask", {
      method: "POST",
      body: JSON.stringify({ message: input.value.trim() }),
    });
    box.textContent = `[${res.engine}]\n${res.reply}`;
    input.value = "";
    await loadMonitor();
  });

  // Background Video Switcher & Blur Controls (Dashboard only)
  const bgVideos = [
    { src: "/static/hackpulse-1.mp4", label: "Video 1/2" },
    { src: "/static/hackpulse-2.mp4", label: "Video 2/2" },
  ];
  const blurLevels = [
    { px: "0px", label: "Blur: Off" },
    { px: "6px", label: "Blur: Soft" },
    { px: "14px", label: "Blur: Med" },
    { px: "24px", label: "Blur: High" },
  ];

  let videoIdx = Number(localStorage.getItem("hp_video_idx") || 0) % bgVideos.length;
  let blurIdx = Number(localStorage.getItem("hp_blur_idx") || 1) % blurLevels.length;

  const applyVideoPrefs = () => {
    const videoEl = document.getElementById("dashboard-bg-video");
    const btnVideo = document.getElementById("btn-toggle-video");
    const btnBlur = document.getElementById("btn-toggle-blur");
    const chosen = bgVideos[videoIdx];
    const chosenBlur = blurLevels[blurIdx];

    if (videoEl) {
      const sourceEl = videoEl.querySelector("source");
      if (sourceEl && !sourceEl.getAttribute("src").endsWith(chosen.src)) {
        sourceEl.setAttribute("src", chosen.src);
        videoEl.load();
        videoEl.play().catch(() => {});
      }
      videoEl.style.setProperty("--video-blur", chosenBlur.px);
    }
    if (btnVideo) btnVideo.textContent = chosen.label;
    if (btnBlur) btnBlur.textContent = chosenBlur.label;
  };

  document.getElementById("btn-toggle-video")?.addEventListener("click", () => {
    videoIdx = (videoIdx + 1) % bgVideos.length;
    localStorage.setItem("hp_video_idx", String(videoIdx));
    applyVideoPrefs();
  });

  document.getElementById("btn-toggle-blur")?.addEventListener("click", () => {
    blurIdx = (blurIdx + 1) % blurLevels.length;
    localStorage.setItem("hp_blur_idx", String(blurIdx));
    applyVideoPrefs();
  });

  applyVideoPrefs();

  // Load current user & wire Logout
  api("/api/auth/me")
    .then((user) => {
      const pill = document.getElementById("user-name-pill");
      if (pill && user?.name) pill.textContent = user.name;
      localStorage.setItem("hp_has_signed_in", "1");
    })
    .catch(() => {});

  document.getElementById("btn-logout")?.addEventListener("click", async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    window.location.href = "/auth";
  });

  refreshAll();
  setInterval(tickTimers, 1000);
  setInterval(loadMonitor, 30000);
});
