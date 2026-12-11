import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import database
from pricing_policy import safe_market_rate
from auth import create_user, find_user, normalize_phone_number

class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db_patch = patch.object(database, "DATABASE", Path(tmp.name) / "test.db")
        db_patch.start()
        self.addCleanup(db_patch.stop)
        database.initialize_database()
        from app import app
        self.client = app.test_client()
        self.start = (date.today() + timedelta(days=5)).isoformat()
        self.end = (date.today() + timedelta(days=7)).isoformat()

    def post(self, path, **data):
        with self.client.session_transaction() as state:
            token = state.get("_csrf")
        if not token:
            self.client.get("/login")
            with self.client.session_transaction() as state:
                token = state["_csrf"]
        return self.client.post(path, data={**data, "csrf_token": token})

    def test_welcome_smartmatch_matches_booking(self):
        self.assertEqual(self.post("/register", name="Demo", email="demo@example.test", password="password123", confirm_password="password123").status_code, 302)
        self.assertEqual(find_user("demo@example.test")["phone_number"], "")
        response = self.client.get("/smartmatch", query_string={"pickup_date":self.start,"return_date":self.end,"budget":"110.40","passengers":"2","category":"Any","priority":"savings"})
        self.assertIn(b"Nissan Versa", response.data)
        self.assertIn(b"CA$110.40", response.data)
        car = next(c for c in database.get_all_cars() if c["model"] == "Versa")
        _, token = database.create_reservation(car["id"], find_user("demo@example.test")["id"], self.start, self.end)
        self.assertEqual(database.get_reservation_by_token(token)["total_cents"], 11040)

    def test_phone_optional_and_validated(self):
        self.assertEqual(normalize_phone_number(""), "")
        self.assertEqual(normalize_phone_number("(519) 555-0123"), "+15195550123")
        with self.assertRaises(ValueError): normalize_phone_number("123")

    def test_pricing_policy(self):
        for market,count,tier in [(100,1,"Exact model"),(100,3,"Exact model"),(45000,2,"Exact model"),(45000,3,"Comparable category (no exact model found)"),(60000,3,"Exact model")]:
            self.assertIsNone(safe_market_rate(47200,market,count,tier)[0])
        self.assertEqual(safe_market_rate(47200,45000,3,"Same make and category")[0],45000)
        with self.assertRaises(ValueError): database.apply_rate_import([{"id":1,"old":47200,"new":100}])
        self.assertEqual(database.get_car(1)["daily_price_cents"],47200)
        self.assertEqual(len(database.recent_price_history()),0)

    def test_offer_limit(self):
        with self.assertRaises(ValueError): database.create_staff_offer("Free",100)
        database.create_staff_offer("Sale",50)

    def test_demo_and_health(self):
        self.assertEqual(self.client.get("/health").json,{"status":"ok"})
        create_user("Admin","admin@example.test","password123",role="admin")
        self.post("/login", email="admin@example.test",password="password123")
        response=self.post("/admin/prices", action="demo_market",live_car_id="1",pickup=self.start,**{"return":self.end})
        self.assertEqual(response.status_code,200)
        self.assertIn(b"Simulated data only",response.data)
        self.assertNotIn(b'value="apply_live"',response.data)
        self.assertEqual(database.get_car(1)["daily_price_cents"],47200)

    def test_market_dashboard_simulation_chart(self):
        create_user("Admin", "admin@example.test", "password123", role="admin")
        self.post("/login", email="admin@example.test", password="password123")
        response = self.post("/admin/prices", action="demo_market", live_car_id="1", pickup=self.start, **{"return": self.end})
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Market Intelligence", response.data)
        self.assertIn(b"CA$448.40", response.data)
        self.assertEqual(response.data.count(b'class="market-bar-row"'), 4)
        self.assertIn(b"Simulation only. No approval action is available.", response.data)
        self.assertNotIn(b'value="apply_live"', response.data)

    def test_market_dashboard_empty_and_error_states(self):
        create_user("Admin", "admin@example.test", "password123", role="admin")
        self.post("/login", email="admin@example.test", password="password123")
        response = self.client.get("/admin/prices")
        self.assertIn(b"Start a market comparison", response.data)
        self.assertIn(b"Additional reference source", response.data)
        self.assertNotIn(b'class="market-bar-row"', response.data)
        with patch("app.live_market_report", side_effect=ValueError("Provider unavailable")):
            response = self.post("/admin/prices", action="live_market", live_car_id="1", pickup=self.start, **{"return": self.end})
        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Provider unavailable", response.data)
        self.assertIn(b"Preview simulated rates", response.data)
        self.assertNotIn(b'value="apply_live"', response.data)
