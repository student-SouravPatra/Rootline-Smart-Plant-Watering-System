"""Rootline: smart plant watering server (Steps 1-5 complete).

1. Safety: max pump run time, cooldown, reject invalid/disconnected sensor readings
2. Saved settings: stored per-plant in SQLite and reloaded on restart
3. Watering history: day (24h) and week (7d) views with summary stats & buckets
4. Secure login: salted PBKDF2 password hashes + HttpOnly SameSite=Strict sessions
   (zero hardcoded passwords — use first-run setup UI or env vars)
5. Multiple plants: per-plant readings, settings, safety timers, and CRUD
"""
import hashlib
import hmac
import json
import math
import os
import random
import re
import secrets
import signal
import sqlite3
import threading
import time
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("ROOTLINE_DB", os.path.join(BASE, "plant.db"))
SIM = os.environ.get("SIM", "1") == "1"
PORT = int(os.environ.get("PORT", "8000"))
IS_PRODUCTION = (
    os.environ.get("ROOTLINE_ENV", "").lower() == "production"
    or bool(os.environ.get("RENDER"))
)
PUBLIC_DEMO = os.environ.get("ROOTLINE_PUBLIC_DEMO", "1" if SIM else "0") == "1"
ALLOW_WEB_SETUP = os.environ.get(
    "ROOTLINE_ALLOW_WEB_SETUP", "0" if IS_PRODUCTION else "1"
) == "1"

DEFAULT_MAX_PUMP = int(os.environ.get("MAX_PUMP_SECONDS", "10"))
DEFAULT_COOLDOWN = int(os.environ.get("COOLDOWN_SECONDS", "60"))
SESSION_TTL_SECONDS = 7 * 86400
MAX_BODY_BYTES = 8192
PBKDF2_ITERS = 200_000
DEVICE_KEY = os.environ.get("ROOTLINE_DEVICE_KEY", "")
COOKIE_SECURE = os.environ.get("ROOTLINE_COOKIE_SECURE", "0") == "1"
LOGIN_MAX_ATTEMPTS = int(os.environ.get("LOGIN_MAX_ATTEMPTS", "5"))
LOGIN_WINDOW_SECONDS = int(os.environ.get("LOGIN_WINDOW_SECONDS", "60"))
OFFLINE_SECONDS = 30

lock = threading.Lock()
db = None
PENDING_REQUESTS = {}
BLOCKED_REASONS = {}
FAILED_LOGINS = {}  # ip -> [timestamps]


def slugify(text):
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:32] or "plant"


