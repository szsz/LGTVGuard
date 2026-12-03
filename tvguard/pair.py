"""One-off TV pairing: `python -m tvguard.pair <tv-ip>` — accept the prompt on the TV."""
import asyncio
import os
import sys

from aiowebostv import WebOsClient

from . import config
from .db import DB


async def main(host: str) -> None:
    db = DB(os.path.join(config.DATA_DIR, "tvguard.db"))
    client = WebOsClient(host, db.get("tv_client_key"), connect_timeout=10)
    print(f"Connecting to {host} — if the TV asks to allow the connection, press OK on the remote…")
    await client.connect()
    db.put("tv_client_key", client.client_key)
    db.put("tv_host", host)
    print("Paired. Current app:", client.tv_state.current_app_id, "| on:", client.tv_state.is_on)
    await client.send_message("tvguard is connected 👍")
    await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
