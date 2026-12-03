"""Entrypoint: serve HTTPS when a certificate is present (restart when certbot renews it), else HTTP."""
import asyncio
import logging
import os

import uvicorn

from . import config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("tvguard")


def _cert_state() -> tuple:
    return (os.path.exists(config.CERT_FILE) and os.path.exists(config.KEY_FILE), os.path.realpath(config.CERT_FILE))


async def _watch_cert(server: uvicorn.Server) -> None:
    """Restart (Docker brings us back) when a certificate first appears or certbot renews it,
    so HTTPS switches on by itself and renewed certificates are loaded."""
    before = _cert_state()
    while True:
        await asyncio.sleep(60)
        if _cert_state() != before:
            log.info("certificate appeared or was renewed, restarting to load it")
            server.should_exit = True
            return


async def main() -> None:
    tls = {"ssl_certfile": config.CERT_FILE, "ssl_keyfile": config.KEY_FILE} if config.HTTPS else {}
    cfg = uvicorn.Config("tvguard.web:app", host="0.0.0.0", port=config.PORT, proxy_headers=False,
                         log_level="warning", **tls)
    server = uvicorn.Server(cfg)
    if config.PUBLIC_HOSTNAME:
        asyncio.create_task(_watch_cert(server))
        if not config.HTTPS:
            log.warning("no certificate for %s yet — serving plain HTTP until certbot has one",
                        config.PUBLIC_HOSTNAME)
    if not (config.LAN_IP or config.PUBLIC_HOSTNAME):
        log.warning("set LAN_IP in .env so the QR code and links point at this machine")
    log.info("serving %s", config.public_url())
    await server.serve()


if __name__ == "__main__":
    asyncio.run(main())
