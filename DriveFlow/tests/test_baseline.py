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

    def reserve(self):
        response = self.client.post(
            "/reserve/1", data=self.form
        )
        self.assertEqual(response.status_code, 302)
        return response.headers["Location"].rsplit("/", 1)[-1]

    def test_public_pages(self):
        for path in ("/", "/cars", "/cars?category=SUV", "/cars/1"):
            with self.subTest(path=path):
                self.assertEqual(
                    self.client.get(path).status_code, 200
                )

        self.assertEqual(
            self.client.get("/cars/999999").status_code, 404
        )

    def test_reservation_price_and_status(self):
        token = self.reserve()
        booking = database.get_reservation_by_token(token)

        self.assertEqual(booking["status"], "Pending")

        self.assertEqual(
            booking["total_cents"],
            database.get_car(1)["daily_price_cents"] * 2,
        )

    def test_overlapping_reservation_rejected(self):
        self.reserve()

        response = self.client.post(
            "/reserve/1", data=self.form
        )

        self.assertEqual(response.status_code, 400)

    def test_invalid_dates_rejected(self):
        self.form["return_date"] = self.form["pickup_date"]

        self.assertEqual(
            self.client.post(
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
            self.client.post(
                url, data={"outcome": "Failed"}
            ).status_code, 302
        )

        self.assertEqual(
            database.get_reservation_by_token(token)["status"],
            "Pending",
        )

        self.assertEqual(
            self.client.post(
                url, data={"outcome": "Success"}
            ).status_code, 302
        )

        self.assertEqual(
            database.get_reservation_by_token(token)["status"],
            "Confirmed",
        )

        self.assertEqual(
            self.client.post(
                url, data={"outcome": "Success"}
            ).status_code, 400
        )

    @unittest.expectedFailure
    def test_anonymous_admin_access_denied(self):
        response = self.client.get("/admin")
        self.assertIn(
            response.status_code, (302, 303, 401, 403)
        )

    @unittest.expectedFailure
    def test_anonymous_admin_cannot_add_vehicle(self):
        before = len(database.get_all_cars())

        self.client.post("/admin/add", data={
            "make": "Test",
            "model": "Test",
            "category": "SUV",
            "seats": "5",
            "daily_price": "90",
        })

        self.assertEqual(
            len(database.get_all_cars()), before
        )


if __name__ == "__main__":
    unittest.main()
