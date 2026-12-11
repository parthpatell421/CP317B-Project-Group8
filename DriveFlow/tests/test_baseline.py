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

    def test_comparison_vehicles_are_seeded_once(self):
        cars = database.get_all_cars()
        corolla = next(car for car in cars if (car["make"], car["model"]) == ("Toyota", "Corolla"))
        self.assertEqual((corolla["category"], corolla["seats"]), ("Sedan", 5))
        with database.get_connection() as conn:
            conn.execute("UPDATE cars SET daily_price_cents = 12300 WHERE id = ?", (corolla["id"],))
        database.initialize_database()
        self.assertEqual(len(database.get_all_cars()), len(cars))
        self.assertEqual(database.get_car(corolla["id"])["daily_price_cents"], 12300)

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
            database.get_car(1)["daily_price_cents"] * 2 * 80 // 100,
        )

    def test_coupon_wallet_and_redemption(self):
        self.assertEqual(self.client.get("/my-coupons").status_code, 302)
        self.assertIn(b"20% off your first paid rental", self.client.get("/cars").data)
        self.register_customer()
        self.assertIn(b"1 use left", self.client.get("/my-coupons").data)
        start = date.today() + timedelta(days=7)
        for index in range(6):
            self.form.update(pickup_date=start.isoformat(),
                             return_date=(start + timedelta(days=1)).isoformat())
            token = self.reserve()
            row = database.get_reservation_by_token(token)
            self.assertEqual(bool(row["discount_cents"]), index == 0)
            self.post(f"/demo-checkout/{token}/submit", {"outcome": "Success"})
            start += timedelta(days=1)

        self.assertNotIn(b"20% off your first paid rental", self.client.get("/cars").data)
        wallet = self.client.get("/my-coupons").data
        self.assertIn(b"0 uses left", wallet)
        self.assertIn(b"Eligible categories: SUV", wallet)
        self.form.update(pickup_date=start.isoformat(),
                         return_date=(start + timedelta(days=1)).isoformat())
        token = self.reserve()
        checkout = self.client.get(f"/demo-checkout/{token}").data
        self.assertIn(b"Frequent renter", checkout)
        self.assertIn(b"Your usual ride", checkout)
        response = self.post(f"/demo-checkout/{token}/coupon", {"coupon_code": "LOYALTY15"})
        self.assertEqual(response.status_code, 302)
        row = database.get_reservation_by_token(token)
        self.assertEqual(row["total_cents"], database.get_car(1)["daily_price_cents"] * 85 // 100)
        self.post(f"/demo-checkout/{token}/submit", {
            "outcome": "Success", "reviewed_total_cents": str(row["total_cents"]),
        })
        self.assertEqual(database.wallet_for(row["user_id"])["loyalty"], 0)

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

    def test_staff_offers_can_be_published_paused_and_redeemed_once(self):
        from auth import create_user
        self.assertEqual(self.client.get("/admin/offers").status_code, 302)
        create_user("Staff", "staff@example.test", "staff-pass", role="admin")
        credentials = {"email": "staff@example.test", "password": "staff-pass"}
        self.assertEqual(self.post("/login", credentials).status_code, 302)
        self.assertEqual(self.client.get("/admin/offers").status_code, 200)
        self.assertEqual(self.post("/admin/offers", {"name": "Weekend", "percent": "101"}).status_code, 400)
        self.assertEqual(self.post("/admin/offers", {"name": "Weekend", "percent": "25"}).status_code, 302)
        offer = database.list_staff_offers()[0]
        toggle = f"/admin/offers/{offer['id']}/availability"
        self.assertEqual(self.post(toggle, {"active": "0"}).status_code, 302)
        self.assertEqual(self.post("/logout", {}).status_code, 302)
        self.register_customer()
        self.assertEqual(self.post(toggle, {"active": "1"}).status_code, 403)
        self.assertNotIn(b"Weekend", self.client.get("/my-coupons").data)
        self.assertEqual(self.post("/logout", {}).status_code, 302)
        self.assertEqual(self.post("/login", credentials).status_code, 302)
        self.assertEqual(self.post(toggle, {"active": "1"}).status_code, 302)
        self.assertEqual(self.post("/logout", {}).status_code, 302)
        self.assertEqual(self.post("/login", {"email": "test@example.test", "password": "test-password"}).status_code, 302)
        self.assertIn(b"Weekend", self.client.get("/my-coupons").data)
        code = f"STAFF_{offer['id']}"
        first = self.reserve()
        self.assertEqual(self.post(f"/demo-checkout/{first}/coupon", {"coupon_code": code}).status_code, 400)
        self.assertEqual(self.post(f"/demo-checkout/{first}/submit", {"outcome": "Success"}).status_code, 302)
        start = date.fromisoformat(self.form["return_date"])
        self.form.update(pickup_date=start.isoformat(), return_date=(start + timedelta(days=1)).isoformat())
        second = self.reserve()
        self.assertEqual(self.post(f"/demo-checkout/{second}/coupon", {"coupon_code": code}).status_code, 302)
        self.assertEqual(database.get_reservation_by_token(second)["total_cents"], database.get_car(1)["daily_price_cents"] * 75 // 100)
        self.assertEqual(self.post(f"/demo-checkout/{second}/submit", {"outcome": "Success"}).status_code, 302)
        self.assertNotIn(b"Weekend", self.client.get("/my-coupons").data)

    def test_posted_rates_are_reference_only_and_preserve_existing_quotes(self):
        from auth import create_user
        with patch("app.check_rent_trip_rates", return_value=[("Porsche Cayenne", "SUV", 46000)]):
            self.assertEqual(self.client.get("/admin/prices").status_code, 302)
            self.register_customer()
            self.assertEqual(self.client.get("/admin/prices").status_code, 403)
            old = database.get_car(2)["daily_price_cents"]
            booking_id, token = database.create_reservation(
                2, 1, self.form["pickup_date"], self.form["return_date"],
            )
            quoted = database.get_reservation_by_token(token)["total_cents"]
            self.post("/logout", {})
            create_user("Staff", "rates@example.test", "staff-pass", role="admin")
            self.post("/login", {"email": "rates@example.test", "password": "staff-pass"})
            self.assertEqual(self.post("/admin/prices", {"action": "apply"}).status_code, 400)
            self.assertNotIn(b"Preview sample rates", self.client.get("/admin/prices").data)
            preview = self.post("/admin/prices", {"action": "rent_trip_posted"})
            self.assertIn(b"Advertised price reference", preview.data)
            self.assertEqual(database.get_car(2)["daily_price_cents"], old)
            self.assertEqual(self.post("/admin/prices", {"action": "apply", "car_id": "2"}).status_code, 400)
            self.assertEqual(database.get_car(2)["daily_price_cents"], old)
            self.assertEqual(database.get_reservation_by_token(token)["total_cents"], quoted)

    def test_reefapi_defaults_to_toronto_and_accepts_other_cities(self):
        import json
        from io import BytesIO
        from price_import import live_market_report

        car = database.get_car(1)
        dates = self.form["pickup_date"], self.form["return_date"]
        with patch.dict("os.environ", {"DRIVEFLOW_REEF_API_KEY": "test-key"}):
            with patch("price_import.build_opener") as opener:
                for location, query in (
                    ((), "Toronto, Ontario, Canada"),
                    (("ottawa",), "Ottawa, Ontario, Canada"),
                ):
                    opener.return_value.open.return_value = BytesIO(b'{"data":{"offers":[]}}')
                    report = live_market_report(*dates, car["category"], car, *location)
                    body = json.loads(opener.return_value.open.call_args.args[0].data)
                    self.assertEqual(body["query"], query)
                    self.assertFalse(body["prefer_airport"])
                    self.assertEqual(report["offer_count"], 0)
                with self.assertRaisesRegex(ValueError, "valid competitor search location"):
                    live_market_report(*dates, car["category"], car, "pearson")
                self.assertEqual(opener.return_value.open.call_count, 2)

    def test_live_category_price_is_reference_only(self):
        from auth import create_user
        create_user("Staff", "live@example.test", "staff-pass", role="admin")
        self.post("/login", {"email": "live@example.test", "password": "staff-pass"})
        from datetime import date
        from price_import import compare_live_vehicle

        pickup, returned = self.form["pickup_date"], self.form["return_date"]
        offers = [
            {"supplier": {"name": "Rental A"}, "price": {"currency": "CAD", "amount": 180},
             "vehicle": {"name": "Toyota RAV4", "category": "Compact SUV"}},
            {"supplier": {"name": "Rental B"}, "price": {"currency": "USD", "amount": 100},
             "vehicle": {"name": "Nissan Rogue", "category": "SUV"}},
            {"supplier": {"name": "Rental A"}, "price": {"currency": "CAD", "amount": 380},
             "vehicle": {"name": "Ford Escape", "category": "SUV"}},
            {"supplier": {"name": "Rental C"}, "price": {"currency": "CAD", "amount": 220},
             "vehicle": {"name": "Hyundai Tucson", "category": "SUV"}},
        ]
        report = compare_live_vehicle(offers, database.get_car(1),
                                      date.fromisoformat(pickup), date.fromisoformat(returned), "waterloo")
        with patch("app.live_market_report", return_value=report) as lookup:
            response = self.post("/admin/prices", {
                "action": "live_market", "live_car_id": "1",
                "pickup": pickup, "return": returned, "live_location": "waterloo",
            })
        self.assertEqual(lookup.call_args.args[-1], "waterloo")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'<option value="waterloo" selected>', response.data)
        self.assertIn(b'<option value="1" selected>', response.data)
        self.assertIn(b"returned <strong>4</strong> offer(s)", response.data)
        self.assertIn(b"Toyota RAV4", response.data)
        self.assertNotIn(b"Rental B", response.data)
        self.assertIn(b"Comparable category (no exact model found)", response.data)
        self.assertNotIn(b'value="apply_live"', response.data)
        self.assertIn(b"Waterloo, Ontario", response.data)
        self.assertIn(b"CA$100.00", response.data)
        self.assertIn(b"Category-only comparisons are reference only", response.data)
        self.assertEqual(self.post("/admin/prices", {"action": "apply_live", "car_id": "1"}).status_code, 400)
        self.assertEqual(database.get_car(1)["daily_price_cents"], 47200)

    def test_reefapi_prefers_same_make_over_cheaper_category_quotes(self):
        from price_import import compare_live_vehicle

        car = database.get_car(1)
        quotes = [
            ("Enterprise", "Mercedes-Benz GLC-Class", "117.43"),
            ("National", "Mercedes-Benz GLC-Class", "146.70"),
            ("Swift", "Mercedes-Benz GLB Class", "173.34"),
            ("Alamo", "Mercedes-Benz GLC-Class", "175.99"),
            ("Enterprise", "Hyundai Venue", "37.78"),
        ]
        offers = [
            {"supplier": {"name": supplier}, "price": {"currency": "CAD", "amount": amount},
             "vehicle": {"name": name, "category": "SUV"}}
            for supplier, name, amount in quotes
        ]
        start = date.today() + timedelta(days=1)
        report = compare_live_vehicle(offers, car, start, start + timedelta(days=1))
        self.assertEqual(report["pricing_tier"], "Same make and category")
        self.assertEqual(report["pricing_count"], 4)
        self.assertEqual(report["market_daily"], 16002)
        self.assertIsNone(report["suggested_daily"])

    def test_reefapi_apply_updates_only_the_reviewed_catalogue_rate(self):
        from auth import create_user
        from price_import import compare_live_vehicle

        self.register_customer()
        _, booking_token = database.create_reservation(
            3, 1, self.form["pickup_date"], self.form["return_date"],
        )
        booked_total = database.get_reservation_by_token(booking_token)["total_cents"]
        self.post("/logout", {})
        create_user("Staff", "apply-live@example.test", "staff-pass", role="admin")
        self.post("/login", {"email": "apply-live@example.test", "password": "staff-pass"})

        start = date.fromisoformat(self.form["return_date"]) + timedelta(days=1)
        end = start + timedelta(days=2)
        car = database.get_car(3)
        other_rate = database.get_car(2)["daily_price_cents"]
        report = compare_live_vehicle([
            *[{"supplier": {"name": name}, "price": {"currency": "CAD", "amount": amount},
               "vehicle": {"name": f"{car['make']} {car['model']}", "category": car["category"]}}
              for name, amount in (("Example A", 660), ("Example B", 680), ("Example C", 700))],
            {"supplier": {"name": "Alternative"}, "price": {"currency": "CAD", "amount": 40},
             "vehicle": {"name": "Toyota Corolla", "category": car["category"]}},
        ], car, start, end)
        with patch("app.live_market_report", return_value=report):
            preview = self.post("/admin/prices", {
                "action": "live_market", "live_car_id": "3",
                "pickup": start.isoformat(), "return": end.isoformat(),
            })
        self.assertIn(b"Apply suggested rate", preview.data)
        self.assertEqual(database.get_car(3)["daily_price_cents"], car["daily_price_cents"])
        with self.client.session_transaction() as state:
            token = state["price_preview"]["token"]
        apply = {"action": "apply_live", "car_id": "3", "preview_token": token}
        self.assertEqual(self.post("/admin/prices", {**apply, "preview_token": "stale"}).status_code, 400)
        self.assertEqual(self.post("/admin/prices", {**apply, "car_id": "2"}).status_code, 400)
        result = self.post("/admin/prices", {**apply, "new": "1"})
        self.assertEqual(result.status_code, 302)
        self.assertIn(b"Updated 1 vehicle rate.", self.client.get(result.location).data)
        self.assertEqual(database.get_car(3)["daily_price_cents"], 34000)
        history = database.recent_price_history()
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["new_cents"], 34000)
        self.assertEqual(history[0]["source"], "reefapi")
        self.assertEqual(database.get_car(2)["daily_price_cents"], other_rate)
        self.assertEqual(database.get_reservation_by_token(booking_token)["total_cents"], booked_total)
        self.assertEqual(self.post("/admin/prices", apply).status_code, 400)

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
