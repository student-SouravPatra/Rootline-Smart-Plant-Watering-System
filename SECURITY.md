# Security Policy

## Supported Version
`v1.0.0` (active `main` branch).

## Security Controls Built Into Rootline
- **Password storage**: Salted `PBKDF2-HMAC-SHA256` (`200,000` iterations), verified with `hmac.compare_digest`.
- **Sessions**: Random 32-byte tokens stored as SHA-256 hashes in SQLite with expiration; cookies set `HttpOnly; SameSite=Strict` (and `; Secure` when `ROOTLINE_COOKIE_SECURE=1`).
- **CSRF & Headers**: `Origin` vs `Host` verification on state-changing requests, `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: same-origin`.
- **Rate limiting**: Per-IP failed login throttling (`429`).
- **Device auth**: Optional `X-Device-Key` verification via `ROOTLINE_DEVICE_KEY` environment variable (constant-time compare).
- **SQL safety**: Parameterized queries everywhere; request body capped at `8192` bytes.
- **No committed secrets**: Local DB, `.env`, and `device/secrets.h` are excluded via `.gitignore`.

## Reporting a Vulnerability
If you find a security issue, please open a private security advisory on GitHub (do **not** post real credentials, keys, or exploit details publicly).
