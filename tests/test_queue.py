import os
import tempfile
import unittest
from unittest.mock import patch

from werkzeug.security import generate_password_hash

from app import create_app
from app.db import get_db


class ClinicQueueTests(unittest.TestCase):
    def setUp(self):
        self.fd, self.path = tempfile.mkstemp(suffix=".db")
        self.app = create_app({"TESTING": True, "DATABASE": self.path, "SECRET_KEY": "test"})
        with self.app.app_context():
            db = get_db()
            db.execute(
                "INSERT INTO users (full_name, phone, password_hash, role) VALUES (?, ?, ?, ?)",
                ("Staff", "0200000000", generate_password_hash("staff123"), "staff"),
            )
            db.commit()
        patcher = patch("app.sms.send_sms", return_value=True)
        self.sms = patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        os.close(self.fd)
        os.remove(self.path)

    # --- helpers ---
    def post(self, client, url, data=None):
        with client.session_transaction() as s:
            s["csrf"] = "tok"
        return client.post(url, data=dict(data or {}, csrf_token="tok"))

    def login(self, phone, password):
        client = self.app.test_client()
        self.post(client, "/login", {"phone": phone, "password": password})
        return client

    def patient(self, name, phone):
        client = self.app.test_client()
        self.post(client, "/register", {"full_name": name, "phone": phone, "password": "secret1"})
        self.post(client, "/login", {"phone": phone, "password": "secret1"})
        return client

    def staff(self):
        return self.login("0200000000", "staff123")

    def join(self, client, service="Dental"):
        return self.post(client, "/join", {"service": service})

    def rows(self, sql, args=()):
        with self.app.app_context():
            return [dict(r) for r in get_db().execute(sql, args).fetchall()]

    # --- accounts ---
    def test_register_and_login(self):
        self.assertEqual(self.patient("Ama", "0241111111").get("/dashboard").status_code, 200)

    def test_duplicate_phone_is_rejected(self):
        self.patient("Ama", "0241111111")
        self.post(self.app.test_client(), "/register",
                  {"full_name": "Kofi", "phone": "0241111111", "password": "secret1"})
        self.assertEqual(len(self.rows("SELECT * FROM users WHERE phone = ?", ("0241111111",))), 1)

    def test_weak_password_is_rejected(self):
        self.post(self.app.test_client(), "/register",
                  {"full_name": "Ama", "phone": "0241111111", "password": "123"})
        self.assertEqual(self.rows("SELECT * FROM users WHERE phone = ?", ("0241111111",)), [])

    def test_post_without_csrf_token_is_rejected(self):
        r = self.app.test_client().post("/register", data={"full_name": "Ama", "phone": "0241111111",
                                                           "password": "secret1"})
        self.assertEqual(r.status_code, 400)

    def test_logout_requires_post(self):
        client = self.patient("Ama", "0241111111")
        self.assertEqual(client.get("/logout").status_code, 405)
        self.post(client, "/logout")
        self.assertEqual(client.get("/dashboard").status_code, 302)

    # --- queue ---
    def test_join_queue_assigns_sequential_numbers(self):
        self.join(self.patient("Ama", "0241111111"))
        self.join(self.patient("Kofi", "0242222222"), "Pharmacy")
        numbers = [r["queue_number"] for r in self.rows("SELECT queue_number FROM queue_entries ORDER BY id")]
        self.assertEqual(numbers, [1, 2])

    def test_patient_cannot_join_twice(self):
        client = self.patient("Ama", "0241111111")
        self.join(client)
        self.join(client)
        self.assertEqual(len(self.rows("SELECT * FROM queue_entries")), 1)

    def test_position_and_eta_on_dashboard(self):
        self.join(self.patient("A", "0241111111"))
        me = self.patient("B", "0242222222")
        self.join(me)
        html = me.get("/dashboard").get_data(as_text=True)
        self.assertIn("1</b><span>person ahead", html)
        self.assertIn("10 min", html)

    def test_landing_board_shows_waiting_count(self):
        self.join(self.patient("Ama", "0241111111"))
        self.assertIn("1 waiting", self.app.test_client().get("/").get_data(as_text=True))

    # --- staff ---
    def test_staff_pages_require_staff_login(self):
        self.assertEqual(self.app.test_client().get("/staff").status_code, 302)
        self.assertEqual(self.patient("Ama", "0241111111").get("/staff").status_code, 302)
        self.assertEqual(self.staff().get("/staff").status_code, 200)

    def test_call_next_updates_status_and_sends_sms(self):
        self.join(self.patient("Ama", "0241111111"))
        self.sms.reset_mock()
        self.post(self.staff(), "/staff/call-next")
        self.assertEqual(self.rows("SELECT status FROM queue_entries")[0]["status"], "called")
        self.sms.assert_called_once()
        self.assertEqual(self.sms.call_args[0][0], "0241111111")

    def test_near_alert_goes_to_patient_at_threshold(self):
        for i in range(4):
            self.join(self.patient(f"P{i}", f"024000000{i}"))
        self.sms.reset_mock()
        self.post(self.staff(), "/staff/call-next")
        recipients = [c[0][0] for c in self.sms.call_args_list]
        self.assertIn("0240000000", recipients)
        self.assertIn("0240000003", recipients)

    def test_paused_queue_does_not_call(self):
        self.join(self.patient("Ama", "0241111111"))
        staff = self.staff()
        self.post(staff, "/staff/pause")
        self.post(staff, "/staff/call-next")
        self.assertEqual(self.rows("SELECT status FROM queue_entries")[0]["status"], "waiting")

    def test_failed_sms_does_not_break_queue(self):
        self.sms.return_value = False
        self.join(self.patient("Ama", "0241111111"))
        self.assertEqual(len(self.rows("SELECT * FROM queue_entries")), 1)
        self.assertEqual(self.rows("SELECT success FROM notification_log")[0]["success"], 0)

    def test_walk_in_without_phone(self):
        self.post(self.staff(), "/staff/walk-in", {"name": "Yaw", "phone": "", "service": "Lab test"})
        self.assertEqual(self.rows("SELECT name FROM queue_entries")[0]["name"], "Yaw")


if __name__ == "__main__":
    unittest.main()
