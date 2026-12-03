"""HTTP API + pages. Viewing and 'block now' are open on the LAN; everything that gives
more TV time or changes settings needs the parent PIN (phones may remember it)."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import os
import secrets
import time
from contextlib import asynccontextmanager
from datetime import datetime

import segno
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, policy
from .db import DB
from .monitor import Service

STATIC = os.path.join(os.path.dirname(__file__), "static")
COOKIE = "tvg_auth"
MAX_FAILS, LOCK_S = 5, 15 * 60

db = DB(os.path.join(config.DATA_DIR, "tvguard.db"))
service = Service(db)
_fails: dict[str, tuple[int, float]] = {}
_last_request_more = 0.0


# --- PIN ----------------------------------------------------------------------------------
def _hash_pin(pin: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 200_000).hex()


def set_pin(pin: str) -> None:
    if not (pin.isdigit() and 4 <= len(pin) <= 8):
        raise HTTPException(400, "PIN must be 4–8 digits")
    salt = secrets.token_hex(16)
    db.put("pin", {"salt": salt, "hash": _hash_pin(pin, salt)})


def _check_pin(pin: str) -> bool:
    p = db.get("pin")
    return bool(p) and hmac.compare_digest(_hash_pin(pin, p["salt"]), p["hash"])


def _cookie_value() -> str:
    return hmac.new(db.get("secret").encode(), db.get("pin")["hash"].encode(), "sha256").hexdigest()


def _client(request: Request) -> str:
    return request.client.host if request.client else "?"


def authorize(request: Request, pin: str | None) -> None:
    """Valid remembered-device cookie, or a correct PIN in the request. Brute-force limited."""
    cookie = request.cookies.get(COOKIE)
    if cookie and hmac.compare_digest(cookie, _cookie_value()):
        return
    ip = _client(request)
    fails, until = _fails.get(ip, (0, 0.0))
    if until > time.time():
        raise HTTPException(429, f"Too many wrong PINs. Try again in {int((until - time.time()) / 60) + 1} min.")
    if pin and _check_pin(pin):
        _fails.pop(ip, None)
        return
    if pin:
        fails += 1
        _fails[ip] = (0, time.time() + LOCK_S) if fails >= MAX_FAILS else (fails, 0.0)
        raise HTTPException(403, "Wrong PIN")
    raise HTTPException(401, "PIN required")


# --- app ----------------------------------------------------------------------------------
def _init_secrets() -> None:
    if not db.get("secret"):
        db.put("secret", secrets.token_hex(32))
    if not db.get("action_token"):
        db.put("action_token", secrets.token_urlsafe(24))
    if not db.get("invite_token"):
        db.put("invite_token", secrets.token_urlsafe(18))
    if not db.get("pin"):
        if not config.INITIAL_PIN:
            raise SystemExit("TVGUARD_PIN is empty: set a 4–8 digit parent PIN in .env and start again")
        set_pin(config.INITIAL_PIN)
    s = db.get("settings", {})
    if not s.get("ntfy_topic"):
        s["ntfy_topic"] = "tvguard-" + secrets.token_hex(8)
        db.save_settings(s)


@asynccontextmanager
async def lifespan(app: FastAPI):
    _init_secrets()
    task = asyncio.create_task(service.run())
    yield
    task.cancel()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def no_cache(request: Request, call_next):
    resp = await call_next(request)
    if request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/")
async def phone_page():
    return FileResponse(os.path.join(STATIC, "index.html"))


@app.get("/tv")
async def tv_page():
    return FileResponse(os.path.join(STATIC, "tv.html"))


@app.get("/blocked")
async def blocked_page():
    return FileResponse(os.path.join(STATIC, "blocked.html"))


@app.get("/qr.svg")
async def qr():
    """QR code pointing parents' phones at the admin page (generated locally, no internet)."""
    buf = io.BytesIO()
    segno.make(f"{config.public_url()}/", error="m").save(buf, kind="svg", scale=12, border=2,
                                                          dark="#000", light="#fff")
    return Response(buf.getvalue(), media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/public-url")
async def public_url():
    return {"url": config.public_url()}


class Body(BaseModel):
    pin: str | None = None
    minutes: int | None = None
    remember: bool = False


@app.get("/api/status")
async def status(request: Request):
    st = service.status()
    cookie = request.cookies.get(COOKIE)
    st["remembered"] = bool(cookie and hmac.compare_digest(cookie, _cookie_value()))
    st["history"] = db.history(14)
    st["events"] = db.events(30)
    return st


_BUILTIN_TITLES = {"com.webos.app.livetv": "Live TV", "com.webos.app.browser": "Web Browser",
                   **{f"com.webos.app.hdmi{i}": f"HDMI {i}" for i in range(1, 5)}}
_SLOTS = 8  # categorical colour slots; later apps share the neutral "other" colour


def _app_meta(app_ids: list[str]) -> dict:
    """Title + a colour slot that stays with the app forever (assigned in first-seen order)."""
    titles = db.get("app_titles", {})
    slots = db.get("app_slots", {})
    for a in app_ids:
        if a not in slots:
            used = len([v for v in slots.values() if v])
            slots[a] = used + 1 if used < _SLOTS else 0
    db.put("app_slots", slots)
    return {a: {"title": titles.get(a) or _BUILTIN_TITLES.get(a) or a, "slot": slots[a]} for a in app_ids}


@app.get("/api/history")
async def history(days: int = 14):
    days = max(1, min(days, 60))
    s = db.settings()
    now = time.time()
    keys = [policy.day_key(now - i * 86400, s["reset_hour"]) for i in range(days)][::-1]
    raw = db.app_history(keys[0])
    out = {k: {"day": k, "used_s": 0.0, "apps": {}, "segments": [],
               "start": datetime.fromisoformat(k).replace(hour=s["reset_hour"]).timestamp()} for k in keys}
    for day, used in raw["days"]:
        if day in out:
            out[day]["used_s"] = used
    for day, app_id, counted in raw["usage"]:
        if day in out:
            out[day]["apps"][app_id] = counted
    seen: list[str] = []
    for day, app_id, playing, start, end in raw["segments"]:
        if day in out:
            out[day]["segments"].append([app_id, playing, start, end])
            if app_id not in seen:
                seen.append(app_id)
    for d in out.values():
        for a in d["apps"]:
            if a not in seen:
                seen.append(a)
    return {"days": list(out.values()), "apps": _app_meta(seen), "now": now}


@app.get("/history")
async def history_page():
    return FileResponse(os.path.join(STATIC, "history.html"))


@app.post("/api/login")
async def login(body: Body, request: Request, response: Response):
    authorize(request, body.pin)
    if body.remember:
        response.set_cookie(COOKIE, _cookie_value(), max_age=400 * 86400, httponly=True,
                            secure=config.HTTPS, samesite="lax")
    return {"ok": True}


def _invite_url() -> str:
    return f"{config.public_url()}/join/{db.get('invite_token')}"


def _remember(response: Response) -> None:
    response.set_cookie(COOKIE, _cookie_value(), max_age=400 * 86400, httponly=True,
                        secure=config.HTTPS, samesite="lax")


@app.get("/join/{token}")
async def join(token: str, request: Request):
    """Invite link for other parents: remembers the PIN on this device, then opens the page."""
    ip = _client(request)
    fails, until = _fails.get(ip, (0, 0.0))
    if until > time.time():
        raise HTTPException(429, "Too many attempts, try again later")
    if not hmac.compare_digest(token, db.get("invite_token")):
        fails += 1
        _fails[ip] = (0, time.time() + LOCK_S) if fails >= MAX_FAILS else (fails, 0.0)
        raise HTTPException(404, "This invite link is no longer valid — ask for a new one")
    db.event("parent", "invite", "A device joined with the invite link")
    resp = RedirectResponse("/", status_code=303)
    _remember(resp)
    return resp


@app.post("/api/invite/new")
async def new_invite(body: Body, request: Request):
    authorize(request, body.pin)
    db.put("invite_token", secrets.token_urlsafe(18))
    db.event("parent", "invite", "New invite link created; the old one no longer works")
    return {"invite_url": _invite_url()}


@app.post("/api/logout")
async def logout(response: Response):
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.post("/api/add")
async def add(body: Body, request: Request):
    authorize(request, body.pin)
    if not body.minutes or not -600 <= body.minutes <= 600:
        raise HTTPException(400, "minutes must be between -600 and 600")
    await service.act_add(body.minutes, "a parent (TV screen)" if body.pin else "a parent (phone)")
    return service.status()


@app.post("/api/block")
async def block(request: Request):
    await service.act_block("phone/TV")
    return service.status()


@app.post("/api/allow")
async def allow(body: Body, request: Request):
    authorize(request, body.pin)
    await service.act_allow("parent", body.minutes)
    return service.status()


@app.post("/api/auto")
async def auto(body: Body, request: Request):
    day = service.today()
    if policy.effective_mode(day, time.time()) == "block":
        authorize(request, body.pin)  # leaving a manual block gives time back
    await service.act_auto("parent")
    return service.status()


@app.post("/api/request-more")
async def request_more():
    global _last_request_more
    if time.time() - _last_request_more < 600:
        return {"ok": True, "throttled": True}
    _last_request_more = time.time()
    db.event("TV screen", "request", "Asked for more time")
    await service.notify.send("warn", "More TV time requested", "Someone at the TV is asking for more time.",
                              service.notify.buttons("add15", "add30", "add60"), priority=4, tags=["pray"])
    return {"ok": True}


# --- ntfy action buttons (secret token in URL, sent only inside parents' notifications) ---
@app.post("/api/action/{token}/{kind}")
@app.post("/api/action/{token}/{kind}/{minutes}")
async def action(token: str, kind: str, minutes: int = 0):
    if not hmac.compare_digest(token, db.get("action_token")):
        raise HTTPException(404)
    if kind == "add" and 0 < minutes <= 600:
        await service.act_add(minutes, "phone notification")
    elif kind == "block":
        await service.act_block("phone notification")
    else:
        raise HTTPException(400)
    return {"ok": True}


# --- settings & pairing ---------------------------------------------------------------------
@app.post("/api/settings/get")
async def settings_get(body: Body, request: Request):
    authorize(request, body.pin)
    return {"settings": db.settings(), "invite_url": _invite_url(), "ntfy_subscribe": f"{db.settings()['ntfy_url'].rstrip('/')}/"
            f"{db.settings()['ntfy_topic']}", "tv_paired": service.tv.paired, "tv_host": service.tv.host}


class SettingsBody(BaseModel):
    pin: str | None = None
    settings: dict = {}
    new_pin: str | None = None


_EDITABLE = {"budget_min", "reset_hour", "start_after_s", "gap_grace_s", "warn_minutes",
             "enforce", "count_live_tv", "tv_toasts", "toast_repeats", "blocked_screen", "ntfy_enabled", "ntfy_url", "ntfy_topic", "notify"}


@app.post("/api/settings")
async def settings_set(body: SettingsBody, request: Request, response: Response):
    authorize(request, body.pin)
    s = db.get("settings", {})
    for k, v in body.settings.items():
        if k not in _EDITABLE:
            raise HTTPException(400, f"unknown setting {k}")
        s[k] = v
    merged = policy.merge_settings(s)
    try:  # validate types
        assert all(0 <= int(v) <= 24 * 60 for v in merged["budget_min"].values())
        assert 0 <= int(merged["reset_hour"]) <= 23
        assert all(0 < int(w) < 120 for w in merged["warn_minutes"])
    except (AssertionError, ValueError, TypeError):
        raise HTTPException(400, "invalid setting value")
    db.save_settings(s)
    changes = ", ".join(sorted(body.settings)) or "nothing"
    if body.new_pin:
        set_pin(body.new_pin)
        changes += ", PIN"
        if request.cookies.get(COOKIE):  # keep this device remembered under the new PIN
            response.set_cookie(COOKIE, _cookie_value(), max_age=400 * 86400, httponly=True,
                                secure=config.HTTPS, samesite="lax")
    db.event("parent", "settings", f"Changed: {changes}")
    await service.refresh()
    return {"ok": True}


@app.post("/api/tv/pair")
async def pair(body: Body, request: Request):
    authorize(request, body.pin)
    host = service.tv.host
    if not host:
        raise HTTPException(409, "TV address unknown — set TV_HOST in .env")
    try:
        app_id = await asyncio.wait_for(service.tv.pair(host), 90)
    except Exception as e:
        raise HTTPException(502, f"Pairing failed: {e}")
    db.event("parent", "pair", f"Paired with TV at {host}")
    return {"ok": True, "app": app_id}
