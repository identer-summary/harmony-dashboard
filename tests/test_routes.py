import os
import unittest

os.environ.setdefault("DASHBOARD_USER", "tester")
os.environ.setdefault("DASHBOARD_PASSWORD", "test-pass")
os.environ.setdefault("DASHBOARD_SECRET_KEY", "test-secret-key")

import dashboard  # noqa: E402
from dashboard import app, reports_db  # noqa: E402

app.secret_key = os.environ["DASHBOARD_SECRET_KEY"]


class DashboardRoutesTest(unittest.TestCase):
    def setUp(self):
        app.config.update(TESTING=True, SESSION_COOKIE_SECURE=False)
        dashboard._failures.clear()
        self.client = app.test_client()

    def login(self, password=None):
        return self.client.post("/login", data={
            "username": os.environ["DASHBOARD_USER"],
            "password": password or os.environ["DASHBOARD_PASSWORD"],
            "next": "/",
        })

    def test_login_page_is_open(self):
        response = self.client.get("/login")
        self.assertEqual(response.status_code, 200)
        self.assertIn("관제 센터 로그인".encode(), response.data)
        self.assertEqual(self.client.get("/static/images/harmony-logo.jpeg").status_code, 200)

    def test_locked_without_login(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])
        self.assertEqual(self.client.get("/api/data").status_code, 401)
        self.assertEqual(self.client.get("/static/js/dashboard.js").status_code, 302)

    def test_wrong_password(self):
        response = self.login(password="wrong")
        self.assertEqual(response.status_code, 401)
        self.assertIn("맞지 않습니다".encode(), response.data)
        self.assertEqual(self.client.get("/api/data").status_code, 401)

    def test_lock_after_failures(self):
        for _ in range(5):
            self.login(password="wrong")
        self.assertEqual(self.login().status_code, 429)

    def test_dashboard_renders_after_login(self):
        self.assertEqual(self.login().status_code, 302)
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Harmony Bridge".encode(), response.data)
        self.assertIn("MEASURED FACTS".encode(), response.data)
        self.assertIn("data-fact-tab=\"frequency\"".encode(), response.data)
        self.assertIn("로그아웃".encode(), response.data)
        self.assertNotIn("Hz 이하".encode(), response.data)

    def test_logout(self):
        self.login()
        response = self.client.post("/logout")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/api/data").status_code, 401)

    def test_next_must_be_local(self):
        response = self.client.post("/login", data={
            "username": os.environ["DASHBOARD_USER"],
            "password": os.environ["DASHBOARD_PASSWORD"],
            "next": "//example.com",
        })
        self.assertEqual(response.headers["Location"], "/")

    def test_health_check(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok"})

    def test_data_endpoint(self):
        self.login()
        response = self.client.get("/api/data")
        self.assertEqual(response.status_code, 200)
        self.assertIn("202-503", response.get_json())

    def test_report_is_open_without_login(self):
        response = self.client.post(
            "/api/report",
            json={
                "building": "202",
                "unit": "303",
                "avgNoise": 51,
                "maxNoise": 72,
                "vibration": 0.0018,
                "frequency": 130,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["report"]["status"], "심각")
        reports_db.pop("202-303", None)

    def test_invalid_report_is_rejected(self):
        response = self.client.post("/api/report", data="not-json")
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
