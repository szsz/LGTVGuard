"""The control loop: read the TV, count viewing, decide, enforce on the TV, warn.
Also the actions the web UI calls."""
from __future__ import annotations

import asyncio
import logging
import time

from . import config, policy
from .db import DB
from .lgtv import BROWSER, TV
from .notify import Notifier

log = logging.getLogger("tvguard.monitor")


def fmt_min(seconds: float) -> str:
    m = int(round(seconds / 60))
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"


class Service:
    def __init__(self, db: DB) -> None:
        self.db = db
        self.tv = TV(db)
        self.notify = Notifier(db)
        self.detector = policy.Detector()
        self.lock = asyncio.Lock()
        self.last_tick: float | None = None
        self.live: dict = {"tv_on": None, "app": None, "play_state": None, "power": None,
                           "updated": None, "last_contact": db.get("tv_last_contact")}
        self.blocked_prev: bool | None = None
        self.prev_app: str | None = None   # app interrupted by the block, resumed afterwards
        self.last_screen = 0.0
        self.seg: tuple | None = None      # ((day, app, playing), segment id) being extended
        self._toast_task: asyncio.Task | None = None

    # --- helpers --------------------------------------------------------------------------
    def today(self, now: float | None = None) -> policy.Day:
        now = now or time.time()
        return self.db.load_day(policy.day_key(now, self.db.settings()["reset_hour"]))

    async def _toast(self, text: str) -> None:
        """On-screen message. The TV shows each one only a few seconds, so repeat it back to
        back (in the background, so the control loop isn't held up)."""
        s = self.db.settings()
        if not s["tv_toasts"]:
            return
        if self._toast_task and not self._toast_task.done():
            self._toast_task.cancel()  # a newer message replaces one still repeating
        self._toast_task = asyncio.create_task(self._repeat_toast(text, max(1, int(s["toast_repeats"]))))

    async def _repeat_toast(self, text: str, times: int) -> None:
        for i in range(times):
            if i:
                await asyncio.sleep(4.5)
            await self.tv.message(text)

    # --- main loop ------------------------------------------------------------------------
    async def run(self) -> None:
        self.tv.on_change = self._kick
        self._wake = asyncio.Event()
        try:
            self.backfill_history()
        except Exception:
            log.exception("history backfill failed")
        while True:
            started = time.time()
            try:
                async with self.lock:
                    await asyncio.wait_for(self.tick(), timeout=45)
            except TimeoutError:
                log.error("tick timed out; dropping TV connection")
                await self.tv.reset()
            except Exception:
                log.exception("tick failed")
            self._wake.clear()
            try:  # wake early when the TV reports a change (e.g. an app was opened)
                await asyncio.wait_for(self._wake.wait(), max(1.0, config.POLL_SECONDS - (time.time() - started)))
            except TimeoutError:
                pass

    def _kick(self) -> None:
        if hasattr(self, "_wake"):
            self._wake.set()

    async def tick(self) -> None:
        now = time.time()
        s = self.db.settings()
        dt = min(now - self.last_tick, 3 * config.POLL_SECONDS) if self.last_tick else 0.0
        self.last_tick = now
        day = self.today(now)

        # 1. read the TV ------------------------------------------------------------------
        await self.tv.ensure()
        st = self.tv.state()
        if st["connected"]:
            self.live["last_contact"] = now
            if int(now) % 60 < config.POLL_SECONDS:
                self.db.put("tv_last_contact", now)
        self.live.update(tv_on=st["on"], app=st["app"], play_state=st["play_state"], power=st["power"])

        # 2. count -----------------------------------------------------------------------
        active = policy.is_watching(st["on"], st["app"], st["play_state"], s)
        added, session_started = self.detector.step(active, dt, s) if dt else (0.0, False)
        day.used_s += added
        self.record_history(now, dt, day.day, st, active, added, s)

        # 3. decide ----------------------------------------------------------------------
        mode = policy.effective_mode(day, now)
        if mode != day.mode:  # an "allow until" window expired
            day.mode, day.mode_until = mode, None
            self.db.event("system", "mode", "Extra-time window ended, back to automatic")
        blocked = policy.should_block(day, s, now)
        remaining = policy.remaining_s(day, s)

        if session_started:
            self.db.event("system", "watching", f"Watching started ({fmt_min(remaining)} left)")
            await self.notify.send("stream_start", "TV watching started", f"{fmt_min(remaining)} left today")

        if mode == "auto" and not blocked and self.detector.in_session:
            for w in sorted(s["warn_minutes"], reverse=True):
                if remaining <= w * 60 and w not in day.warned:
                    day.warned.append(w)
                    if not s["enforce"]:
                        continue
                    await self._toast(f"📺 {w} minute{'s' if w != 1 else ''} of TV time left today")
                    await self.notify.send("warn", f"TV: {w} min left",
                                           f"Time is up at {time.strftime('%H:%M', time.localtime(now + remaining))}",
                                           self.notify.buttons("add15", "add30", "block"), priority=4)

        # 4. enforce on the TV -----------------------------------------------------------
        changed = self.blocked_prev is not None and blocked != self.blocked_prev
        if s["enforce"]:
            await self.enforce(blocked, changed, st, s)
        if changed:
            if blocked:
                why = "daily time used" if mode == "auto" else "blocked by a parent"
                self.db.event("system", "blocked", f"TV time is up ({why})")
                if s["enforce"]:
                    await self.notify.send("blocked", "TV time is up", f"Reason: {why}",
                                           self.notify.buttons("add15", "add30", "add60"))
            else:
                self.db.event("system", "unblocked", "TV allowed again")
        self.blocked_prev = blocked

        self.db.save_day(day)
        self.db.add_sample(None, st["on"], st["app"], self.detector.watching, blocked)
        self.live["updated"] = now
        if int(now) % 3600 < config.POLL_SECONDS:
            self.db.prune()

    def record_history(self, now: float, dt: float, day: str, st: dict, playing: bool, added: float,
                       s: dict) -> None:
        """Timeline segments (which app was on screen, playing or not) and counted time per app.

        Each tick accounts for the interval since the previous tick, attributed to what the TV
        shows now. Home screen / standby leave gaps.
        """
        app = st["app"]
        if added and app:
            self.db.add_app_usage(day, app, added)
        if not (dt and st["on"] and app and app not in s["idle_apps"]):
            self.seg = None
            return
        key = (day, app, bool(playing))
        if self.seg and self.seg[0] == key:
            self.db.extend_or_add_segment(self.seg[1], day, app, playing, 0, now)
        else:
            self.seg = (key, self.db.extend_or_add_segment(None, day, app, playing, now - dt, now))

    def backfill_history(self) -> None:
        """One-off: build timeline/app totals from the raw samples recorded before this feature."""
        if self.db.has_segments():
            return
        s = self.db.settings()
        prev = None
        for smp in self.db.samples(0):
            ts, app = smp["ts"], smp["app"]
            dt = min(ts - prev, 45.0) if prev else 0.0  # old samples were 15 s apart
            prev = ts
            day = policy.day_key(ts, s["reset_hour"])
            on = bool(smp["tv_on"])
            playing = bool(smp["active"])
            self.record_history(ts, dt, day, {"on": on, "app": app}, playing,
                                dt if playing and on else 0.0, s)
        self.seg = None
        log.info("history backfilled from samples")

    async def enforce(self, blocked: bool, changed: bool, st: dict, s: dict) -> None:
        """While time is up: pause, then keep the 'time is up' page (QR + link) on screen.

        It reappears whenever someone opens something countable. The home screen and, unless
        counted, live TV/HDMI are left alone. When time is added, the TV goes back to the
        app that was interrupted.
        """
        if not (st["connected"] and st["on"]):
            return
        app, now = st["app"], time.time()
        if blocked:
            if app == BROWSER and not changed:
                # Probably our page — but the browser could also be steered to a video site,
                # so put the page back every minute.
                if now - self.last_screen > 60:
                    if s["blocked_screen"]:
                        await self.tv.open_url(f"{config.public_url()}/blocked")
                    else:
                        await self.tv.home()
                    self.last_screen = now
                return
            countable = policy.counts_as_content(app, s)
            if changed or (countable and now - self.last_screen > 5):
                if countable:
                    self.prev_app = app
                    if st["play_state"] == "playing":
                        await self.tv.pause()
                if changed:
                    await self._toast("⏰ TV time is up for today")
                if s["blocked_screen"]:
                    await self.tv.open_url(f"{config.public_url()}/blocked")
                else:
                    await self.tv.home()
                self.last_screen = now
        elif changed and self.prev_app and app in (BROWSER, *s["idle_apps"]):
            await self.tv.launch(self.prev_app)
            self.prev_app = None

    async def refresh(self) -> None:
        """Re-evaluate immediately after a parent action."""
        async with self.lock:
            await self.tick()

    # --- parent actions -------------------------------------------------------------------
    async def act_add(self, minutes: int, who: str) -> None:
        async with self.lock:
            day = self.today()
            policy.add_time(day, minutes)
            self.db.save_day(day)
        sign = "+" if minutes >= 0 else "−"
        self.db.event(who, "add", f"{sign}{abs(minutes)} min for today")
        await self.refresh()
        rem = policy.remaining_s(self.today(), self.db.settings())
        await self._toast(f"✅ {sign}{abs(minutes)} min TV time added — {fmt_min(rem)} left")
        await self.notify.send("changes", f"TV: {sign}{abs(minutes)} min added",
                               f"By {who}. {fmt_min(rem)} left today.")

    async def act_block(self, who: str) -> None:
        async with self.lock:
            day = self.today()
            day.mode, day.mode_until = "block", None
            self.db.save_day(day)
        self.db.event(who, "block", "Blocked for the rest of the day")
        await self.refresh()
        await self.notify.send("changes", "TV blocked by a parent", f"By {who}, until the daily reset.")

    async def act_allow(self, who: str, minutes: int | None = None) -> None:
        s = self.db.settings()
        now = time.time()
        until = now + minutes * 60 if minutes else policy.next_reset_ts(now, s["reset_hour"])
        async with self.lock:
            day = self.today()
            day.mode, day.mode_until = "allow", until
            self.db.save_day(day)
        label = f"for {minutes} min" if minutes else "for the rest of the day"
        self.db.event(who, "allow", f"Unlimited {label}")
        await self.refresh()
        await self.notify.send("changes", "TV: unlimited today", f"By {who}, {label}.")

    async def act_auto(self, who: str) -> None:
        async with self.lock:
            day = self.today()
            day.mode, day.mode_until = "auto", None
            self.db.save_day(day)
        self.db.event(who, "auto", "Back to the normal daily limit")
        await self.refresh()

    # --- status for the UI ----------------------------------------------------------------
    def status(self) -> dict:
        now = time.time()
        s = self.db.settings()
        day = self.today(now)
        return {
            "now": now,
            "day": day.day,
            "used_s": day.used_s,
            "remaining_s": policy.remaining_s(day, s),
            "budget_min": policy.budget_min(day, s),
            "bonus_min": day.bonus_min,
            "limit_min": policy.limit_min(day, s),
            "mode": policy.effective_mode(day, now),
            "mode_until": day.mode_until,
            "blocked": policy.should_block(day, s, now),
            "enforce": s["enforce"],
            "notifications": bool(s["ntfy_enabled"] and s["ntfy_topic"]),
            "next_reset": policy.next_reset_ts(now, s["reset_hour"]),
            "watching": self.detector.watching,
            "live": self.live,
            "tv_paired": self.tv.paired,
            "tv_connected": self.tv.connected,
        }
