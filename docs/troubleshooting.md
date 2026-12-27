# Troubleshooting — Rootline

| Symptom | Likely Cause | Fix |
|---|---|---|
| Dashboard says **"Server error"** | `server.py` is stopped or unreachable | Start `python server.py` and refresh `http://localhost:8000`. |
| Dashboard shows **"Sensor offline"** | No reading received in > 30 seconds | Check ESP32 power, Wi-Fi signal, `SERVER_URL` IP, and firewall rules for port `8000`. |
| `POST /api/reading` returns **`400`** | Raw ADC outside `50–4045` or moisture outside `0–100` | Check sensor wiring on `GPIO34` / `3V3` / `GND`; recalibrate `DRY_RAW` and `WET_RAW`. |
| `POST /api/reading` returns **`401`** | `X-Device-Key` mismatch or missing | Ensure `DEVICE_KEY` in `device/secrets.h` matches `ROOTLINE_DEVICE_KEY`. |
| **"Water now" shows Cooldown** | Safety cooldown timer is active | Wait for the countdown to finish, or adjust `Cooldown (s)` in the dashboard. |
| `429 Too many attempts` on login | Login rate limiter triggered | Wait up to 60 seconds and retry with the correct password. |
| `403 Cross-origin request blocked` | `Origin` header doesn't match server `Host` | Open the dashboard from the exact same URL/port serving `server.py`. |
| `secrets.h: No such file or directory` | Local secrets file not created | Copy `device/secrets.example.h` to `device/secrets.h` and fill in your values. |
| Pump runs inverted (ON when idle) | Active-high vs active-low relay module | Flip `RELAY_ON` and `RELAY_OFF` in `device/plant.ino`. |
| Readings stuck at `0%` or `100%` | `DRY_RAW` / `WET_RAW` not calibrated | Measure actual raw ADC values in dry and wet soil via Serial Monitor. |