def init_db(path=None):
    """Open SQLite, ensure/migrate tables, seed default plant(s), bootstrap env user."""
    global db, DB_PATH
    if path is not None:
        DB_PATH = path
    if db is not None:
        try:
            db.close()
        except Exception:
            pass
    db = sqlite3.connect(DB_PATH, check_same_thread=False)
    db.row_factory = sqlite3.Row
    with lock:
        db.execute(
            "CREATE TABLE IF NOT EXISTS plants("
            "id TEXT PRIMARY KEY, name TEXT NOT NULL, species TEXT DEFAULT '', "
            "threshold INT DEFAULT 35, auto INT DEFAULT 1, "
            "max_pump_seconds INT DEFAULT 10, cooldown_seconds INT DEFAULT 60, "
            "last_watered_at REAL DEFAULT 0, created_at REAL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS readings("
            "t REAL, m REAL, pump INT, sim INT, plant_id TEXT NOT NULL DEFAULT 'plant-1')"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS watering_events("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, t REAL, duration_seconds INT, "
            "trigger TEXT, moisture_before REAL, sim INT, "
            "plant_id TEXT NOT NULL DEFAULT 'plant-1')"
        )
        db.execute("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS users("
            "username TEXT PRIMARY KEY, salt TEXT NOT NULL, pw_hash TEXT NOT NULL, created_at REAL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS sessions("
            "token_hash TEXT PRIMARY KEY, username TEXT NOT NULL, expires_at REAL)"
        )
        # Lightweight migration for older plant.db files without plant_id column
        for tbl in ("readings", "watering_events"):
            cols = [r["name"] for r in db.execute(f"PRAGMA table_info({tbl})").fetchall()]
            if "plant_id" not in cols:
                db.execute(f"ALTER TABLE {tbl} ADD COLUMN plant_id TEXT NOT NULL DEFAULT 'plant-1'")
        db.commit()

    ensure_default_plants()

    # Optional headless bootstrap via environment variables (no hardcoded secrets)
    env_user = os.environ.get("ROOTLINE_USER", "").strip()
    env_pass = os.environ.get("ROOTLINE_PASSWORD", "")
    if env_user and env_pass and not has_users():
        create_user(env_user, env_pass)

    PENDING_REQUESTS.clear()
    BLOCKED_REASONS.clear()
    FAILED_LOGINS.clear()


def backup_database(dest_path):
    """Create a safe online SQLite backup without locking live reads."""
    dest_dir = os.path.dirname(os.path.abspath(dest_path))
    if dest_dir:
        os.makedirs(dest_dir, exist_ok=True)
    with lock:
        dest = sqlite3.connect(dest_path)
        try:
            db.backup(dest)
        finally:
            dest.close()


# --- Isolated Read-Only Public Portfolio Demo ---
_DEMO_PLANTS = (
    {"id": "demo-monstera", "name": "Monstera", "species": "Monstera deliciosa", "threshold": 38, "base": 58.0, "phase": 0},
    {"id": "demo-basil", "name": "Kitchen Basil", "species": "Ocimum basilicum", "threshold": 45, "base": 41.0, "phase": 2},
    {"id": "demo-fern", "name": "Boston Fern", "species": "Nephrolepis exaltata", "threshold": 52, "base": 62.0, "phase": 4},
)


def _demo_moisture_at(plant, ts):
    """Deterministic smooth simulated moisture curve (never touches real DB)."""
    cycle = (ts / 600.0 + plant["phase"]) % 6.0
    if cycle < 0.25:
        return round(min(82.0, plant["base"] + 20.0), 1), True
    return round(max(18.0, min(80.0, plant["base"] + 16.0 - cycle * 4.8)), 1), False


def build_demo_state(plant_id=None, now=None):
    now = time.time() if now is None else now
    plants_out = []
    selected = _DEMO_PLANTS[0]
    for p in _DEMO_PLANTS:
        m, pump = _demo_moisture_at(p, now)
        status = "watering" if pump else ("thirsty" if m < p["threshold"] else "happy")
        plants_out.append(
            {
                "id": p["id"],
                "name": p["name"],
                "species": p["species"],
                "threshold": p["threshold"],
                "auto": True,
                "max_pump_seconds": DEFAULT_MAX_PUMP,
                "cooldown_seconds": DEFAULT_COOLDOWN,
                "cooldown_remaining": 0,
                "moisture": m,
                "pump": pump,
                "last_seen": now,
                "status": status,
            }
        )
        if p["id"] == plant_id:
            selected = p

    readings = []
    for i in range(59, -1, -1):
        t = now - i * 30
        m, pump = _demo_moisture_at(selected, t)
        readings.append([round(t, 1), m, int(pump)])

    return {
        "sim": True,
        "demo": True,
        "read_only": True,
        "plant": {"id": selected["id"], "name": selected["name"], "species": selected["species"]},
        "plants": plants_out,
        "threshold": selected["threshold"],
        "auto": True,
        "readings": readings,
        "safety": {
            "max_pump_seconds": DEFAULT_MAX_PUMP,
            "cooldown_seconds": DEFAULT_COOLDOWN,
            "cooldown_remaining": 0,
            "blocked_reason": "",
        },
    }


def build_demo_history(plant_id=None, range_name="day", now=None):
    now = time.time() if now is None else now
    if range_name not in ("day", "week"):
        range_name = "day"
    selected = next((p for p in _DEMO_PLANTS if p["id"] == plant_id), _DEMO_PLANTS[0])
    window = 86400 if range_name == "day" else 7 * 86400
    since = now - window
    bucket_count = 24 if range_name == "day" else 7
    bucket_size = window / bucket_count

    buckets = []
    events = []
    m_vals = []
    for i in range(bucket_count):
        start = since + i * bucket_size
        mid = start + bucket_size / 2.0
        m, _ = _demo_moisture_at(selected, mid)
        m_vals.append(m)
        watered = 1 if (i + selected["phase"]) % (5 if range_name == "day" else 2) == 0 else 0
        buckets.append({"start": round(start, 1), "avg_moisture": m, "waterings": watered})
        if watered:
            events.append(
                {
                    "t": round(mid, 1),
                    "duration_seconds": 2,
                    "trigger": "auto" if i % 2 == 0 else "manual",
                    "moisture_before": round(max(15.0, m - 12.0), 1),
                }
            )
    events.sort(key=lambda e: e["t"], reverse=True)
    return {
        "plant_id": selected["id"],
        "demo": True,
        "read_only": True,
        "range": range_name,
        "since": since,
        "until": now,
        "readings": [],
        "events": events,
        "buckets": buckets,
        "summary": {
            "watering_count": len(events),
            "total_seconds": sum(e["duration_seconds"] for e in events),
            "avg_moisture": round(sum(m_vals) / len(m_vals), 1) if m_vals else None,
            "min_moisture": round(min(m_vals), 1) if m_vals else None,
            "max_moisture": round(max(m_vals), 1) if m_vals else None,
        },
    }


def ensure_default_plants():
    with lock:
        count = db.execute("SELECT COUNT(*) AS c FROM plants").fetchone()["c"]
        if count == 0:
            now = time.time()
            seeds = [
                ("monstera", "Monstera", "Monstera deliciosa", 38, 1),
            ]
            if SIM:
                seeds.append(("basil", "Kitchen Basil", "Ocimum basilicum", 45, 1))
            for pid, name, species, th, auto in seeds:
                db.execute(
                    "INSERT INTO plants(id, name, species, threshold, auto, max_pump_seconds, cooldown_seconds, last_watered_at, created_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, 0, ?)",
                    (pid, name, species, th, auto, DEFAULT_MAX_PUMP, DEFAULT_COOLDOWN, now),
                )
            db.commit()


# --- Step 4: Auth helpers ---
def hash_password(password, salt_hex=None):
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERS)
    return salt.hex(), digest.hex()


