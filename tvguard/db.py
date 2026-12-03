"""SQLite persistence: settings/secrets (kv), per-day usage, samples and an event log."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time

from .policy import Day, merge_settings

_SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS days (
    day TEXT PRIMARY KEY, used_s REAL NOT NULL DEFAULT 0, bonus_min INTEGER NOT NULL DEFAULT 0,
    mode TEXT NOT NULL DEFAULT 'auto', mode_until REAL, warned TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS samples (
    ts REAL NOT NULL, rate_bps REAL, tv_on INTEGER, app TEXT, active INTEGER, blocked INTEGER);
CREATE INDEX IF NOT EXISTS samples_ts ON samples(ts);
CREATE TABLE IF NOT EXISTS events (ts REAL NOT NULL, who TEXT, kind TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
-- timeline: continuous stretches of one app on screen (playing=1) or open but paused (playing=0)
CREATE TABLE IF NOT EXISTS segments (
    id INTEGER PRIMARY KEY, day TEXT NOT NULL, app TEXT NOT NULL, playing INTEGER NOT NULL,
    start REAL NOT NULL, end REAL NOT NULL);
CREATE INDEX IF NOT EXISTS segments_day ON segments(day);
-- counted (budget) seconds per app per day; sums to days.used_s
CREATE TABLE IF NOT EXISTS app_usage (
    day TEXT NOT NULL, app TEXT NOT NULL, counted_s REAL NOT NULL DEFAULT 0, PRIMARY KEY (day, app));
"""


class DB:
    def __init__(self, path: str) -> None:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(_SCHEMA)
        self.lock = threading.Lock()

    def _q(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self.lock:
            return self.conn.execute(sql, args).fetchall()

    # --- key/value -----------------------------------------------------------------------
    def get(self, key: str, default=None):
        rows = self._q("SELECT value FROM kv WHERE key=?", (key,))
        return json.loads(rows[0][0]) if rows else default

    def put(self, key: str, value) -> None:
        self._q("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value)))

    def settings(self) -> dict:
        return merge_settings(self.get("settings", {}))

    def save_settings(self, s: dict) -> None:
        self.put("settings", s)

    # --- days ----------------------------------------------------------------------------
    def load_day(self, day: str) -> Day:
        rows = self._q("SELECT day,used_s,bonus_min,mode,mode_until,warned FROM days WHERE day=?", (day,))
        if not rows:
            d = Day(day=day)
            self.save_day(d)
            return d
        r = rows[0]
        return Day(day=r[0], used_s=r[1], bonus_min=r[2], mode=r[3], mode_until=r[4], warned=json.loads(r[5]))

    def save_day(self, d: Day) -> None:
        self._q("INSERT INTO days(day,used_s,bonus_min,mode,mode_until,warned) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(day) DO UPDATE SET used_s=excluded.used_s, bonus_min=excluded.bonus_min, "
                "mode=excluded.mode, mode_until=excluded.mode_until, warned=excluded.warned",
                (d.day, d.used_s, d.bonus_min, d.mode, d.mode_until, json.dumps(d.warned)))

    def history(self, n: int = 14) -> list[dict]:
        rows = self._q("SELECT day,used_s,bonus_min FROM days ORDER BY day DESC LIMIT ?", (n,))
        return [{"day": r[0], "used_min": round(r[1] / 60, 1), "bonus_min": r[2]} for r in reversed(rows)]

    # --- samples & events ----------------------------------------------------------------
    def add_sample(self, rate_bps, tv_on, app, active, blocked) -> None:
        self._q("INSERT INTO samples VALUES(?,?,?,?,?,?)",
                (time.time(), rate_bps, None if tv_on is None else int(tv_on), app, int(active), int(blocked)))

    def samples(self, since: float) -> list[dict]:
        rows = self._q("SELECT ts,rate_bps,tv_on,app,active,blocked FROM samples WHERE ts>=? ORDER BY ts", (since,))
        return [dict(zip(("ts", "rate_bps", "tv_on", "app", "active", "blocked"), r)) for r in rows]

    def event(self, who: str, kind: str, detail: str = "") -> None:
        self._q("INSERT INTO events VALUES(?,?,?,?)", (time.time(), who, kind, detail))

    def events(self, n: int = 40) -> list[dict]:
        rows = self._q("SELECT ts,who,kind,detail FROM events ORDER BY ts DESC LIMIT ?", (n,))
        return [dict(zip(("ts", "who", "kind", "detail"), r)) for r in rows]

    # --- per-app history ----------------------------------------------------------------
    def extend_or_add_segment(self, seg_id: int | None, day: str, app: str, playing: bool,
                              start: float, end: float) -> int:
        if seg_id is not None:
            self._q("UPDATE segments SET end=? WHERE id=?", (end, seg_id))
            return seg_id
        with self.lock:
            cur = self.conn.execute("INSERT INTO segments(day,app,playing,start,end) VALUES(?,?,?,?,?)",
                                    (day, app, int(playing), start, end))
            return cur.lastrowid

    def add_app_usage(self, day: str, app: str, seconds: float) -> None:
        self._q("INSERT INTO app_usage(day,app,counted_s) VALUES(?,?,?) "
                "ON CONFLICT(day,app) DO UPDATE SET counted_s=counted_s+excluded.counted_s", (day, app, seconds))

    def app_history(self, first_day: str) -> dict:
        usage = self._q("SELECT day,app,counted_s FROM app_usage WHERE day>=? ORDER BY day", (first_day,))
        segs = self._q("SELECT day,app,playing,start,end FROM segments WHERE day>=? ORDER BY start", (first_day,))
        days = self._q("SELECT day,used_s FROM days WHERE day>=? ORDER BY day", (first_day,))
        return {"usage": usage, "segments": segs, "days": days}

    def has_segments(self) -> bool:
        return bool(self._q("SELECT 1 FROM segments LIMIT 1"))

    def prune(self, keep_days: int = 30) -> None:
        cutoff = time.time() - keep_days * 86400
        self._q("DELETE FROM samples WHERE ts<?", (cutoff,))
        self._q("DELETE FROM events WHERE ts<?", (cutoff - 335 * 86400,))  # events kept a year
