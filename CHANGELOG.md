# Changelog

All notable changes to Rootline are documented in this file.

## [1.0.0] - 2026-12-27
### Added
- Pump safety guardrails: max pump run time, cooldown timer (`429`), invalid moisture & raw ADC (`50–4045`) rejection, safe Wi-Fi-drop relay handling.
- Pure-Python (`http.server` + `sqlite3`) backend with persistent per-plant settings and lightweight schema migration for `plant_id`.
- Day (24h) and Week (7d) watering history API and visualization with summary stats and event log.
- First-run setup and login with salted PBKDF2-HMAC-SHA256 password hashing, `HttpOnly; SameSite=Strict` session cookies, login rate limiting, CSRF `Origin` checks, `Content-Security-Policy` header, and optional `X-Device-Key` ESP32 authentication.
- Multi-plant management (create, switch, configure, delete with last-plant protection).
- Mobile-first dashboard with animated plant pot visual, 5 clear states, light/dark mode, keyboard accessibility, and demo simulation mode.
- Automated `unittest` suite (21 tests) and GitHub Actions CI matrix workflow.
- Project documentation (`docs/`), `SECURITY.md`, `CONTRIBUTING.md`, and MIT `LICENSE`.
