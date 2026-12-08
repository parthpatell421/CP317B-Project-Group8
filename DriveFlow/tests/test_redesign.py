"""Regression tests for redesigned, connected customer journeys."""
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

import database


class RedesignTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db_patch = patch.object(database, "DATABASE", Path(tmp.name) / "test.db")
        db_patch.start()
        self.addCleanup(db_patch.stop)
        database.initialize_database()
        from app import app
        self.client = app.test_client()
        self.start = (date.today() + timedelta(days=7)).isoformat()
        self.end = (date.today() + timedelta(days=9)).isoformat()

    def post(self, path, **values):
        with self.client.session_transaction() as session:
            csrf = session.get("_csrf")
        if not csrf:
            self.client.get("/login")
            with self.client.session_transaction() as session:
                csrf = session["_csrf"]
        return self.client.post(path, data={"csrf_token": csrf, **values})

    def signup(self, **extra):
        return self.post("/register", name="Saad Demo", email="customer@example.test",
                         password="test-password", confirm_password="test-password", **extra)

    def search(self, **extra):
        return self.client.get("/cars", query_string={
            "pickup_date": self.start, "return_date": self.end, **extra
        })

    def reserve(self):
        self.signup()
        response = self.post("/reserve/3", pickup_date=self.start, return_date=self.end)
        self.assertEqual(response.status_code, 302)
        return response.headers["Location"].rsplit("/", 1)[-1]

    def test_guest_selection_restored_after_signup(self):
        destination = f"/cars/3?pickup_date={self.start}&return_date={self.end}&section=reviews"
        response = self.client.get(destination)
        self.assertEqual(response.status_code, 302)
        next_url = parse_qs(urlsplit(response.headers["Location"]).query)["next"][0]
        self.assertEqual(next_url, destination)
        self.assertEqual(self.signup(next=next_url).headers["Location"], destination)
        page = self.client.get(destination)
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Great choice, Saad.", page.data)
        self.assertIn(self.start.encode(), page.data)
        self.assertIn(b"CA$716.00", page.data)

    def test_login_rejects_external_redirect(self):
        redirect = self.signup(next="//example.com/cars/3")
        self.assertEqual(redirect.headers["Location"], "/cars")

    def test_date_aware_catalogue_and_boundary(self):
        token = self.reserve()
        self.assertNotIn(b"Honda Accord", self.search().data)
        boundary = self.client.get("/cars", query_string={"pickup_date": self.end,
                       "return_date": (date.fromisoformat(self.end) + timedelta(days=1)).isoformat()})
        self.assertIn(b"Honda Accord", boundary.data)
        self.assertEqual(database.get_reservation_by_token(token)["status"], "Pending")

    def test_reviews_sort_filter_and_unrated(self):
        with database.get_connection() as conn:
            conn.executemany("INSERT INTO reviews(car_id,reviewer_name,rating,comment) VALUES(?,?,?,?)",
                             [(1,"One",5,"Good"),(1,"Two",4,"Good"),(3,"Three",3,"Okay")])
        result = self.search(sort="rating")
        self.assertIn(b"4.5/5", result.data)
        self.assertIn(b"(2 reviews)", result.data)
        self.assertIn(b"No reviews yet", result.data)
        self.assertLess(result.data.index(b"Mercedes-Benz GLE"), result.data.index(b"Honda Accord"))
        filtered = self.search(min_rating="4.5", view="grid")
        self.assertIn(b"Mercedes-Benz GLE", filtered.data)
        self.assertNotIn(b"Honda Accord", filtered.data)

    def test_search_validation_and_filters(self):
        self.assertEqual(self.search(return_date=self.start).status_code, 400)
        self.assertEqual(self.search(max_rate="NaN").status_code, 400)
        self.assertEqual(self.search(passengers="31").status_code, 400)
        result = self.search(max_rate="400", category="Sedan", view="list")
        self.assertIn(b"Honda Accord", result.data)
        self.assertNotIn(b"Audi A5", result.data)
        self.assertIn(b"CA$716.00", result.data)

    def test_checkout_single_step_and_release(self):
        token = self.reserve()
        response = self.client.get(f"/reservation/{token}")
        self.assertEqual(response.headers["Location"], f"/demo-checkout/{token}")
        checkout = self.client.get(response.headers["Location"])
        self.assertIn(b"Review &amp; checkout", checkout.data)
        self.assertEqual(database.get_reservation_by_token(token)["status"], "Pending")
        response = self.post(f"/reservation/{token}/release")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(database.get_reservation_by_token(token)["status"], "Cancelled")
        self.assertIn(b"Honda Accord", self.search().data)

    def test_expired_hold_releases_vehicle_and_rejects_payment(self):
        token = self.reserve()
        with database.get_connection() as conn:
            conn.execute("UPDATE reservations SET hold_expires_at=datetime('now','-1 minute') WHERE access_token=?", (token,))
        self.assertIn(b"Honda Accord", self.search().data)
        self.assertEqual(database.get_reservation_by_token(token)["status"], "Expired")
        self.assertEqual(self.post(f"/demo-checkout/{token}/submit", outcome="Success").status_code, 400)

    def test_release_ownership_and_confirmed_protection(self):
        token = self.reserve()
        self.post(f"/demo-checkout/{token}/submit", outcome="Success")
        self.assertEqual(self.post(f"/reservation/{token}/release").status_code, 400)
        self.post("/logout")
        self.post("/register", name="Other", email="other@example.test",
                  password="test-password", confirm_password="test-password")
        self.assertEqual(self.post(f"/reservation/{token}/release").status_code, 404)

    def test_local_static_assets(self):
        for asset in ("css/style.css", "js/theme.js", "fonts/Inter.woff2", "images/hero.jpg"):
            response = self.client.get("/static/" + asset)
            self.assertEqual(response.status_code, 200)
            response.close()


if __name__ == "__main__":
    unittest.main()
