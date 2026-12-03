<h1 align="center">📺 LGTVGuard</h1>

<p align="center"><b>Calm, fair screen time for your LG TV.</b><br>
One hour a day, counted only while something is actually playing,<br>
with friendly warnings and a parent page on your phone.</p>

<p align="center">
  <img src="docs/screenshots/tv-warning.png" width="720" alt="A warning on the TV: 5 minutes of TV time left today">
</p>

**No more "just one more episode" arguments.** LGTVGuard keeps track of how long the TV has really
been watched today. It warns the children well before time runs out, and stops the TV kindly when
the time is up: the video pauses, and a friendly screen tells everyone that TV time is over for
today. Parents stay in control from their phone. Extra time for a movie night takes one tap, and
"no more TV today" takes one more.

- **Fair counting.** Only minutes when a video actually plays count. Paused films, the home screen
  and the screensaver don't.
- **No surprises.** On-screen reminders at 25, 10, 5 and 1 minutes left.
- **A gentle stop.** The video pauses and a "time is up" screen appears, with a QR code that takes
  a parent straight to the controls.
- **Parents decide, from anywhere in the house.** Add 15 minutes, allow a movie night, or end TV for
  today, from your phone or from the TV with a PIN.
- **See where the time goes.** A daily timeline shows which app was used and when.
- **Private by design.** Runs entirely on your home network, with no cloud, no account and no
  tracking. Your data stays on your own computer.

## How an evening looks

<table>
<tr>
<td width="50%" valign="top">
<b>1. Watching</b><br>
The children watch YouTube, Netflix or Disney+ as usual. LGTVGuard counts only while a video plays.<br><br>
<b>2. A heads-up before the end</b><br>
At 25, 10, 5 and 1 minutes left, a short message appears in the corner of the TV. Nobody is cut
off mid-scene without warning.
</td>
<td width="50%"><img src="docs/screenshots/tv-warning.png" alt="Warning message over a playing video (illustration)"><br><sub>Illustration of the on-screen message</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/tv-time-up.png" alt="Time is up screen with QR code"></td>
<td width="50%" valign="top">
<b>3. Time is up</b><br>
The video pauses and this screen appears. Opening another app brings it back.<br><br>
<b>4. "Can we finish the episode?"</b><br>
A parent scans the QR code, or opens the page that's already on their phone, and adds 15 minutes.
The TV goes straight back to the paused show.
</td>
</tr>
</table>

## The parent page

<table>
<tr>
<td width="33%"><img src="docs/screenshots/phone.png" alt="Parent page on a phone"><br><sub><b>Today at a glance:</b> used and remaining time, one-tap extra time, block now, unlimited today.</sub></td>
<td width="33%"><img src="docs/screenshots/history-phone.png" alt="History on a phone"><br><sub><b>History:</b> minutes per day by app, and a timeline of what was watched when.</sub></td>
<td width="33%"><img src="docs/screenshots/phone-settings.png" alt="Settings on a phone"><br><sub><b>Settings:</b> minutes per weekday, warning times, and an invite link for the other parent.</sub></td>
</tr>
</table>

### On the big screen too

The same controls on the TV, operated with the remote. Every change needs the parent PIN, which
the TV never remembers.

<table>
<tr>
<td width="50%"><img src="docs/screenshots/tv-parent.png" alt="Parent page on the TV"></td>
<td width="50%"><img src="docs/screenshots/tv-pin.png" alt="PIN pad on the TV"></td>
</tr>
</table>

### History, in detail

<p align="center"><img src="docs/screenshots/history-desktop-dark.png" width="720" alt="History page: stacked minutes per day by app, timeline, per-app table"></p>

## How it works

LGTVGuard is a small service you run in Docker on any always-on computer at home, such as a PC, a
Raspberry Pi or a NAS. It connects to the TV through LG's built-in local control interface, the
same one the LG ThinQ app uses. You approve it once on the TV with the remote. From then on it can
see which app is open and whether a video is playing, show messages, pause playback and open the
"time is up" screen. Nothing needs to be installed on the TV, and nothing leaves your home network.

> *Screenshots show demo data. The TV warning picture is an illustration: the real message uses the
> TV's own notification style.*
>
> *LGTVGuard is an independent project and is not affiliated with or endorsed by LG Electronics.
> "LG" and "webOS" are trademarks of their respective owners.*