def has_users():
    with lock:
        return db.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def create_user(username, password):
    username = username.strip()
    if len(username) < 2 or len(username) > 40:
        raise ValueError("Username must be 2-40 characters")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters")
    salt_hex, pw_hash = hash_password(password)
    with lock:
        db.execute(
            "INSERT INTO users(username, salt, pw_hash, created_at) VALUES(?, ?, ?, ?)",
            (username, salt_hex, pw_hash, time.time()),
        )
        db.commit()


def reset_admin_credentials(username, password):
    """Securely replace the local admin account and revoke all active sessions.

    Preserves all plants, readings, watering_events, and settings tables.
    Never logs or returns passwords, salts, hashes, or session tokens.
    """
    username = str(username).strip()
    if len(username) < 2 or len(username) > 40:
        raise ValueError("Username must be 2-40 characters")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters")
    salt_hex, pw_hash = hash_password(password)
    with lock:
        db.execute("DELETE FROM sessions")
        db.execute("DELETE FROM users")
        db.execute(
            "INSERT INTO users(username, salt, pw_hash, created_at) VALUES(?, ?, ?, ?)",
            (username, salt_hex, pw_hash, time.time()),
        )
        db.commit()
    FAILED_LOGINS.clear()


def verify_user(username, password):
    with lock:
        row = db.execute(
            "SELECT username, salt, pw_hash FROM users WHERE username=?", (username.strip(),)
        ).fetchone()
    if not row:
        return False
    _, candidate = hash_password(password, row["salt"])
    return hmac.compare_digest(candidate, row["pw_hash"])


def _hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(username):
    token = secrets.token_urlsafe(32)
    expires = time.time() + SESSION_TTL_SECONDS
    with lock:
        db.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))
        db.execute(
            "INSERT INTO sessions(token_hash, username, expires_at) VALUES(?, ?, ?)",
            (_hash_token(token), username, expires),
        )
        db.commit()
    return token


def get_session_user(token):
    if not token:
        return None
    with lock:
        row = db.execute(
            "SELECT username, expires_at FROM sessions WHERE token_hash=?",
            (_hash_token(token),),
        ).fetchone()
    if not row or row["expires_at"] < time.time():
        return None
    return row["username"]


def delete_session(token):
    if not token:
        return
    with lock:
        db.execute("DELETE FROM sessions WHERE token_hash=?", (_hash_token(token),))
        db.commit()


# --- Step 5: Plant helpers ---
def list_plants():
    now = time.time()
    with lock:
        rows = db.execute("SELECT * FROM plants ORDER BY created_at ASC, name ASC").fetchall()
        out = []
        for p in rows:
            last = db.execute(
                "SELECT t, m, pump FROM readings WHERE plant_id=? AND sim=? ORDER BY t DESC LIMIT 1",
                (p["id"], int(SIM)),
            ).fetchone()
            cd_rem = cooldown_remaining(p, now)
            if last is None:
                status = "waiting"
                moisture = None
                pump = False
                last_t = None
            else:
                last_t = last["t"]
                moisture = last["m"]
                pump = bool(last["pump"])
                if now - last_t > OFFLINE_SECONDS:
                    status = "offline"
                elif pump:
                    status = "watering"
                elif moisture < p["threshold"]:
                    status = "thirsty"
                else:
                    status = "happy"
            out.append(
                {
                    "id": p["id"],
                    "name": p["name"],
                    "species": p["species"],
                    "threshold": p["threshold"],
                    "auto": bool(p["auto"]),
                    "max_pump_seconds": p["max_pump_seconds"],
                    "cooldown_seconds": p["cooldown_seconds"],
                    "cooldown_remaining": cd_rem,
                    "moisture": moisture,
                    "pump": pump,
                    "last_seen": last_t,
                    "status": status,
                }
            )
    return out


