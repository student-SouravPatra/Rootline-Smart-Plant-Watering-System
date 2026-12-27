"""Automated tests for Rootline server (all 5 features)."""
import http.client
import json
import os
import secrets
import tempfile
import threading
import time
import unittest

_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
TEST_DEVICE_KEY = secrets.token_hex(16)
TEST_PASSWORD = secrets.token_urlsafe(12)

os.environ["ROOTLINE_DB"] = _tmp.name
os.environ["SIM"] = "0"
os.environ["MAX_PUMP_SECONDS"] = "5"
os.environ["COOLDOWN_SECONDS"] = "30"
os.environ["ROOTLINE_DEVICE_KEY"] = TEST_DEVICE_KEY

import server  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402


class RootlineServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        server.db.close()
        if os.path.exists(_tmp.name):
            os.remove(_tmp.name)

    def setUp(self):
        with server.lock:
            for tbl in ("plants", "readings", "watering_events", "users", "sessions"):
                server.db.execute(f"DELETE FROM {tbl}")
            server.db.commit()
        server.ensure_default_plants()
        server.PENDING_REQUESTS.clear()
        server.BLOCKED_REASONS.clear()
        server.FAILED_LOGINS.clear()
        self.cookie = None

    def req(self, method, path, data=None, headers=None, auth=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        body = json.dumps(data) if data is not None else None
        h = {"Content-Type": "application/json"} if body is not None else {}
        if auth and self.cookie:
            h["Cookie"] = self.cookie
        if headers:
            h.update(headers)
        conn.request(method, path, body=body, headers=h)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8")
        sc = resp.getheader("Set-Cookie")
        if sc and "rootline_session=" in sc:
            self.cookie = sc.split(";", 1)[0]
        conn.close()
        return resp.status, json.loads(raw)

    def login_test_user(self):
        code, _ = self.req(
            "POST", "/api/auth/setup", {"username": "grower", "password": TEST_PASSWORD}, auth=False
        )
        self.assertEqual(code, 200)

    def device_post(self, data):
        return self.req(
            "POST", "/api/reading", data, headers={"X-Device-Key": TEST_DEVICE_KEY}, auth=False
        )

    # Step 1: Safety
    def test_rejects_invalid_moisture_readings(self):
        for bad in [-1, 101, "dry", None, True]:
            code, _ = self.device_post({"moisture": bad})
            self.assertEqual(code, 400)

    def test_rejects_disconnected_raw_sensor(self):
        for bad_raw in [0, 10, 4095, 4050]:
            code, _ = self.device_post({"moisture": 40, "raw": bad_raw})
            self.assertEqual(code, 400)

    def test_accepts_valid_reading_and_triggers_auto_water(self):
        code, res = self.device_post({"moisture": 20, "raw": 2500, "pump": False})
        self.assertEqual(code, 200)
        self.assertTrue(res["water"])
        self.assertEqual(res["max_pump_seconds"], 5)

    def test_cooldown_blocks_immediate_repeat_watering(self):
        self.login_test_user()
        code, _ = self.device_post({"moisture": 20, "pump": True})
        self.assertEqual(code, 200)
        code, res = self.req("POST", "/api/water", {})
        self.assertEqual(code, 429)
        self.assertEqual(res["error"], "cooldown")

    def test_max_pump_duration_is_clamped(self):
        self.login_test_user()
        code, res = self.req("POST", "/api/water", {"duration_seconds": 999})
        self.assertEqual(code, 200)
        self.assertEqual(res["duration_seconds"], 5)

    # Step 2: Saved settings survive restart
    def test_settings_survive_server_restart(self):
        self.login_test_user()
        code, _ = self.req(
            "POST",
            "/api/settings",
            {"plant_id": "monstera", "threshold": 48, "auto": False, "max_pump_seconds": 7, "cooldown_seconds": 90},
        )
        self.assertEqual(code, 200)
        server.init_db(_tmp.name)
        code, state = self.req("GET", "/api/state?plant=monstera")
        self.assertEqual(code, 200)
        self.assertEqual(state["threshold"], 48)
        self.assertFalse(state["auto"])
        self.assertEqual(state["safety"]["max_pump_seconds"], 7)
        self.assertEqual(state["safety"]["cooldown_seconds"], 90)

    # Step 3: Watering history (day & week)
    def test_watering_history_day_and_week(self):
        self.login_test_user()
        now = time.time()
        server.save_reading(25.0, True, "monstera", ts=now - 7200)
        server.save_watering_event(3, "auto", 25.0, "monstera", ts=now - 7200)
        server.save_reading(28.0, True, "monstera", ts=now - 3 * 86400)
        server.save_watering_event(4, "manual", 28.0, "monstera", ts=now - 3 * 86400)

        code, day = self.req("GET", "/api/history?plant=monstera&range=day")
        self.assertEqual(code, 200)
        self.assertEqual(len(day["buckets"]), 24)
        self.assertEqual(day["summary"]["watering_count"], 1)

        code, week = self.req("GET", "/api/history?plant=monstera&range=week")
        self.assertEqual(code, 200)
        self.assertEqual(len(week["buckets"]), 7)
        self.assertEqual(week["summary"]["watering_count"], 2)

    # Step 4: Auth
    def test_protected_routes_require_login(self):
        code, body = self.req("GET", "/api/state", auth=False)
        self.assertEqual(code, 401)
        self.assertTrue(body["setup_required"])
        code, _ = self.req("POST", "/api/water", {}, auth=False)
        self.assertEqual(code, 401)

    def test_login_logout_and_bad_password(self):
        self.login_test_user()
        code, _ = self.req("POST", "/api/auth/logout", {})
        self.assertEqual(code, 200)
        code, _ = self.req("GET", "/api/state")
        self.assertEqual(code, 401)
        code, _ = self.req(
            "POST", "/api/auth/login", {"username": "grower", "password": "wrong-password"}, auth=False
        )
        self.assertEqual(code, 401)
        code, _ = self.req(
            "POST", "/api/auth/login", {"username": "grower", "password": TEST_PASSWORD}, auth=False
        )
        self.assertEqual(code, 200)
        code, _ = self.req("GET", "/api/state")
        self.assertEqual(code, 200)

    def test_device_key_enforced(self):
        code, _ = self.req("POST", "/api/reading", {"moisture": 45}, auth=False)
        self.assertEqual(code, 401)

    # Step 5: Multiple plants
    def test_multiple_plants_isolated_readings_and_crud(self):
        self.login_test_user()
        code, created = self.req(
            "POST", "/api/plants", {"name": "Boston Fern", "species": "Nephrolepis", "threshold": 55}
        )
        self.assertEqual(code, 201)
        fern_id = created["id"]

        # Send distinct readings for monstera vs fern
        self.device_post({"plant_id": "monstera", "moisture": 68, "pump": False})
        self.device_post({"plant_id": fern_id, "moisture": 22, "pump": False})

        _, s_mon = self.req("GET", "/api/state?plant=monstera")
        _, s_fern = self.req("GET", f"/api/state?plant={fern_id}")
        self.assertEqual(s_mon["readings"][-1][1], 68.0)
        self.assertEqual(s_fern["readings"][-1][1], 22.0)
        self.assertEqual(s_fern["threshold"], 55)

        # Delete fern succeeds; deleting last remaining plant fails
        code, _ = self.req("DELETE", f"/api/plants?plant={fern_id}")
        self.assertEqual(code, 200)
        code, _ = self.req("DELETE", "/api/plants?plant=monstera")
        self.assertEqual(code, 400)

    # Extra regression tests from GitHub suite
    def test_threshold_is_clamped_to_max_80(self):
        self.login_test_user()
        code, _ = self.req("POST", "/api/settings", {"plant_id": "monstera", "threshold": 500})
        self.assertEqual(code, 200)
        _, state = self.req("GET", "/api/state?plant=monstera")
        self.assertEqual(state["threshold"], 80)

    def test_water_request_is_sent_once(self):
        self.login_test_user()
        code, _ = self.req("POST", "/api/water", {"plant_id": "monstera"})
        self.assertEqual(code, 200)
        _, first = self.device_post({"plant_id": "monstera", "moisture": 60, "pump": False})
        _, second = self.device_post({"plant_id": "monstera", "moisture": 60, "pump": False})
        self.assertTrue(first["water"])
        self.assertFalse(second["water"])

    def test_static_dashboard_is_served_with_security_headers(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/")
        resp = conn.getresponse()
        html = resp.read().decode("utf-8")
        conn.close()
        self.assertEqual(resp.status, 200)
        self.assertIn("Rootline", html)
        self.assertEqual(resp.getheader("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.getheader("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'self'", resp.getheader("Content-Security-Policy") or "")

    # Phase 2 security & QA regression tests
    def test_setup_blocked_after_first_user_created(self):
        self.login_test_user()
        code, _ = self.req(
            "POST", "/api/auth/setup", {"username": "intruder", "password": TEST_PASSWORD}, auth=False
        )
        self.assertEqual(code, 409)

    def test_login_rate_limiting_triggers_after_repeated_failures(self):
        self.login_test_user()
        for _ in range(server.LOGIN_MAX_ATTEMPTS):
            code, _ = self.req(
                "POST", "/api/auth/login", {"username": "grower", "password": "wrong-password"}, auth=False
            )
            self.assertEqual(code, 401)
        code, body = self.req(
            "POST", "/api/auth/login", {"username": "grower", "password": TEST_PASSWORD}, auth=False
        )
        self.assertEqual(code, 429)
        self.assertEqual(body["error"], "rate_limited")

    def test_csrf_blocks_cross_origin_post(self):
        self.login_test_user()
        code, _ = self.req(
            "POST", "/api/water", {"plant_id": "monstera"}, headers={"Origin": "https://evil.example"}
        )
        self.assertEqual(code, 403)

    def test_expired_session_is_rejected(self):
        self.login_test_user()
        with server.lock:
            server.db.execute("UPDATE sessions SET expires_at = ?", (time.time() - 10,))
            server.db.commit()
        code, _ = self.req("GET", "/api/state")
        self.assertEqual(code, 401)

    def test_duplicate_water_request_is_idempotent(self):
        self.login_test_user()
        code, first = self.req("POST", "/api/water", {"plant_id": "monstera"})
        self.assertEqual(code, 200)
        self.assertFalse(first.get("already_pending", False))
        code, second = self.req("POST", "/api/water", {"plant_id": "monstera"})
        self.assertEqual(code, 200)
        self.assertTrue(second.get("already_pending", False))

    def test_unknown_api_route_returns_404_json(self):
        code, body = self.req("GET", "/api/does-not-exist", auth=False)
        self.assertEqual(code, 404)
        self.assertEqual(body["error"], "not found")

    def test_database_migration_adds_plant_id_column(self):
        import sqlite3

        old_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        old_db.close()
        try:
            conn = sqlite3.connect(old_db.name)
            conn.execute("CREATE TABLE readings(t REAL, m REAL, pump INT, sim INT)")
            conn.execute("INSERT INTO readings VALUES(1.0, 50.0, 0, 0)")
            conn.commit()
            conn.close()

            server.init_db(old_db.name)
            cols = [r["name"] for r in server.db.execute("PRAGMA table_info(readings)").fetchall()]
            self.assertIn("plant_id", cols)
        finally:
            server.init_db(_tmp.name)
            if os.path.exists(old_db.name):
                os.remove(old_db.name)

    def test_reset_admin_replaces_account_revokes_sessions_and_preserves_data(self):
        self.login_test_user()
        # Save custom plant setting, reading, and watering event
        code, _ = self.req("POST", "/api/settings", {"plant_id": "monstera", "threshold": 52})
        self.assertEqual(code, 200)
        server.save_reading(44.5, True, "monstera")
        server.save_watering_event(3, "manual", 44.5, "monstera")

        new_pw = secrets.token_urlsafe(12)
        with self.assertRaises(ValueError):
            server.reset_admin_credentials("admin", "short")
        with self.assertRaises(ValueError):
            server.reset_admin_credentials("a", new_pw)

        server.reset_admin_credentials("newadmin", new_pw)

        # Old session cookie is revoked
        code, _ = self.req("GET", "/api/state?plant=monstera")
        self.assertEqual(code, 401)
        # Old password no longer works
        code, _ = self.req(
            "POST", "/api/auth/login", {"username": "grower", "password": TEST_PASSWORD}, auth=False
        )
        self.assertEqual(code, 401)
        # New credentials work and all data is preserved
        code, _ = self.req(
            "POST", "/api/auth/login", {"username": "newadmin", "password": new_pw}, auth=False
        )
        self.assertEqual(code, 200)
        code, state = self.req("GET", "/api/state?plant=monstera")
        self.assertEqual(code, 200)
        self.assertEqual(state["threshold"], 52)
        self.assertEqual(state["readings"][-1][1], 44.5)
        code, hist = self.req("GET", "/api/history?plant=monstera&range=day")
        self.assertEqual(code, 200)
        self.assertEqual(hist["summary"]["watering_count"], 1)

    # Phase 8: Deployment, health check, public demo isolation, backup
    def test_health_endpoint_returns_ok_without_leaking_secrets(self):
        code, body = self.req("GET", "/health", auth=False)
        self.assertEqual(code, 200)
        self.assertEqual(body["status"], "ok")
        self.assertIn(body["mode"], ("demo", "live"))
        self.assertNotIn("db", body)
        self.assertNotIn("password", body)

    def test_public_demo_endpoints_are_read_only_and_isolated(self):
        orig = server.PUBLIC_DEMO
        server.PUBLIC_DEMO = True
        try:
            code, state = self.req("GET", "/api/demo/state?plant=demo-fern", auth=False)
            self.assertEqual(code, 200)
            self.assertTrue(state["demo"])
            self.assertTrue(state["read_only"])
            self.assertEqual(len(state["plants"]), 3)
            self.assertEqual(state["plant"]["id"], "demo-fern")

            code, hist = self.req("GET", "/api/demo/history?plant=demo-fern&range=week", auth=False)
            self.assertEqual(code, 200)
            self.assertTrue(hist["read_only"])
            self.assertEqual(len(hist["buckets"]), 7)

            # Demo visitors cannot hit mutating endpoints without auth
            code, _ = self.req("POST", "/api/water", {"plant_id": "demo-fern"}, auth=False)
            self.assertEqual(code, 401)
            code, _ = self.req("POST", "/api/settings", {"threshold": 70}, auth=False)
            self.assertEqual(code, 401)
        finally:
            server.PUBLIC_DEMO = orig

    def test_web_setup_disabled_in_production_mode(self):
        orig = server.ALLOW_WEB_SETUP
        server.ALLOW_WEB_SETUP = False
        try:
            code, me = self.req("GET", "/api/auth/me", auth=False)
            self.assertEqual(code, 200)
            self.assertFalse(me["setup_required"])
            self.assertFalse(me["allow_web_setup"])

            code, body = self.req(
                "POST", "/api/auth/setup", {"username": "visitor", "password": TEST_PASSWORD}, auth=False
            )
            self.assertEqual(code, 403)
            self.assertEqual(body["error"], "setup_disabled")
        finally:
            server.ALLOW_WEB_SETUP = orig

    def test_online_database_backup_preserves_records(self):
        import sqlite3

        server.save_reading(61.5, False, "monstera")
        backup_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        backup_file.close()
        try:
            server.backup_database(backup_file.name)
            conn = sqlite3.connect(backup_file.name)
            row = conn.execute("SELECT m FROM readings WHERE plant_id='monstera' ORDER BY t DESC LIMIT 1").fetchone()
            conn.close()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], 61.5)
        finally:
            if os.path.exists(backup_file.name):
                os.remove(backup_file.name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
