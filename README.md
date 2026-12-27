# Rootline — Intelligent Plant Watering System

An intelligent IoT-based plant watering system featuring an ESP32, a zero-dependency Python backend, SQLite persistence, automated safety guardrails, secure session and device authentication, and a calm mobile-first multi-plant web dashboard.

![Tests](https://github.com/student-SouravPatra/rootline-smart-plant-watering-system/actions/workflows/test.yml/badge.svg)
![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue.svg)

---

## Dashboard Preview

![Rootline Desktop Dashboard (Light Mode)](docs/images/dashboard-light.png)

| Dark Mode & Week History | Mobile Responsive | Login Screen |
|---|---|---|
| ![Dark Mode Dashboard](docs/images/dashboard-dark.png) | ![Mobile Dashboard](docs/images/mobile.png) | ![Login Screen](docs/images/login.png) |

---

## Problem & Solution
- **Problem:** Houseplants dry out when watering is forgotten, while simple timer-based pumps can overwater or flood if a sensor wire disconnects or drifts.
- **Solution:** Rootline measures soil moisture using a capacitive sensor, validates every reading on both the ESP32 and server, enforces maximum pump run time and watering cooldowns, keeps the relay safe if Wi-Fi drops, and gives you a responsive dashboard to monitor and control multiple plants safely.

## Verified Features
- **Pump safety & validation:** Maximum pump duration (`1–30s`), watering cooldown (`10–3600s`, returns HTTP `429`), strict moisture validation (`0–100%`, rejects `NaN`/booleans), and disconnected raw ADC rejection (`50–4045`).
- **Wi-Fi-drop safety:** Relay starts `OFF` on boot and immediately returns `OFF` after each bounded watering burst regardless of network status.
- **Multiple plants:** Create, switch, configure, and delete plants independently with isolated settings, readings, watering history, and cooldown timers.
- **Live plant pot dashboard:** Mobile-first terracotta pot visual with animated water level, dashed target line, and clear states (`happy`, `thirsty`, `watering`, `sensor offline`, `server error`, `waiting`).
- **Watering history:** Day (24h hourly) and Week (7d daily) views with watering counts, total pump time, average moisture, chart, and event log.
- **Saved settings:** Per-plant thresholds, auto mode, max pump time, and cooldown persist in SQLite across restarts.
- **Security:** First-run setup UI (locked after initialization), salted `PBKDF2-HMAC-SHA256` passwords, `HttpOnly; SameSite=Strict` hashed session cookies, login rate limiting (`429`), CSRF `Origin` checks (`403`), `Content-Security-Policy` headers, and optional `X-Device-Key` auth for ESP32 devices.
- **Demo simulator:** Run the entire web app locally with simulated readings—no hardware required.
- **Accessibility & themes:** Light/dark mode toggle, `:focus-visible` keyboard outlines, `aria-live` updates, and `prefers-reduced-motion` support.
- **Zero Python dependencies:** Pure Python 3 standard library.

## Technology Stack
| Layer | Technology |
|---|---|
| Firmware | ESP32, Arduino C++, ArduinoJson (v7) |
| Backend | Python 3 stdlib (`http.server`, `sqlite3`, `hashlib`, `hmac`, `secrets`) |
| Database | SQLite (`plant.db`, gitignored) |
| Frontend | Single-file HTML5, CSS3, Vanilla JavaScript |
| Testing & CI | Python `unittest`, GitHub Actions (Python 3.11 / 3.12 / 3.13) |

## System Architecture
```mermaid
flowchart LR
  S[Capacitive Moisture Sensor<br/>GPIO34] --> E[ESP32 Firmware<br/>device/plant.ino]
  E --> R[5V Relay<br/>GPIO26] --> P[5V Mini Pump]
  E <-->|HTTP JSON + X-Device-Key| A[Python Server<br/>server.py]
  A <--> D[(SQLite Database)]
  A <--> W[Web Dashboard<br/>web/index.html]
```
See [docs/architecture.md](docs/architecture.md) for full details and safety flowcharts.

## Quick Start (Demo Mode — Under 5 Commands)
```bash
git clone https://github.com/student-SouravPatra/rootline-smart-plant-watering-system.git
cd rootline-smart-plant-watering-system
python server.py
```
Open `http://localhost:8000` and complete the first-time account setup (password 8+ characters). Demo mode seeds **Monstera** and **Kitchen Basil** automatically.

## Hardware Requirements & Wiring
- **Parts:** ESP32 dev board, capacitive soil moisture sensor, 1-channel 5V relay, 5V mini pump, silicone tubing, water reservoir, separate 5V pump power supply, jumper wires.
- **Calibration & upload:** Full steps in [docs/hardware-setup.md](docs/hardware-setup.md).

| Part Pin | Connect To |
|---|---|
| Sensor `VCC` / `GND` / `AOUT` | ESP32 `3V3` / `GND` / `GPIO34` |
| Relay `VCC` / `GND` / `IN` | `5V` / `GND` / `GPIO26` |
| Separate 5V Pump Supply `+` | Relay `COM` |
| Relay `NO` | Pump `+` |
| Pump `-` | Separate 5V Pump Supply `-` |

> Never power the pump directly from an ESP32 pin. Keep water away from electronics.

To run with physical hardware:
```powershell
$env:SIM="0"; $env:ROOTLINE_DEVICE_KEY="your-random-key"; python server.py
```

## API & Database Summary
- Full endpoint documentation: [docs/api-reference.md](docs/api-reference.md)
- SQLite tables: `plants`, `readings`, `watering_events`, `users`, `sessions` (all queries parameterized; lightweight auto-migration adds `plant_id` for older DBs).

## Repository Structure
```text
rootline-smart-plant-watering-system/
├── .github/workflows/test.yml   # GitHub Actions CI matrix (Python 3.11–3.13)
├── device/
│   ├── plant.ino                # ESP32 firmware with safety limits & Wi-Fi reconnect
│   └── secrets.example.h        # Template for local credentials (secrets.h ignored)
├── docs/
│   ├── images/                  # Real captured screenshots (light, dark, mobile, login)
│   ├── architecture.md
│   ├── api-reference.md
│   ├── hardware-setup.md
│   ├── troubleshooting.md
│   └── viva-questions.md        # Interview Q&A, resume & portfolio summaries
├── tests/test_server.py         # Automated backend & security regression suite (21 tests)
├── web/index.html               # Mobile-first dashboard
├── server.py                    # Zero-dependency HTTP server + SQLite storage
├── SECURITY.md
├── CONTRIBUTING.md
├── CHANGELOG.md
├── LICENSE
└── .gitignore
```

## Testing & CI
```bash
python -m py_compile server.py tests/test_server.py
python -m unittest discover -s tests -v
```
GitHub Actions runs syntax checks and all 21 automated tests on every push and pull request to `main` across Python `3.11`, `3.12`, and `3.13`.

## Troubleshooting, Security & Deployment
- Deployment guide (Render Blueprint, free-tier storage notes, backups): [docs/deployment.md](docs/deployment.md)
- Health check endpoint: `GET /health` → `{"status": "ok", "mode": "demo" | "live"}`
- Common issues and fixes: [docs/troubleshooting.md](docs/troubleshooting.md)
- Security model & reporting: [SECURITY.md](SECURITY.md)
- Interview & viva prep: [docs/viva-questions.md](docs/viva-questions.md)

## Known Limitations
- Designed for a trusted home LAN over HTTP; place behind HTTPS with `ROOTLINE_COOKIE_SECURE=1` for external access.
- Single shared account model (no multi-user RBAC yet).
- HTTP polling every 3 seconds (MQTT would scale better for large device fleets).
- No water-tank empty level sensor yet.
- ESP32 firmware has been compile-verified with `arduino-cli` (`esp32:esp32:esp32`), but not physically wired/tested on live soil/pump hardware inside this environment.

## Roadmap
- [x] Pump safety guardrails, invalid-reading rejection, Wi-Fi-drop safety
- [x] Persistent per-plant settings & database migration
- [x] Day and week watering history charts
- [x] Secure login, rate limiting, CSRF checks, and device key auth
- [x] Multi-plant management & responsive light/dark dashboard
- [x] 21 automated tests & GitHub Actions CI matrix
- [ ] Water reservoir empty sensor & alert
- [ ] Weather forecast pause (skip watering before rain)
- [ ] Optional MQTT transport for larger deployments

## Contributing & License
Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).  
Released under the [MIT License](LICENSE).

## Author
**Sourav Patra**
- GitHub: [github.com/student-SouravPatra](https://github.com/student-SouravPatra)
- Portfolio: [student-souravpatra.github.io/portfolio](https://student-souravpatra.github.io/portfolio/)
- LinkedIn: [linkedin.com/in/souravpatra-aiml](https://www.linkedin.com/in/souravpatra-aiml/)
