"""Pure time-budget logic: days, modes, viewing detection. No I/O, fully unit-tested."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

DEFAULT_SETTINGS: dict = {
    "budget_min": {d: 60 for d in WEEKDAYS},  # daily allowance per weekday
    "reset_hour": 4,                # the "day" starts at 04:00 local time
    "start_after_s": 60,            # watching seconds needed before a session counts
    "gap_grace_s": 60,              # app switches/pauses shorter than this don't end a session
    "warn_minutes": [25, 10, 5, 1],  # on-screen + phone warnings
    "enforce": False,               # False = log-only: count, but never interrupt the TV
    "count_live_tv": False,         # count aerial/HDMI viewing too (and stop it when time is up)
    "tv_toasts": True,
    "toast_repeats": 3,             # each TV message lasts ~5 s; repeat to keep it up ~15 s
    "blocked_screen": True,         # full-screen 'time is up' page with parent QR code
    "ntfy_enabled": True,
    "ntfy_url": "https://ntfy.sh",
    "ntfy_topic": "",
    "notify": {"stream_start": True, "warn": True, "blocked": True, "changes": True, "problem": True},
    # foreground apps that never count as watching (home screen with its previews etc.)
    "idle_apps": [
        "com.webos.app.home", "com.webos.app.homeboard", "com.webos.app.launcher",
        "com.webos.app.screensaver", "com.palm.app.settings", "com.webos.app.softwareupdate",
    ],
    "live_tv_apps": ["com.webos.app.livetv", "com.webos.app.hdmi1", "com.webos.app.hdmi2",
                     "com.webos.app.hdmi3", "com.webos.app.hdmi4"],
}


def merge_settings(stored: dict | None) -> dict:
    s = {k: (v.copy() if isinstance(v, (dict, list)) else v) for k, v in DEFAULT_SETTINGS.items()}
    for k, v in (stored or {}).items():
        if k in s and isinstance(s[k], dict) and isinstance(v, dict):
            s[k].update(v)
        else:
            s[k] = v
    return s


def day_key(ts: float, reset_hour: int) -> str:
    return (datetime.fromtimestamp(ts) - timedelta(hours=reset_hour)).date().isoformat()


def next_reset_ts(ts: float, reset_hour: int) -> float:
    start = datetime.fromisoformat(day_key(ts, reset_hour)) + timedelta(hours=reset_hour)
    return (start + timedelta(days=1)).timestamp()


@dataclass
class Day:
    day: str
    used_s: float = 0.0
    bonus_min: int = 0
    mode: str = "auto"            # auto | allow | block
    mode_until: float | None = None
    warned: list[int] = field(default_factory=list)


def budget_min(day: Day, settings: dict) -> int:
    wd = WEEKDAYS[datetime.fromisoformat(day.day).weekday()]
    return int(settings["budget_min"].get(wd, 60))


def limit_min(day: Day, settings: dict) -> int:
    return budget_min(day, settings) + day.bonus_min


def remaining_s(day: Day, settings: dict) -> float:
    return max(0.0, limit_min(day, settings) * 60 - day.used_s)


def effective_mode(day: Day, now: float) -> str:
    if day.mode == "allow" and day.mode_until is not None and now >= day.mode_until:
        return "auto"
    return day.mode


def should_block(day: Day, settings: dict, now: float) -> bool:
    mode = effective_mode(day, now)
    if mode == "block":
        return True
    if mode == "allow":
        return False
    return remaining_s(day, settings) <= 0


def add_time(day: Day, minutes: int) -> None:
    """Extra time for today only. Lifts a manual block and re-arms warnings."""
    day.bonus_min = max(-24 * 60, min(24 * 60, day.bonus_min + int(minutes)))
    if day.mode == "block":
        day.mode, day.mode_until = "auto", None
    day.warned = []


def counts_as_content(app: str | None, settings: dict) -> bool:
    """An app whose use counts as TV time (anything but the home screen etc.)."""
    if not app or app in settings["idle_apps"]:
        return False
    return settings["count_live_tv"] or app not in settings["live_tv_apps"]


def is_watching(tv_on: bool | None, app: str | None, play_state: str | None, settings: dict) -> bool:
    """Someone is watching: screen on, a countable app in front, and not paused.

    play_state comes from the TV's media session ("playing"/"paused"); many apps don't
    report one, and then being in the app counts.
    """
    if not tv_on:
        return False
    return counts_as_content(app, settings) and play_state != "paused"


class Detector:
    """Turns per-poll 'watching' samples into counted seconds.

    * A session is confirmed after `start_after_s` seconds of activity; those seconds are
      then counted retroactively (so short thumbnail browsing never counts).
    * Pauses shorter than `gap_grace_s` are counted only if watching resumes (buffered
      streams download in bursts); a longer pause ends the session and is not counted.
    """

    def __init__(self) -> None:
        self.in_session = False
        self.confirmed = False
        self.active_s = 0.0
        self.pending = 0.0
        self.gap = 0.0

    def step(self, active: bool, dt: float, settings: dict) -> tuple[float, bool]:
        """Returns (seconds to add to today's usage, session_just_confirmed)."""
        if active:
            if not self.in_session:
                self.in_session, self.confirmed = True, False
                self.active_s = self.pending = self.gap = 0.0
            self.active_s += dt
            self.pending += self.gap + dt
            self.gap = 0.0
            started = False
            if not self.confirmed and self.active_s >= settings["start_after_s"]:
                self.confirmed = started = True
            if self.confirmed:
                out, self.pending = self.pending, 0.0
                return out, started
            return 0.0, False
        if self.in_session:
            self.gap += dt
            if self.gap > settings["gap_grace_s"]:
                self.in_session = False
                self.pending = self.gap = self.active_s = 0.0
        return 0.0, False

    @property
    def watching(self) -> bool:
        return self.in_session and self.confirmed and self.gap == 0.0
