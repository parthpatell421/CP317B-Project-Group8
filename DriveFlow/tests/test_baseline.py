import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import database


class DriveFlowBaselineTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        db_patch = patch.object(
            database, "DATABASE",
            Path(temp.name) / "test.db"
        )
        db_patch.start()
        self.addCleanup(db_patch.stop)

        database.initialize_database()

        from app import app

        app.config["TESTING"] = True
        self.client = app.test_client()

        start = date.today() + timedelta(days=7)

        self.form = {
            "customer_name": "Test Customer",
            "customer_email": "test@example.test",
            "pickup_date": start.isoformat(),
            "return_date": (
                start + timedelta(days=2)
            ).isoformat(),
        }

    def post(self, path, data):
        with self.client.session_transaction() as state:
            token = state.get("_csrf")
        if token is None:
            self.client.get("/login")
            with self.client.session_transaction() as state:
                token = state["_csrf"]
        return self.client.post(path, data={**data, "csrf_token": token})

    def register_customer(self, email="test@example.test"):
        return self.post("/register", {
            "name": "Test Customer", "email": email,
            "password": "test-password", "confirm_password": "test-password",
            "role": "admin",
        })

    def reserve(self):
        with self.client.session_transaction() as state:
            signed_in = state.get("user_id")
        if not signed_in:
            self.assertEqual(self.register_customer().status_code, 302)
        response = self.post(
            "/reserve/1", data=self.form
        )
        self.assertEqual(response.status_code, 302)
        return response.headers["Location"].rsplit("/", 1)[-1]

    def test_public_pages(self):
        for path in ("/", "/cars", "/cars?category=SUV"):
            with self.subTest(path=path):
                self.assertEqual(
                    self.client.get(path).status_code, 200
                )

        self.assertEqual(self.client.get("/cars/1").status_code, 302)
        self.register_customer()
        self.assertEqual(self.client.get("/cars/1").status_code, 200)
        self.assertEqual(self.client.get("/cars/999999").status_code, 404)

    def test_reservation_price_and_status(self):
        token = self.reserve()
        booking = database.get_reservation_by_token(token)

        self.assertEqual(booking["status"], "Pending")
        self.assertEqual(booking["customer_email"], "test@example.test")
        self.assertIsNotNone(booking["user_id"])

        self.assertEqual(
            booking["total_cents"],
            database.get_car(1)["daily_price_cents"] * 2,
        )

    def test_overlapping_reservation_rejected(self):
        self.reserve()

        response = self.post(
            "/reserve/1", data=self.form
        )

        self.assertEqual(response.status_code, 400)

    def test_invalid_dates_rejected(self):
        self.register_customer()
        self.form["return_date"] = self.form["pickup_date"]

        self.assertEqual(
            self.post(
                "/reserve/1", data=self.form
            ).status_code, 400
        )

    def test_payment_lifecycle(self):
        token = self.reserve()
        url = f"/demo-checkout/{token}/submit"

        self.assertEqual(
            self.client.get(
                f"/demo-checkout/{token}"
            ).status_code, 200
        )

        self.assertEqual(
            self.post(
                url, data={"outcome": "Failed"}
            ).status_code, 302
        )

        self.assertEqual(
            database.get_reservation_by_token(token)["status"],
            "Pending",
        )

        self.assertEqual(
            self.post(
                url, data={"outcome": "Success"}
            ).status_code, 302
        )

        self.assertEqual(
            database.get_reservation_by_token(token)["status"],
            "Confirmed",
        )

        self.assertEqual(
            self.post(
                url, data={"outcome": "Success"}
            ).status_code, 400
        )

    def test_anonymous_admin_access_denied(self):
        response = self.client.get("/admin")
        self.assertIn(
            response.status_code, (302, 303, 401, 403)
        )

    def test_anonymous_admin_cannot_add_vehicle(self):
        before = len(database.get_all_cars())

        self.post("/admin/add", data={
            "make": "Test",
            "model": "Test",
            "category": "SUV",
            "seats": "5",
            "daily_price": "90",
        })

        self.assertEqual(
            len(database.get_all_cars()), before
        )


    def test_registration_and_hashing(self):
        from auth import find_user
        self.assertEqual(self.register_customer().status_code, 302)
        user = find_user("TEST@example.test")
        self.assertEqual(user["role"], "customer")
        self.assertNotEqual(user["password_hash"], "test-password")
        self.assertEqual(self.register_customer("TEST@example.test").status_code, 400)

    def test_registration_validation(self):
        response = self.post("/register", {
            "name": "Test", "email": "invalid", "password": "short",
            "confirm_password": "short",
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.post("/register", {
            "name": "Test", "email": "test@example.test",
            "password": "test-password", "confirm_password": "different",
        }).status_code, 400)

    def test_login_logout_and_roles(self):
        self.register_customer()
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.client.get("/my-reservations").status_code, 200)
        self.assertEqual(self.post("/logout", {}).status_code, 302)
        self.assertEqual(self.client.get("/my-reservations").status_code, 302)
        self.assertEqual(self.post("/login", {
            "email": "test@example.test", "password": "wrong",
        }).status_code, 400)
        self.assertEqual(self.post("/login", {
            "email": "TEST@example.test", "password": "test-password",
        }).status_code, 302)

    def test_admin_cli_and_access(self):
        from app import app
        runner = app.test_cli_runner()
        result = runner.invoke(args=["create-admin", "--name", "Staff",
                                     "--email", "staff@example.test",
                                     "--password", "staff-pass"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(self.post("/login", {
            "email": "staff@example.test", "password": "staff-pass",
        }).status_code, 302)
        self.assertEqual(self.client.get("/admin").status_code, 200)
        self.assertEqual(self.client.get("/admin/reservations").status_code, 200)
        self.assertEqual(self.post("/admin/add", {
            "make": "Test", "model": "Test", "category": "SUV",
            "seats": "5", "daily_price": "90",
        }).status_code, 302)
        self.assertEqual(self.client.get("/my-reservations").status_code, 403)

    def test_guests_cannot_book(self):
        self.assertEqual(self.post("/reserve/1", self.form).status_code, 302)
        self.assertEqual(len(database.get_all_reservations()), 0)

    def test_reservation_ownership(self):
        token = self.reserve()
        self.assertEqual(self.client.get(f"/reservation/{token}", follow_redirects=True).status_code, 200)
        self.assertIn(b"#1", self.client.get("/my-reservations").data)
        self.post("/logout", {})
        self.register_customer("other@example.test")
        self.assertEqual(self.client.get(f"/reservation/{token}").status_code, 404)
        self.assertEqual(self.client.get(f"/demo-checkout/{token}").status_code, 404)
        self.assertEqual(self.post(f"/demo-checkout/{token}/submit", {"outcome": "Success"}).status_code, 404)
        self.assertEqual(self.client.get(f"/demo-payment-result/{token}").status_code, 404)
        self.assertIn(b"You have no reservations yet.", self.client.get("/my-reservations").data)

    def test_no_csrf_token_rejected(self):
        self.register_customer()
        self.assertEqual(self.client.post("/reserve/1", data=self.form).status_code, 400)
        self.assertEqual(len(database.get_all_reservations()), 0)


if __name__ == "__main__":
    unittest.main()
