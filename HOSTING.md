# Hosting the MITM Portal – pick one option

All options run the same app. Data lives in `data/portal.db` plus the photos in `data/uploads/` (or under `DATA_DIR`). **Back up by copying both.**
**Before sharing beyond your own PC: change the admin password** (the portal shows a red warning until you do).
Faculty accounts start with password `faculty123` unless the admin sets another when adding them – tell faculty to change it
(Password tab) on first login.

## Settings (environment variables, all optional)
| Variable | Default | Meaning |
|---|---|---|
| `PORT` | 8000 | Port number |
| `HOST` | 0.0.0.0 | `127.0.0.1` = this PC only |
| `DATA_DIR` | ./data | Where portal.db is stored (use a persistent disk on servers) |
| `ADMIN_PASSWORD` | admin123 | Admin password for a *new* database |
| `TRUST_PROXY` | 0 | Set `1` behind a tunnel/proxy (real client IP + Secure cookies) |
| `SESSION_HOURS` | 12 | Auto-logout time |
| `CERT_FILE`, `KEY_FILE` | – | Serve HTTPS directly with your own certificate |

Windows example: `set PORT=9000` then `python app.py`.   Linux: `PORT=9000 python3 app.py`.
Security built in: salted password hashing, login lock-out (8 wrong tries → 5 min wait per IP), session expiry, upload size limit.

---
## Option 1 – Same Wi-Fi / college LAN (no internet needed)
1. Double-click `start_portal.bat` (Linux/Mac: `./start_portal.sh`).
2. If other devices cannot connect, right-click `open_firewall.bat` → Run as administrator (once).
3. Others open the `http://192.168.x.x:8000` address printed in the console.
Tip: give the host PC a fixed IP (router DHCP reservation) so the address never changes.

## Option 2 – Any network, private (Tailscale, free) – recommended for remote faculty
1. Install Tailscale (tailscale.com/download) on the host PC and sign in.
2. Install Tailscale on each faculty phone/laptop and sign in to the **same account** (or invite them to your tailnet).
3. Start the portal normally. Faculty open `http://<host-tailscale-IP>:8000` (shown in the Tailscale app, starts with 100.).
Not exposed to the public internet. The host PC must stay on.

## Option 3 – Public link via tunnel (temporary, no server)
1. Install **Cloudflare Tunnel** (`cloudflared`, developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads) or **ngrok** (ngrok.com).
2. Run `start_public_tunnel.bat` (Linux/Mac: `./start_public_tunnel.sh`). It starts the portal and prints a public `https://….trycloudflare.com` (or ngrok) address.
3. Share that link. It changes each time you restart; the host PC must stay on.
Change the admin password first. Stop the tunnel window to take the portal offline.

## Option 4 – Always-on server (college server / VPS / cloud)
**Docker** (any host with Docker):
```
docker build -t mitm-portal .
docker run -d --restart=always -p 8000:8000 -v mitm_data:/data -e ADMIN_PASSWORD=ChooseStrongOne mitm-portal
```
**Linux without Docker:** copy the folder to `/opt/mitm_portal`, `pip install openpyxl`, edit and install `mitm-portal.service`
(see the comments in that file).
**HTTPS + domain:** put it behind nginx/Caddy/Cloudflare (keep `TRUST_PROXY=1`), or set `CERT_FILE`/`KEY_FILE`.
Cloud hosts with a free tier (Render, Railway, Fly.io) work with the Dockerfile – attach a persistent volume mounted at `/data`,
otherwise the database is erased on every redeploy.
