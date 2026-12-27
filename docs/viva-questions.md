# Interview & Viva Questions — Rootline

Practical Q&A prepared so a B.Tech CSE student can clearly explain every part of Rootline.

---

### 1. Project Overview
**Q: What is Rootline in one sentence?**  
An IoT smart plant watering system where an ESP32 monitors soil moisture and controls a pump, a pure-Python server stores data in SQLite with safety limits and login security, and a mobile-first web dashboard lets you manage multiple plants.

**Q: What problem does it solve?**  
Manual watering is easy to forget, while dumb timer-based pumps can flood plants or run dry when a sensor fails. Rootline waters only when moisture is truly below a plant's target, validates sensor data, and enforces hard runtime and cooldown limits.

### 2. Hardware, ESP32 & Sensors
**Q: Why use a capacitive soil moisture sensor instead of a resistive one?**  
Resistive probes pass DC current through wet soil and corrode quickly. Capacitive sensors measure dielectric changes without exposed copper, so they last much longer.

**Q: Why connect the sensor to `GPIO34` on the ESP32?**  
`GPIO34` is an ADC1 pin. Unlike ADC2 pins, ADC1 works reliably while Wi-Fi is active on the ESP32.

**Q: What is an ADC reading and how do you calibrate it?**  
The ESP32 uses a 12-bit ADC, producing raw numbers from `0` to `4095`. Capacitive sensors read higher when dry and lower when wet. We record `DRY_RAW` and `WET_RAW` via Serial Monitor and map them linearly to `0–100%`.

**Q: Why use a relay instead of driving the pump from the ESP32?**  
An ESP32 GPIO pin safely outputs only a few milliamps at 3.3V, while a 5V mini pump draws much more current and creates inductive spikes. The relay isolates the low-power logic from the separate 5V pump supply.

**Q: What happens if a sensor wire disconnects?**  
A loose or shorted wire typically reads near `0` or `4095`. Both `device/plant.ino` and `server.py` reject raw values outside `50–4045` so a broken wire never triggers flooding.

### 3. Communication & Backend
**Q: Why HTTP instead of MQTT?**  
HTTP keeps the architecture minimal and beginner-friendly (zero broker setup). For dozens of devices or instant push commands, MQTT would scale better.

**Q: Why SQLite instead of PostgreSQL or MongoDB?**  
Rootline is designed for a home setup with low write volume. SQLite is built into Python's standard library, needs zero installation, stores everything in one file, and supports ACID transactions.

**Q: How does the server prevent SQL injection?**  
Every query uses parameterized placeholders (`?`) instead of string concatenation.

**Q: How are multiple plants kept isolated?**  
Each plant has its own row in the `plants` table (including `threshold`, `auto`, `max_pump_seconds`, `cooldown_seconds`, and `last_watered_at`). Both `readings` and `watering_events` include a `plant_id` column, and API routes filter by `plant_id`.

### 4. Security & Pump Safety
**Q: How are passwords stored securely?**  
Passwords are never stored in plain text. Each user gets a random 16-byte salt hashed with `PBKDF2-HMAC-SHA256` (`200,000` iterations) and compared using constant-time `hmac.compare_digest`.

**Q: How do sessions work?**  
After login, the server generates a cryptographically random 32-byte token (`secrets.token_urlsafe`), stores only its SHA-256 hash in SQLite with an expiration time, and sends the cookie with `HttpOnly; SameSite=Strict`.

**Q: What prevents brute-force logins and CSRF?**  
Failed logins are rate-limited to 5 attempts per 60 seconds per IP (`429`). State-changing requests use `SameSite=Strict` cookies and verify the `Origin` header matches `Host` (`403` on mismatch).

**Q: How is the ESP32 authenticated?**  
When `ROOTLINE_DEVICE_KEY` is configured on the server, `POST /api/reading` requires a matching `X-Device-Key` header verified with `hmac.compare_digest`.

**Q: How do pump safety and cooldown work?**  
Both firmware and backend enforce a hard maximum pump burst duration and a cooldown window between waterings. Even if Wi-Fi drops, the ESP32 turns the relay `OFF` immediately after its short bounded burst and boots with the relay `OFF`.

### 5. Testing, CI/CD & Limitations
**Q: How is the project tested?**  
Automated `unittest` tests cover sensor rejection, cooldowns, max pump clamping, settings persistence across restarts, day/week history, auth, login rate limiting, CSRF, expired sessions, device auth, DB migration, multi-plant isolation, and security headers. GitHub Actions runs the suite automatically on pushes and pull requests.

**Q: What are the current limitations?**  
- Single shared account model (no multi-user RBAC yet).
- HTTP polling every 3 seconds rather than WebSockets or MQTT.
- No water-tank empty level sensor yet.
- Designed for HTTPS via reverse proxy when exposed beyond a home LAN.

---

## Resume-Ready Project Description
> **Rootline — Intelligent Plant Watering System** | *ESP32, Arduino C++, Python, SQLite, HTML/CSS/JS, GitHub Actions*  
> Built a full-stack IoT plant monitoring and automated irrigation system featuring capacitive soil moisture sensing, relay-based pump control with hardware/server safety guardrails (max runtime, cooldown, invalid-ADC rejection), a zero-dependency Python/SQLite backend with salted PBKDF2 authentication, CSRF protection, login rate limiting, and optional ESP32 device-key auth, plus a responsive multi-plant dashboard with day/week history charts and automated CI testing.

## Portfolio-Ready Project Summary
**Rootline** is an end-to-end IoT smart irrigation platform connecting an ESP32 microcontroller, a pure-Python SQLite REST backend, and a mobile-first web dashboard. It focuses on **practical safety and security**: rejecting disconnected sensor readings, enforcing maximum pump runtime and cooldown windows, keeping relays safe during Wi-Fi drops, hashing passwords with PBKDF2, and isolating per-plant settings and watering history. A built-in demo simulator lets anyone explore the dashboard without physical hardware.