def get_plant(plant_id=None):
    with lock:
        if plant_id:
            row = db.execute("SELECT * FROM plants WHERE id=?", (plant_id,)).fetchone()
            if row:
                return row
        return db.execute("SELECT * FROM plants ORDER BY created_at ASC, name ASC LIMIT 1").fetchone()


def create_plant(name, species="", threshold=35):
    name = str(name).strip()
    if len(name) < 1 or len(name) > 40:
        raise ValueError("Plant name must be 1-40 characters")
    species = str(species).strip()[:60]
    th = max(5, min(80, int(threshold)))
    base_id = slugify(name)
    pid = base_id
    with lock:
        suffix = 2
        while db.execute("SELECT 1 FROM plants WHERE id=?", (pid,)).fetchone():
            pid = f"{base_id}-{suffix}"
            suffix += 1
        db.execute(
            "INSERT INTO plants(id, name, species, threshold, auto, max_pump_seconds, cooldown_seconds, last_watered_at, created_at) "
            "VALUES(?, ?, ?, ?, 1, ?, ?, 0, ?)",
            (pid, name, species, th, DEFAULT_MAX_PUMP, DEFAULT_COOLDOWN, time.time()),
        )
        db.commit()
    return pid


def update_plant(plant_id, **fields):
    allowed_cols = {"name", "species", "threshold", "auto", "max_pump_seconds", "cooldown_seconds", "last_watered_at"}
    updates = {k: v for k, v in fields.items() if k in allowed_cols}
    if not updates:
        return
    sql = "UPDATE plants SET " + ", ".join(f"{k}=?" for k in updates) + " WHERE id=?"
    with lock:
        db.execute(sql, (*updates.values(), plant_id))
        db.commit()


def delete_plant(plant_id):
    with lock:
        count = db.execute("SELECT COUNT(*) AS c FROM plants").fetchone()["c"]
        if count <= 1:
            raise ValueError("Cannot delete the last remaining plant")
        cur = db.execute("DELETE FROM plants WHERE id=?", (plant_id,))
        if cur.rowcount == 0:
            raise KeyError("Plant not found")
        db.execute("DELETE FROM readings WHERE plant_id=?", (plant_id,))
        db.execute("DELETE FROM watering_events WHERE plant_id=?", (plant_id,))
        db.commit()
    PENDING_REQUESTS.pop(plant_id, None)
    BLOCKED_REASONS.pop(plant_id, None)


