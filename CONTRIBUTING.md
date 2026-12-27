# Contributing to Rootline

Thanks for your interest in improving Rootline!

## Local Setup
```bash
python server.py
```
Open `http://localhost:8000` to run in demo mode (`SIM=1`).

## Running Tests & Checks
```bash
python -m py_compile server.py tests/test_server.py
python -m unittest discover -s tests -v
```

## Guidelines
1. Keep the backend zero-dependency (Python 3 standard library only).
2. Never commit `plant.db`, `.env`, `device/secrets.h`, passwords, Wi-Fi details, or API keys.
3. Add or update automated tests for every behavior change.
4. Keep changes focused, readable, and easy to explain.
5. Open a pull request against `main` — GitHub Actions must pass before merging.