---

## Setup

### What you need

- An **LG webOS TV** (2018 or newer), connected to your home network by cable or Wi-Fi.
- A computer that is **always on, in the same home network**, with **Docker** and Docker Compose,
  for example a Linux PC, a Raspberry Pi or a NAS.
- *Optional, for HTTPS:* a domain managed by **Cloudflare** (the free plan is enough).

### 1. Give the TV and the computer fixed IP addresses

In your router, create a **DHCP reservation** (also called "fixed IP" or "static lease") for:

- **the TV**, for example `192.168.1.50`. tvguard finds the TV only by this address.
- **the computer running tvguard**, for example `192.168.1.10`. Phones and the TV open the parent
  page at this address.

The router's client list shows the TV, usually named "LG" or "webOS TV".

### 2. Prepare the TV

On the TV, switch on the setting that allows control from the network. It's called **"LG Connect
Apps"** or **"Mobile TV On"** / **"TV On With Mobile"**, depending on the model, and is usually under
**Settings → General → Devices → External Devices** (or **Settings → Network**).

Recommended: switch on **LG's own lock PIN** under **Settings → General → Safety** (called
"Parental Controls" or "Locks" on some models; the default PIN is often `0000`, so change it).
With it on, the TV asks for the PIN before a **factory reset**, which would delete the pairing, and
you can lock individual apps and inputs. Be aware of two limits:

- The TV's **network and device-connection settings usually can't be locked**, so a determined
  child could still switch off "LG Connect Apps". The parent page then shows the TV as "not
  reachable", so you'll notice.
- **Don't lock the Web Browser app.** LGTVGuard opens its "time is up" screen in it.

### 3. Configure

```sh
git clone https://github.com/szsz/LGTVGuard.git
cd LGTVGuard
cp .env.example .env
chmod 600 .env
nano .env        # or any editor
```

`.env.example` explains every setting. The four you must fill in:

| Setting | Example | Meaning |
|---|---|---|
| `TV_HOST` | `192.168.1.50` | the TV's fixed IP from step 1 |
| `LAN_IP` | `192.168.1.10` | this computer's fixed IP from step 1 |
| `TVGUARD_PIN` | `4821` | parent PIN, 4–8 digits (used on the first start; change it later in Settings) |
| `TZ` | `Europe/Budapest` | your time zone, for the 04:00 daily reset |

**Choose HTTP or HTTPS:**

- **No domain (simplest):** leave `PUBLIC_HOSTNAME` and `CLOUDFLARE_API_TOKEN` **empty**. The page
  is at `http://LAN_IP:8443`, for example `http://192.168.1.10:8443`. Everything works; the
  connection inside your home network just isn't encrypted.
