from datetime import datetime

from tvguard import policy
from tvguard.policy import Day, Detector

S = policy.merge_settings({})


def ts(s: str) -> float:
    return datetime.fromisoformat(s).timestamp()


def run(detector, pattern, dt=15):
    """pattern: string of 'x' (active) / '.' (idle) per poll; returns counted seconds."""
    total = 0.0
    for c in pattern:
        added, _ = detector.step(c == "x", dt, S)
        total += added
    return total


def test_day_key_resets_at_4am():
    assert policy.day_key(ts("2026-12-03T03:59"), 4) == "2026-12-02"
    assert policy.day_key(ts("2026-12-03T04:00"), 4) == "2026-12-03"
    assert policy.next_reset_ts(ts("2026-12-03T23:00"), 4) == ts("2026-12-04T04:00")
    assert policy.next_reset_ts(ts("2026-12-04T02:00"), 4) == ts("2026-12-04T04:00")


def test_short_browsing_never_counts():
    assert run(Detector(), "xxx" + "." * 20) == 0  # 45 s of activity < 60 s threshold


def test_session_counts_retroactively_once_confirmed():
    assert run(Detector(), "x" * 4) == 60
    assert run(Detector(), "x" * 20) == 300


def test_short_pause_counted_only_if_watching_resumes():
    assert run(Detector(), "x" * 10 + ".." + "x" * 2) == 14 * 15
    assert run(Detector(), "x" * 10 + "." * 30) == 150  # pause not counted, session ended


def test_long_pause_ends_session():
    d = Detector()
    run(d, "x" * 10 + "." * 5)  # 75 s > 60 s grace
    assert not d.in_session
    assert run(d, "xxx") == 0  # new session must be confirmed again


def test_budget_and_blocking():
    day = Day(day="2026-12-03")  # Thursday
    now = ts("2026-12-03T18:00")
    assert policy.limit_min(day, S) == 60 and not policy.should_block(day, S, now)
    day.used_s = 3600
    assert policy.remaining_s(day, S) == 0 and policy.should_block(day, S, now)
    policy.add_time(day, 30)
    assert policy.remaining_s(day, S) == 1800 and not policy.should_block(day, S, now)


def test_add_time_lifts_manual_block_and_rearms_warnings():
    day = Day(day="2026-12-03", mode="block", warned=[5, 1])
    policy.add_time(day, 15)
    assert day.mode == "auto" and day.warned == [] and day.bonus_min == 15


def test_allow_until_expires():
    day = Day(day="2026-12-03", used_s=9999, mode="allow", mode_until=ts("2026-12-03T20:00"))
    assert not policy.should_block(day, S, ts("2026-12-03T19:59"))
    assert policy.should_block(day, S, ts("2026-12-03T20:00"))


def test_weekday_budgets():
    s = policy.merge_settings({"budget_min": {"sat": 120}})
    assert policy.budget_min(Day(day="2026-12-05"), s) == 120  # Saturday
    assert policy.budget_min(Day(day="2026-12-04"), s) == 60


def test_is_watching_uses_tv_state():
    yt = "youtube.leanback.v4"
    assert policy.is_watching(True, yt, "playing", S)
    assert policy.is_watching(True, "com.disney.disneyplus-prod", None, S)  # app reports no play state
    assert not policy.is_watching(True, yt, "paused", S)
    assert not policy.is_watching(False, yt, "playing", S)                  # off / screensaver / unreachable
    assert not policy.is_watching(None, yt, None, S)
    assert not policy.is_watching(True, "com.webos.app.home", None, S)      # home screen previews
    assert not policy.is_watching(True, "com.webos.app.livetv", None, S)
    assert policy.is_watching(True, "com.webos.app.livetv", None, {**S, "count_live_tv": True})


def test_counts_as_content():
    assert policy.counts_as_content("netflix", S)
    assert not policy.counts_as_content(None, S)
    assert not policy.counts_as_content("com.webos.app.home", S)
    assert not policy.counts_as_content("com.webos.app.hdmi1", S)
    assert policy.counts_as_content("com.webos.app.hdmi1", {**S, "count_live_tv": True})
