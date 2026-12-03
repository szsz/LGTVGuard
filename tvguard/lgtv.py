"""LG webOS TV link (local network, one-time pairing): read what's on, and control the TV."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from aiowebostv import WebOsClient

from . import config

log = logging.getLogger("tvguard.lgtv")

BROWSER = "com.webos.app.browser"
# webOS power states in which nobody is watching even though the TV answers
_NOT_WATCHING_POWER = {"Screen Saver", "Screen Off", "Active Standby", "Suspend", "Power Off"}


class TV:
    def __init__(self, db) -> None:
        self.db = db
        self.client: WebOsClient | None = None
        self.on_change: Callable[[], None] | None = None
        self._lock = asyncio.Lock()

    @property
    def paired(self) -> bool:
        return bool(self.db.get("tv_client_key"))

    @property
    def connected(self) -> bool:
        return bool(self.client and self.client.is_connected())

    @property
    def host(self) -> str | None:
        return config.TV_HOST or self.db.get("tv_host")

    async def ensure(self) -> None:
        """(Re)connect with the stored key. Never connects unpaired: that would pop a prompt."""
        if not self.paired or not self.host or self.connected:
            return
        async with self._lock:
            if self.connected:
                return
            if self.client:
                await self._drop()
            client = WebOsClient(self.host, self.db.get("tv_client_key"), connect_timeout=3)
            try:
                await client.connect()
            except Exception as e:  # TV off / deep standby / pairing removed
                log.debug("TV connect failed: %s", e)
                try:
                    await client.disconnect()
                except Exception:
                    pass
                return
            await client.register_state_update_callback(self._state_changed)
            self.client = client
            self._save_titles()
            log.info("connected to TV at %s", self.host)

    def _save_titles(self) -> None:
        """Remember the installed apps' display names for the history view."""
        apps = self.client.tv_state.apps or {}
        titles = self.db.get("app_titles", {})
        titles.update({app_id: a.get("title") or app_id for app_id, a in apps.items()})
        self.db.put("app_titles", titles)

    async def _state_changed(self, _state) -> None:
        if self.on_change:
            self.on_change()

    async def reset(self) -> None:
        if self.client:
            await self._drop()

    async def _drop(self) -> None:
        try:
            await self.client.disconnect()
        except Exception:
            pass
        self.client = None

    def state(self) -> dict:
        """What the TV is doing. `on` is False when off, unreachable or only screensaving."""
        if not self.connected:
            return {"connected": False, "on": False, "app": None, "play_state": None, "power": None}
        st = self.client.tv_state
        power = (st.power_state or {}).get("state")
        app = st.current_app_id
        plays = [m.get("playState") for m in st.media_state or [] if not app or m.get("appId") == app]
        play_state = "playing" if "playing" in plays else ("paused" if plays else None)
        on = bool(st.is_on) and power not in _NOT_WATCHING_POWER
        return {"connected": True, "on": on, "app": app, "play_state": play_state, "power": power}

    async def pair(self, host: str) -> str:
        """Interactive: the TV shows an 'allow' prompt that someone accepts with the remote."""
        async with self._lock:
            if self.client:
                await self._drop()
            client = WebOsClient(host, self.db.get("tv_client_key"), connect_timeout=10)
            await client.connect()
            self.db.put("tv_client_key", client.client_key)
            self.db.put("tv_host", host)
            await client.register_state_update_callback(self._state_changed)
            self.client = client
        await self.message("tvguard is connected 👍")
        return client.tv_state.current_app_id or ""

    # --- commands ---------------------------------------------------------------------------
    async def _try(self, make) -> bool:
        if not self.connected:
            return False
        try:
            await asyncio.wait_for(make(self.client), 10)
            return True
        except Exception as e:
            log.warning("TV command failed: %s", e)
            return False

    async def message(self, text: str) -> bool:
        return await self._try(lambda c: c.send_message(text))

    async def open_url(self, url: str) -> bool:
        """Open a page full-screen in the TV's built-in web browser."""
        return await self._try(lambda c: c.launch_app_with_params(BROWSER, {"target": url}))

    async def launch(self, app_id: str) -> bool:
        return await self._try(lambda c: c.launch_app(app_id))

    async def pause(self) -> bool:
        return await self._try(lambda c: c.pause())

    async def home(self) -> bool:
        return await self._try(lambda c: c.button("HOME"))

    async def power_off(self) -> bool:
        return await self._try(lambda c: c.power_off())
