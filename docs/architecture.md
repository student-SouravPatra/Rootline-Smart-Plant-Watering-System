# Architecture — Rootline Smart Plant Watering System

Rootline uses a simple, zero-dependency, three-layer architecture so every component is easy to read, test, and explain.

```mermaid
flowchart LR
  subgraph Hardware["Field Hardware (ESP32)"]
    S[Capacitive Moisture Sensor<br/>GPIO34 / ADC]
    E[ESP32 Firmware<br/>device/plant.ino]
    R[5V Active-Low Relay<br/>GPIO26]
    P[5V Mini Water Pump<br/>Separate Supply]
    S --> E
    E --> R --> P
  end

  subgraph Backend["Server (Python 3 stdlib)"]
    A[ThreadingHTTPServer<br/>server.py]
    SIM[Demo Simulator Thread<br/>SIM=1 only]
    DB[(SQLite Database<br/>plant.db)]
    A <--> DB
    SIM --> DB
  end

  subgraph Frontend["Web Client"]
    W[Single-File Dashboard<br/>web/index.html]
  end

  E <-->|HTTP POST /api/reading<br/>X-Device-Key| A
  W <-->|HTTP JSON + HttpOnly Cookie<br/>Every 3s poll| A
```

## Components

### 1. Field Firmware (`device/plant.ino`)
- Samples the capacitive soil moisture sensor 5 times and averages to reduce ADC noise.
- Rejects raw ADC readings outside `50–4045` (shorted or disconnected wire) before mapping to `0–100%`.
- Initializes the relay `OFF` on boot and bounds every pump activation to `min(maxPumpMs, 2000ms)` with a local cooldown timer.
- Sends readings and receives target threshold, auto-mode, and one-shot manual water commands via `POST /api/reading`.
- Reconnects automatically if Wi-Fi drops; never leaves the pump running when offline.

### 2. Backend Server (`server.py`)
- Pure Python 3 standard library (`http.server`, `sqlite3`, `hashlib`, `hmac`, `secrets`, `threading`).
- Enforces server-side validation, pump runtime limits, cooldowns, CSRF `Origin` checks, login rate limiting, salted PBKDF2 password hashing, and optional `X-Device-Key` authentication.
- Supports both live hardware mode (`SIM=0`) and demo simulation mode (`SIM=1`), storing simulated and hardware rows separately via the `sim` flag.

### 3. Database Schema (SQLite)
| Table | Columns | Purpose |
|---|---|---|
| `plants` | `id`, `name`, `species`, `threshold`, `auto`, `max_pump_seconds`, `cooldown_seconds`, `last_watered_at`, `created_at` | Per-plant configuration & safety timers |
| `readings` | `t`, `m`, `pump`, `sim`, `plant_id` | Time-series moisture readings & pump state |
| `watering_events` | `id`, `t`, `duration_seconds`, `trigger`, `moisture_before`, `sim`, `plant_id` | Watering log for day/week history |
| `users` | `username`, `salt`, `pw_hash`, `created_at` | Salted PBKDF2-HMAC-SHA256 user accounts |
| `sessions` | `token_hash`, `username`, `expires_at` | SHA-256 hashed session tokens with expiry |

### 4. Web Dashboard (`web/index.html`)
- Mobile-first single-file HTML/CSS/JS dashboard with zero build step and zero external CDN dependencies.
- Renders an animated plant pot hero visual reflecting 5 distinct states: `happy`, `thirsty`, `watering`, `sensor offline`, and `server error` (plus `waiting`).
- Supports light/dark mode, keyboard navigation, `aria-live` status updates, multi-plant tabs, safety controls, and day/week history charts.

## Safety & Fault-Tolerance Flow
```mermaid
flowchart TD
  R[Sensor Read] --> V{Raw ADC in<br/>50..4045?}
  V -- No --> B[Block Pump & Log Warning]
  V -- Yes --> C{Cooldown<br/>Elapsed?}
  C -- No --> B2[Block Pump & Return 429]
  C -- Yes --> T{Manual Request OR<br/>Auto & Moisture < Target?}
  T -- No --> I[Keep Pump OFF]
  T -- Yes --> RUN[Run Bounded Burst<br/>Relay ON -> Delay -> Relay OFF]
  RUN --> LOG[Save Event & Reset Cooldown]
```
