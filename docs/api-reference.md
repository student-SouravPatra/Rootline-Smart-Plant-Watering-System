# API Reference — Rootline

Base URL (local default): `http://localhost:8000`

All requests and responses use `application/json` (maximum request body: `8192` bytes).

## Authentication Model
- **Dashboard endpoints**: Require the `rootline_session` cookie (`HttpOnly; SameSite=Strict`; add `ROOTLINE_COOKIE_SECURE=1` behind HTTPS).
- **CSRF protection**: State-changing `POST`/`DELETE` requests check that the `Origin` header matches `Host` when present.
- **Device endpoint (`POST /api/reading`)**: Requires `X-Device-Key` matching `ROOTLINE_DEVICE_KEY` when that environment variable is set.
- **Rate limiting**: `POST /api/auth/login` allows `5` failed attempts per `60` seconds per client IP before returning `429`.

---

## Auth Endpoints

### `GET /api/auth/me`
Check session status and whether first-run setup is required.
```json
{ "authenticated": true, "username": "grower", "setup_required": false }
```

### `POST /api/auth/setup`
Creates the first account (only allowed when no users exist; returns `409` afterward).
- Body: `{"username": "grower", "password": "your-strong-password"}` (password min 8 chars)
- Response `200`: sets `rootline_session` cookie, returns `{"ok": true, "username": "grower"}`.

### `POST /api/auth/login`
Authenticates an existing account.
- Body: `{"username": "grower", "password": "..."}`
- Response `200`: sets `rootline_session` cookie.
- Errors: `401 invalid credentials`, `429 rate_limited`.

### `POST /api/auth/logout`
Deletes the current session token and clears the cookie.

---

## Plant & Monitoring Endpoints

### `GET /api/plants`
Returns all configured plants with latest moisture reading, derived status (`happy`, `thirsty`, `watering`, `offline`, `waiting`), and cooldown remaining.

### `POST /api/plants`
Creates a new plant.
- Body: `{"name": "Balcony Mint", "species": "Mentha spicata", "threshold": 40}`
- Response `201`: `{"ok": true, "id": "balcony-mint", "plants": [...]}`

### `DELETE /api/plants?plant=<id>`
Deletes a plant and its readings/history. Returns `400` if attempting to delete the last remaining plant.

### `GET /api/state?plant=<id>`
Returns full state for the selected plant:
```json
{
  "sim": true,
  "plant": { "id": "monstera", "name": "Monstera", "species": "Monstera deliciosa" },
  "plants": [],
  "threshold": 38,
  "auto": true,
  "readings": [[1700000000.0, 52.4, 0]],
  "safety": {
    "max_pump_seconds": 10,
    "cooldown_seconds": 60,
    "cooldown_remaining": 0,
    "blocked_reason": ""
  }
}
```

### `GET /api/history?plant=<id>&range=day|week`
Returns watering events, summary statistics (`watering_count`, `total_seconds`, `avg_moisture`, `min_moisture`, `max_moisture`), and 24 hourly buckets (`day`) or 7 daily buckets (`week`).

### `POST /api/water`
Queues a one-shot manual watering command for the selected plant (idempotent if already pending).
- Body: `{"plant_id": "monstera", "duration_seconds": 5}`
- Response `200`: `{"ok": true, "plant_id": "monstera", "duration_seconds": 5}`
- Error `429`: `{"error": "cooldown", "message": "...", "retry_after": 42}`

### `POST /api/settings`
Updates and persists per-plant settings in SQLite.
- Body (any subset): `{"plant_id": "monstera", "name": "...", "species": "...", "threshold": 40, "auto": true, "max_pump_seconds": 10, "cooldown_seconds": 60}`
- Clamped bounds: `threshold` 5–80%, `max_pump_seconds` 1–30s, `cooldown_seconds` 10–3600s.

---

## Device Telemetry Endpoint

### `POST /api/reading`
Headers: `Content-Type: application/json`, optional `X-Device-Key: <key>`
- Body: `{"plant_id": "monstera", "moisture": 42, "raw": 2400, "pump": false}`
- Optional when `pump=true`: `duration_seconds`, `trigger` (`"auto"` or `"manual"`).
- Rejects non-numeric, boolean, `NaN`/`Infinity`, `< 0`, `> 100` moisture or raw ADC `< 50` / `> 4045` with `400`.
- Response `200`:
```json
{
  "plant_id": "monstera",
  "threshold": 38,
  "auto": true,
  "water": false,
  "max_pump_seconds": 10,
  "cooldown_remaining": 0
}
```
