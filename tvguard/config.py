"""Environment configuration (deployment facts and secrets)."""
import os

# The TV's address on the LAN (give it a fixed IP / DHCP reservation on the router).
TV_HOST = os.environ.get("TV_HOST", "").strip()

# Address of the machine running tvguard, as phones and the TV reach it on the LAN.
LAN_IP = os.environ.get("LAN_IP", "").strip()

# Optional domain name pointing at LAN_IP. With a certificate for it in CERT_DIR the page is
# served over HTTPS; without a domain (or without a certificate) it is plain HTTP on LAN_IP.
PUBLIC_HOSTNAME = os.environ.get("PUBLIC_HOSTNAME", "").strip()

INITIAL_PIN = os.environ.get("TVGUARD_PIN", "")
PORT = int(os.environ.get("TVGUARD_PORT", "8443"))
DATA_DIR = os.environ.get("TVGUARD_DATA", "/data")
CERT_DIR = os.environ.get("TVGUARD_CERT_DIR", f"/etc/letsencrypt/live/{PUBLIC_HOSTNAME or '-'}")
POLL_SECONDS = float(os.environ.get("TVGUARD_POLL_SECONDS", "5"))

CERT_FILE = os.path.join(CERT_DIR, "fullchain.pem")
KEY_FILE = os.path.join(CERT_DIR, "privkey.pem")
HTTPS = bool(PUBLIC_HOSTNAME) and os.path.exists(CERT_FILE) and os.path.exists(KEY_FILE)


def public_url() -> str:
    """Base URL used in links tvguard hands out (QR code, invite link, the TV's 'time is up' page)."""
    host = PUBLIC_HOSTNAME if (HTTPS or not LAN_IP) and PUBLIC_HOSTNAME else (LAN_IP or "localhost")
    return f"{'https' if HTTPS else 'http'}://{host}:{PORT}"