# --- Step 1: Safety helpers ---
def validate_moisture(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("moisture must be a number")
    m = float(value)
    if not math.isfinite(m) or m < 0 or m > 100:
        raise ValueError("moisture must be between 0 and 100")
    return round(m, 1)


def validate_raw(raw):
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError("raw must be a number")
    r = float(raw)
    if not math.isfinite(r) or r < 50 or r > 4045:
        raise ValueError("raw sensor value out of valid range (sensor disconnected?)")
    return int(r)


def cooldown_remaining(plant_row, now=None):
    now = time.time() if now is None else now
    last = float(plant_row["last_watered_at"] or 0.0)
    cd = int(plant_row["cooldown_seconds"] or DEFAULT_COOLDOWN)
    if last <= 0:
        return 0
    return max(0, int(math.ceil(cd - (now - last))))


def can_water(plant_row, now=None):
    rem = cooldown_remaining(plant_row, now)
    if rem > 0:
        return False, f"Cooldown active ({rem}s remaining)"
    return True, ""


def save_reading(m, pump, plant_id="monstera", ts=None):
    t = time.time() if ts is None else ts
    with lock:
        db.execute(
            "INSERT INTO readings(t, m, pump, sim, plant_id) VALUES(?, ?, ?, ?, ?)",
            (t, m, int(pump), int(SIM), plant_id),
        )
        db.commit()


def save_watering_event(duration_seconds, trigger, moisture_before, plant_id="monstera", ts=None):
    t = time.time() if ts is None else ts
    with lock:
        db.execute(
            "INSERT INTO watering_events(t, duration_seconds, trigger, moisture_before, sim, plant_id) "
            "VALUES(?, ?, ?, ?, ?, ?)",
            (t, int(duration_seconds), trigger, moisture_before, int(SIM), plant_id),
        )
        db.commit()


def get_history(plant_id, range_name="day", now=None):
    now = time.time() if now is None else now
    if range_name not in ("day", "week"):
        range_name = "day"
    window = 86400 if range_name == "day" else 7 * 86400
    since = now - window
    bucket_count = 24 if range_name == "day" else 7
    bucket_size = window / bucket_count

    with lock:
        readings = db.execute(
            "SELECT t, m, pump FROM readings WHERE plant_id=? AND sim=? AND t>=? ORDER BY t ASC",
            (plant_id, int(SIM), since),
        ).fetchall()
        events = db.execute(
            "SELECT t, duration_seconds, trigger, moisture_before "
            "FROM watering_events WHERE plant_id=? AND sim=? AND t>=? ORDER BY t DESC",
            (plant_id, int(SIM), since),
        ).fetchall()

    buckets = []
    for i in range(bucket_count):
        start = since + i * bucket_size
        end = start + bucket_size
        is_last = i == bucket_count - 1
        vals = [r["m"] for r in readings if start <= r["t"] < (end + 1 if is_last else end)]
        cnt = sum(1 for e in events if start <= e["t"] < (end + 1 if is_last else end))
        buckets.append(
            {
                "start": round(start, 1),
                "avg_moisture": round(sum(vals) / len(vals), 1) if vals else None,
                "waterings": cnt,
            }
        )

    m_vals = [r["m"] for r in readings]
    return {
        "plant_id": plant_id,
        "range": range_name,
        "since": since,
        "until": now,
        "readings": [[r["t"], r["m"], r["pump"]] for r in readings[-240:]],
        "events": [
            {
                "t": e["t"],
                "duration_seconds": e["duration_seconds"],
                "trigger": e["trigger"],
                "moisture_before": e["moisture_before"],
            }
            for e in events
        ],
        "buckets": buckets,
        "summary": {
            "watering_count": len(events),
            "total_seconds": sum(e["duration_seconds"] for e in events),
            "avg_moisture": round(sum(m_vals) / len(m_vals), 1) if m_vals else None,
            "min_moisture": round(min(m_vals), 1) if m_vals else None,
            "max_moisture": round(max(m_vals), 1) if m_vals else None,
        },
    }


def simulate():
    moisture_map = {"monstera": 54.0, "basil": 42.0}
    while True:
        now = time.time()
        with lock:
            plant_rows = db.execute("SELECT * FROM plants").fetchall()
        for p in plant_rows:
            pid = p["id"]
            if pid not in moisture_map:
                moisture_map[pid] = random.uniform(42.0, 66.0)
            m = moisture_map[pid]
            req_flag = PENDING_REQUESTS.get(pid, False)
            wants_water = req_flag or (bool(p["auto"]) and m < p["threshold"])
            allowed, reason = can_water(p, now)
            pump = False
            if wants_water:
                if allowed:
                    pump = True
                    update_plant(pid, last_watered_at=now)
                    save_watering_event(2, "manual" if req_flag else "auto", round(m, 1), pid, now)
                    BLOCKED_REASONS[pid] = ""
                else:
                    BLOCKED_REASONS[pid] = reason
                PENDING_REQUESTS[pid] = False
            m = max(0.0, min(100.0, m + (19.0 if pump else -random.uniform(0.5, 1.5))))
            moisture_map[pid] = m
            save_reading(round(m, 1), pump, pid, now)
        time.sleep(3)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=os.path.join(BASE, "web"), **kwargs)

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "frame-ancestors 'none'; base-uri 'self'",
        )
        super().end_headers()

    def send_json(self, obj, code=200, extra_headers=None):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValueError("body too large")
        raw = self.rfile.read(length) if length else b"{}"
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _cookie_token(self):
        raw = self.headers.get("Cookie", "")
        if not raw:
            return None
        c = SimpleCookie()
        try:
            c.load(raw)
        except Exception:
            return None
        morsel = c.get("rootline_session")
        return morsel.value if morsel else None

    def current_user(self):
        return get_session_user(self._cookie_token())

    def require_auth(self):
        user = self.current_user()
        if not user:
            self.send_json({"error": "unauthorized", "setup_required": not has_users()}, 401)
            return None
        return user

    def _session_cookie_header(self, token, clear=False):
        sec = "; Secure" if COOKIE_SECURE else ""
        if clear:
            return ("Set-Cookie", f"rootline_session=; Path=/; HttpOnly; SameSite=Strict{sec}; Max-Age=0")
        return (
            "Set-Cookie",
            f"rootline_session={token}; Path=/; HttpOnly; SameSite=Strict{sec}; Max-Age={SESSION_TTL_SECONDS}",
        )

    def _check_csrf(self):
        """Reject cross-origin state-changing requests when Origin header is present."""
        origin = self.headers.get("Origin")
        if not origin:
            return True
        host = self.headers.get("Host", "")
        origin_host = urlparse(origin).netloc
        if origin_host and host and origin_host != host:
            self.send_json({"error": "forbidden", "message": "Cross-origin request blocked"}, 403)
            return False
        return True

    def _rate_limit_remaining(self, ip, now):
        window_start = now - LOGIN_WINDOW_SECONDS
        with lock:
            attempts = [t for t in FAILED_LOGINS.get(ip, []) if t >= window_start]
            FAILED_LOGINS[ip] = attempts
            if len(attempts) >= LOGIN_MAX_ATTEMPTS:
                oldest = min(attempts)
                return max(1, int(math.ceil(LOGIN_WINDOW_SECONDS - (now - oldest))))
        return 0

    def _record_failed_login(self, ip, now):
        with lock:
            FAILED_LOGINS.setdefault(ip, []).append(now)

    def _clear_failed_logins(self, ip):
        with lock:
            FAILED_LOGINS.pop(ip, None)

    def do_GET(self):
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/health":
                try:
                    with lock:
                        db.execute("SELECT 1").fetchone()
                    return self.send_json({"status": "ok", "mode": "demo" if SIM else "live"}, 200)
                except Exception:
                    return self.send_json({"status": "error"}, 503)

            if path == "/api/auth/me":
                user = self.current_user()
                return self.send_json(
                    {
                        "authenticated": bool(user),
                        "username": user,
                        "setup_required": (not has_users()) and ALLOW_WEB_SETUP,
                        "allow_web_setup": ALLOW_WEB_SETUP,
                        "public_demo": PUBLIC_DEMO,
                    }
                )

            if path == "/api/demo/state":
                if not PUBLIC_DEMO:
                    return self.send_json({"error": "demo disabled"}, 404)
                return self.send_json(build_demo_state(qs.get("plant", [None])[0]))

            if path == "/api/demo/history":
                if not PUBLIC_DEMO:
                    return self.send_json({"error": "demo disabled"}, 404)
                return self.send_json(
                    build_demo_history(qs.get("plant", [None])[0], qs.get("range", ["day"])[0])
                )

            if path == "/api/plants":
                if not self.require_auth():
                    return
                return self.send_json({"plants": list_plants()})

            if path == "/api/state":
                if not self.require_auth():
                    return
                p = get_plant(qs.get("plant", [None])[0])
                if not p:
                    return self.send_json({"error": "no plants"}, 404)
                pid = p["id"]
                with lock:
                    rows = db.execute(
                        "SELECT t, m, pump FROM readings WHERE plant_id=? AND sim=? ORDER BY t DESC LIMIT 60",
                        (pid, int(SIM)),
                    ).fetchall()
                rem = cooldown_remaining(p)
                return self.send_json(
                    {
                        "sim": SIM,
                        "demo": False,
                        "read_only": False,
                        "plant": {
                            "id": pid,
                            "name": p["name"],
                            "species": p["species"],
                        },
                        "plants": list_plants(),
                        "threshold": p["threshold"],
                        "auto": bool(p["auto"]),
                        "readings": [[r["t"], r["m"], r["pump"]] for r in rows[::-1]],
                        "safety": {
                            "max_pump_seconds": p["max_pump_seconds"],
                            "cooldown_seconds": p["cooldown_seconds"],
                            "cooldown_remaining": rem,
                            "blocked_reason": BLOCKED_REASONS.get(pid, "") if rem > 0 else "",
                        },
                    }
                )

            if path == "/api/history":
                if not self.require_auth():
                    return
                p = get_plant(qs.get("plant", [None])[0])
                if not p:
                    return self.send_json({"error": "no plants"}, 404)
                return self.send_json(get_history(p["id"], qs.get("range", ["day"])[0]))

            if path.startswith("/api/"):
                return self.send_json({"error": "not found"}, 404)

            return super().do_GET()
        except Exception:
            return self.send_json({"error": "internal server error"}, 500)

    def do_DELETE(self):
        if not self._check_csrf():
            return
        parsed = urlparse(self.path)
        if parsed.path != "/api/plants":
            return self.send_json({"error": "not found"}, 404)
        if not self.require_auth():
            return
        qs = parse_qs(parsed.query)
        pid = qs.get("plant", [None])[0]
        if not pid:
            return self.send_json({"error": "missing plant id"}, 400)
        try:
            delete_plant(pid)
            return self.send_json({"ok": True, "plants": list_plants()})
        except KeyError:
            return self.send_json({"error": "not found"}, 404)
        except ValueError as exc:
            return self.send_json({"error": "cannot_delete", "message": str(exc)}, 400)

    def do_POST(self):
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)
            if path != "/api/reading" and not self._check_csrf():
                return
            d = self.read_json()
            now = time.time()
            client_ip = self.client_address[0] if self.client_address else "unknown"

            # --- Auth routes ---
            if path == "/api/auth/setup":
                if not ALLOW_WEB_SETUP:
                    return self.send_json(
                        {"error": "setup_disabled", "message": "Web setup is disabled in production."},
                        403,
                    )
                if has_users():
                    return self.send_json({"error": "already configured"}, 409)
                username = str(d.get("username", "")).strip()
                create_user(username, str(d.get("password", "")))
                token = create_session(username)
                return self.send_json(
                    {"ok": True, "username": username},
                    extra_headers=[self._session_cookie_header(token)],
                )

            if path == "/api/auth/login":
                retry = self._rate_limit_remaining(client_ip, now)
                if retry > 0:
                    return self.send_json(
                        {"error": "rate_limited", "message": f"Too many attempts. Try again in {retry}s.", "retry_after": retry},
                        429,
                    )
                username = str(d.get("username", "")).strip()
                password = str(d.get("password", ""))
                if not verify_user(username, password):
                    self._record_failed_login(client_ip, now)
                    return self.send_json({"error": "invalid credentials"}, 401)
                self._clear_failed_logins(client_ip)
                token = create_session(username)
                return self.send_json(
                    {"ok": True, "username": username},
                    extra_headers=[self._session_cookie_header(token)],
                )

            if path == "/api/auth/logout":
                delete_session(self._cookie_token())
                return self.send_json(
                    {"ok": True},
                    extra_headers=[self._session_cookie_header("", clear=True)],
                )

            # --- Device reading route (protected by X-Device-Key when set) ---
            if path == "/api/reading":
                if DEVICE_KEY:
                    supplied = self.headers.get("X-Device-Key", "")
                    if not hmac.compare_digest(supplied, DEVICE_KEY):
                        return self.send_json({"error": "invalid device key"}, 401)
                p = get_plant(d.get("plant_id") or qs.get("plant", [None])[0])
                if not p:
                    return self.send_json({"error": "plant not found"}, 404)
                pid = p["id"]
                validate_raw(d.get("raw"))
                m = validate_moisture(d["moisture"])
                pump = bool(d.get("pump", False))
                save_reading(m, pump, pid, now)
                if pump:
                    update_plant(pid, last_watered_at=now)
                    dur = max(1, min(int(p["max_pump_seconds"]), int(d.get("duration_seconds", 2))))
                    trigger = str(d.get("trigger", "auto"))[:16]
                    save_watering_event(dur, trigger, m, pid, now)
                    p = get_plant(pid)

                req_flag = PENDING_REQUESTS.get(pid, False)
                wants_water = req_flag or (bool(p["auto"]) and m < p["threshold"])
                allowed, reason = can_water(p, now)
                water_cmd = bool(wants_water and allowed)
                if wants_water and not allowed:
                    BLOCKED_REASONS[pid] = reason
                elif water_cmd:
                    BLOCKED_REASONS[pid] = ""
                PENDING_REQUESTS[pid] = False
                return self.send_json(
                    {
                        "plant_id": pid,
                        "threshold": p["threshold"],
                        "auto": bool(p["auto"]),
                        "water": water_cmd,
                        "max_pump_seconds": p["max_pump_seconds"],
                        "cooldown_remaining": cooldown_remaining(p, now),
                    }
                )

            # --- Protected user routes ---
            if not self.require_auth():
                return

            if path == "/api/plants":
                pid = create_plant(
                    d.get("name", ""),
                    d.get("species", ""),
                    d.get("threshold", 35),
                )
                return self.send_json({"ok": True, "id": pid, "plants": list_plants()}, 201)

            if path == "/api/water":
                p = get_plant(d.get("plant_id") or qs.get("plant", [None])[0])
                if not p:
                    return self.send_json({"error": "plant not found"}, 404)
                pid = p["id"]
                allowed, reason = can_water(p, now)
                if not allowed:
                    BLOCKED_REASONS[pid] = reason
                    return self.send_json(
                        {"error": "cooldown", "message": reason, "retry_after": cooldown_remaining(p, now)},
                        429,
                    )
                max_p = int(p["max_pump_seconds"])
                duration = d.get("duration_seconds", max_p)
                if isinstance(duration, bool) or not isinstance(duration, (int, float)):
                    raise ValueError("duration_seconds must be a number")
                duration = max(1, min(max_p, int(duration)))
                if PENDING_REQUESTS.get(pid, False):
                    return self.send_json({"ok": True, "plant_id": pid, "duration_seconds": duration, "already_pending": True})
                PENDING_REQUESTS[pid] = True
                BLOCKED_REASONS[pid] = ""
                return self.send_json({"ok": True, "plant_id": pid, "duration_seconds": duration})

            if path == "/api/settings":
                p = get_plant(d.get("plant_id") or qs.get("plant", [None])[0])
                if not p:
                    return self.send_json({"error": "plant not found"}, 404)
                pid = p["id"]
                changes = {}
                if "name" in d:
                    nm = str(d["name"]).strip()
                    if not (1 <= len(nm) <= 40):
                        raise ValueError("name must be 1-40 characters")
                    changes["name"] = nm
                if "species" in d:
                    changes["species"] = str(d["species"]).strip()[:60]
                if "threshold" in d:
                    t = d["threshold"]
                    if isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(t):
                        raise ValueError("threshold must be a number")
                    changes["threshold"] = max(5, min(80, int(t)))
                if "auto" in d:
                    if not isinstance(d["auto"], bool):
                        raise ValueError("auto must be boolean")
                    changes["auto"] = int(d["auto"])
                if "max_pump_seconds" in d:
                    mp = d["max_pump_seconds"]
                    if isinstance(mp, bool) or not isinstance(mp, (int, float)):
                        raise ValueError("max_pump_seconds must be a number")
                    changes["max_pump_seconds"] = max(1, min(30, int(mp)))
                if "cooldown_seconds" in d:
                    cd = d["cooldown_seconds"]
                    if isinstance(cd, bool) or not isinstance(cd, (int, float)):
                        raise ValueError("cooldown_seconds must be a number")
                    changes["cooldown_seconds"] = max(10, min(3600, int(cd)))
                update_plant(pid, **changes)
                p = get_plant(pid)
                return self.send_json(
                    {
                        "ok": True,
                        "plant_id": pid,
                        "name": p["name"],
                        "species": p["species"],
                        "threshold": p["threshold"],
                        "auto": bool(p["auto"]),
                        "max_pump_seconds": p["max_pump_seconds"],
                        "cooldown_seconds": p["cooldown_seconds"],
                    }
                )

            return self.send_json({"error": "not found"}, 404)
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            self.send_json({"error": "bad data", "message": str(exc)}, 400)
        except Exception:
            self.send_json({"error": "internal server error"}, 500)

    def log_message(self, *args):
        pass