- **HTTPS with your own domain:** fill in both. See [HTTPS with a domain](#https-with-a-domain).

### 4. Start

```sh
docker compose up -d --build
docker logs tvguard          # shows the address it is serving on
```

Open the address from the log on your phone, for example `http://192.168.1.10:8443`.

If the log says `TVGUARD_PIN is empty`, put a PIN in `.env` and run `docker compose up -d` again.

### 5. Pair the TV (once)

1. Switch the TV on.
2. On the parent page, open **⚙️ Settings**, enter the PIN and press **Pair TV**.
3. A prompt appears on the TV asking to allow the connection. Press **OK / Allow** with the remote.
4. The TV shows "tvguard is connected 👍".

### 6. Switch on enforcement

tvguard starts in **log-only mode**: it counts viewing but never interrupts the TV. Watch for a day
and check that the counting looks right. Then go to **⚙️ Settings**, tick **Enforce**, and **Save**.

In Settings you can also change the daily minutes per weekday, the reset hour, the warning times,
whether live TV / HDMI counts, and the PIN.

### 7. Set up the phones

- **Your phone:** on the parent page, press any parent button (for example "+15 min"), enter the
  PIN and leave **"Remember on this phone"** ticked. It won't ask again.
- **Other parents:** in **⚙️ Settings → Invite link**, press **Copy / share link** and send it to
  them privately. Opening it once logs their phone in without the PIN. Anyone with the link gets
  parent access, so keep it away from the children.
- **Removing access:** "Forget PIN on this phone" logs out one phone. **Changing the PIN logs out
  all phones.** **New link** in Settings cancels the invite link, but phones that already joined
  stay logged in.

### 8. Optional: the parent page on the TV

Open `http://LAN_IP:8443/tv` (or `https://PUBLIC_HOSTNAME:8443/tv`) in the TV's **web browser** and
use **"Add to Home"** to pin it. Parents can then add time from the sofa with the remote; the TV
always asks for the PIN.

---

## HTTPS with a domain

You need a domain on Cloudflare. tvguard's own address then becomes, for example,
`https://tv.example.com:8443`. The address only works inside your home network.

1. **DNS record:** in Cloudflare DNS, add an **A record** `tv.example.com` → your `LAN_IP`, with
   proxy status **DNS only** (grey cloud).
2. **API token:** in Cloudflare, go to **My Profile → API Tokens → Create Token**, choose the
   **"Edit zone DNS"** template, and under *Zone Resources* select only your domain.
3. **`.env`:** set `PUBLIC_HOSTNAME=tv.example.com` and `CLOUDFLARE_API_TOKEN=<the token>`.
4. **Start:** `docker compose up -d`. The `tvguard-certbot` container gets a free Let's Encrypt
   certificate (about a minute) and renews it automatically. tvguard switches to HTTPS on its own
   once the certificate is there. Check progress with `docker logs tvguard-certbot`.
5. **If the name doesn't resolve at home:** many routers block public names that point to home
   addresses ("DNS rebind protection"). Add a **local DNS record** `tv.example.com` → `LAN_IP` in
   your router. On UniFi, it's under Settings → Routing → DNS / Policy Table.

To go back to plain HTTP, empty both settings, delete the `certs/` folder and run
`docker compose up -d`.

---

## Day-to-day

| Task | Where |
|---|---|
| See used / remaining time | parent page, or `/tv` on the TV |
| Give extra time today | **+15 / +30 / +1 h** or a custom number (negative takes time away) |
| Stop the TV now | **⛔ Block now** (no PIN needed) |
| No limit today | **Unlimited today** |
| Undo a manual block or unlimited | **Back to normal** |
| See what was watched | **Timeline & apps →** (`/history`) |

---

## Troubleshooting

| Problem | What to check |
|---|---|
| Page says "TV off / not reachable" | TV switched off or in deep standby; `TV_HOST` wrong; the TV's IP changed (step 1); "LG Connect Apps" switched off (step 2). |
| Pairing lost (for example after a TV reset) | Settings → **Pair TV** again, and accept on the TV. |
| QR code or invite link points to the wrong address | Check `LAN_IP` (and `TVGUARD_PORT`), then `docker compose up -d`. |
| HTTPS doesn't start | `docker logs tvguard-certbot`: token permissions, domain spelling, DNS record. |
| Forgot the PIN | Stop tvguard, delete `data/tvguard.db` (this also deletes history and pairing), set `TVGUARD_PIN`, start again and pair the TV again. |

## Limits

- **Only counts and stops the TV itself.** Downloaded videos, USB sticks and game consoles on HDMI
  are stopped only if "count live TV / HDMI" is on.
- **The pairing can be removed** by someone with access to the TV's settings. The page then shows
  the TV as not reachable. LG's parental-lock PIN (step 2) prevents this.
- **Phone notifications (ntfy)** are built in but off by default. Turn them on in Settings and
  subscribe to the shown topic in the ntfy app.

---

## Development

| File | Purpose |
|---|---|
| `tvguard/policy.py` | budget, modes, viewing detection (pure functions, unit-tested) |
| `tvguard/monitor.py` | control loop every 5 s (and on TV events): read TV → count → decide → enforce → warn |
| `tvguard/lgtv.py` | LG webOS link: power/app/play state, messages, pause, open page, launch app |
| `tvguard/web.py` | HTTP API, PIN and invite link, pages, history API |
| `tvguard/notify.py` | ntfy push notifications |
| `tvguard/static/` | phone page, TV page, "time is up" page, history page |
| `certbot/run.sh` | issues and renews the HTTPS certificate when configured |

All state lives in `data/tvguard.db` (SQLite): settings, PIN hash, TV pairing key, usage, history.

```sh
python -m pytest tests
```

## License

[MIT](LICENSE)
