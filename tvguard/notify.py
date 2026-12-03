"""Phone push notifications through ntfy (https://ntfy.sh), with action buttons back to tvguard."""
from __future__ import annotations

import logging

import httpx

from . import config

log = logging.getLogger("tvguard.notify")


class Notifier:
    def __init__(self, db) -> None:
        self.db = db
        self.http = httpx.AsyncClient(timeout=10)

    def _action(self, label: str, path: str) -> dict:
        token = self.db.get("action_token")
        return {"action": "http", "label": label, "method": "POST", "clear": True,
                "url": f"{config.public_url()}/api/action/{token}/{path}"}

    def buttons(self, *which: str) -> list[dict]:
        table = {"add15": ("+15 min", "add/15"), "add30": ("+30 min", "add/30"),
                 "add60": ("+1 h", "add/60"), "block": ("Block now", "block")}
        return [self._action(*table[w]) for w in which]

    async def send(self, kind: str, title: str, message: str, buttons: list[dict] | None = None,
                   priority: int = 3, tags: list[str] | None = None) -> None:
        s = self.db.settings()
        if not (s["ntfy_enabled"] and s["ntfy_topic"] and s["notify"].get(kind, True)):
            return
        payload = {"topic": s["ntfy_topic"], "title": title, "message": message, "priority": priority,
                   "tags": tags or ["tv"], "click": config.public_url()}
        if buttons:
            payload["actions"] = buttons[:3]
        try:
            r = await self.http.post(s["ntfy_url"].rstrip("/"), json=payload)
            r.raise_for_status()
        except httpx.HTTPError as e:
            log.warning("ntfy failed: %s", e)
