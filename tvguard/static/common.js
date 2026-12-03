// Shared helpers for the phone (index.html) and TV (tv.html) pages.
const $ = (s) => document.querySelector(s);

function fmtMin(seconds) {
  const m = Math.max(0, Math.round(seconds / 60));
  return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`;
}
function fmtClock(ts) {
  return new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

class ApiError extends Error {
  constructor(status, detail) { super(detail); this.status = status; }
}

async function api(path, body) {
  const res = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: "same-origin",
  });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch (_) {}
    throw new ApiError(res.status, detail);
  }
  return res.json();
}

// Status shared by both pages
function describe(st) {
  if (!st.enforce) return { cls: "warn", text: "LOG-ONLY" };
  if (st.blocked) return { cls: "bad", text: "BLOCKED" };
  if (st.mode === "allow") return { cls: "ok", text: "UNLIMITED" };
  return { cls: "ok", text: "ONLINE" };
}

function modeLine(st) {
  const parts = [];
  if (st.mode === "allow") parts.push(`Unlimited until ${fmtClock(st.mode_until)}`);
  if (st.mode === "block") parts.push("Blocked by a parent until the daily reset");
  if (st.bonus_min) parts.push(`${st.bonus_min > 0 ? "+" : ""}${st.bonus_min} min extra today`);
  if (st.watching) parts.push("▶ watching now");
  else if (!st.tv_paired) parts.push("TV not paired");
  else if (!st.tv_connected) parts.push(st.live.last_contact ? `TV off / not reachable (last seen ${fmtClock(st.live.last_contact)})` : "TV off / not reachable");
  else if (st.live.tv_on) parts.push(st.live.play_state === "paused" ? "TV on, paused" : "TV on, not watching");
  else parts.push("TV in standby");
  parts.push(`resets at ${fmtClock(st.next_reset)}`);
  return parts.join(" · ");
}