init_db()


def run_reset_admin_cli():
    """Interactive local password reset using hidden getpass input."""
    import getpass

    print("Rootline — Local Administrator Account Reset")
    print("This replaces the login account and signs out existing sessions.")
    print("All plants, settings, sensor readings, and watering history are preserved.\n")

    username = input("New username (2-40 chars): ").strip()
    if not (2 <= len(username) <= 40):
        print("Error: username must be 2-40 characters.")
        raise SystemExit(1)

    pw1 = getpass.getpass("New password (min 8 chars, hidden): ")
    if len(pw1) < 8:
        print("Error: password must be at least 8 characters.")
        raise SystemExit(1)

    pw2 = getpass.getpass("Confirm new password (hidden): ")
    if not hmac.compare_digest(pw1, pw2):
        print("Error: passwords do not match.")
        raise SystemExit(1)

    reset_admin_credentials(username, pw1)
    print(f"Done. Administrator account '{username}' has been saved and old sessions were revoked.")
    print("Start the server with: python server.py")


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Rootline smart plant watering server")
    parser.add_argument(
        "--reset-admin",
        action="store_true",
        help="Interactively set or reset the local administrator username and password",
    )
    parser.add_argument(
        "--backup",
        metavar="PATH",
        help="Create a safe online SQLite backup copy at PATH and exit",
    )
    args = parser.parse_args()
    if args.backup:
        backup_database(args.backup)
        print(f"Database backup written to {args.backup}")
        return
    if args.reset_admin:
        run_reset_admin_cli()
        return

    if not SIM and not DEVICE_KEY:
        print(
            "WARNING: SIM=0 with no ROOTLINE_DEVICE_KEY set. "
            "Set ROOTLINE_DEVICE_KEY to authenticate ESP32 requests."
        )
    if IS_PRODUCTION and not has_users():
        print(
            "WARNING: Production mode has no admin user configured. "
            "Set ROOTLINE_USER and ROOTLINE_PASSWORD environment variables."
        )
    if SIM:
        threading.Thread(target=simulate, daemon=True).start()

    httpd = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)

    def _shutdown(signum, frame):
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _shutdown)
        except (ValueError, OSError):
            pass

    print(f"Rootline listening on http://0.0.0.0:{PORT} (mode={'demo' if SIM else 'live'})")
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        if db is not None:
            db.close()


if __name__ == "__main__":
    main()
