# Deployment Guide — Rootline (Render)

Rootline uses **only the Python 3 standard library**, so it deploys on Render with zero build step and zero external packages.

## Render Free-Tier Architecture
- Blueprint file: [`render.yaml`](../render.yaml)
- Runtime: `python` (Python `3.12.8`)
- Start command: `python server.py` (binds to `0.0.0.0:$PORT`)
- Health check: `GET /health` → `{"status": "ok", "mode": "demo"}`

> **Important Free-Tier Storage Limitation:** Render's **Free** web service plan uses an **ephemeral filesystem**. Any data written to `/tmp/rootline.db` resets when the service restarts or redeploys. For persistent real-hardware storage across redeploys, you must either upgrade to a Render paid plan with a Persistent Disk (and point `ROOTLINE_DB` to the mount path, e.g. `/var/data/plant.db`) or run `server.py` locally/on a Raspberry Pi with a local SQLite file.

## Step-by-Step Deployment on Render
1. Push this repository to GitHub (`student-SouravPatra/rootline-smart-plant-watering-system`).
2. Sign in to [Render](https://render.com) and click **New → Blueprint**.
3. Select the repository — Render detects `render.yaml` automatically.
4. Set the three secret environment variables (marked `sync: false`):
   - `ROOTLINE_USER` — your chosen administrator username
   - `ROOTLINE_PASSWORD` — strong password (8+ characters)
   - `ROOTLINE_DEVICE_KEY` — random key for ESP32 authentication (keep private)
5. Click **Apply** and wait for `GET /health` to turn green.

## Security Defaults in Production
When `RENDER` or `ROOTLINE_ENV=production` is set:
- `ROOTLINE_ALLOW_WEB_SETUP` defaults to `0` — public visitors **cannot** claim the admin account via `/api/auth/setup` (`403`).
- `ROOTLINE_COOKIE_SECURE=1` — session cookies are sent only over HTTPS.
- `ROOTLINE_PUBLIC_DEMO=1` — visitors can click **Explore live demo (read-only)** to view 3 isolated simulated plants without ever touching the database, settings, or a physical pump.
- Unexpected server errors return generic `500 {"error": "internal server error"}` without leaking tracebacks or paths.

## Safe SQLite Backups
Create a consistent online backup at any time (even while `server.py` is running):
```bash
python server.py --backup backups/rootline-backup.db
```

## Connecting Real ESP32 Hardware to Cloud HTTPS
1. Keep **real hardware** off the public demo service — deploy a dedicated private instance with `SIM=0` and `ROOTLINE_PUBLIC_DEMO=0` (plus persistent storage).
2. Set `SERVER_URL` in `device/secrets.h` to `https://<your-domain>/api/reading`.
3. Paste the server's **PEM root CA certificate** into `ROOT_CA_CERT` inside `device/secrets.h` so `WiFiClientSecure` validates TLS certificates properly. Never use `setInsecure()`.
4. Set `DEVICE_KEY` in `device/secrets.h` to match `ROOTLINE_DEVICE_KEY`.
