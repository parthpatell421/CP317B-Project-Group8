import html
import re
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import database
from smartmatch import rank_vehicles


class SmartMatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db_patch = patch.object(database, "DATABASE", Path(temp.name) / "test.db")
        db_patch.start()
        self.addCleanup(db_patch.stop)
        database.initialize_database()
        # Keep ranking scenarios tied to the four-vehicle test fleet.
        with database.get_connection() as conn:
            conn.execute("DELETE FROM cars WHERE id > 4")
        from app import app
        self.client = app.test_client()
        self.start = date.today() + timedelta(days=7)
        self.end = self.start + timedelta(days=2)
        self.criteria = {
            "pickup_date": self.start.isoformat(), "return_date": self.end.isoformat(),
            "passengers": "2", "budget": "1500", "category": "Any", "priority": "balanced",
        }

    def search(self, **overrides):
        return self.client.get("/smartmatch", query_string={**self.criteria, **overrides})

    def test_entry_and_ranked_results(self):
        self.assertIn(b"Find your SmartMatch", self.client.get("/smartmatch").data)
        result = self.search()
        self.assertEqual(result.status_code, 200)
        self.assertIn(b"TOP MATCH", result.data)
        self.assertIn(b"Honda Accord", result.data)
        self.assertIn(b"CA$716.00", result.data)
        self.assertIn(b"4 eligible vehicles", result.data)
        self.assertLess(result.data.index(b"Honda Accord"), result.data.index(b"Mercedes-Benz GLE"))
        self.assertEqual(len(database.get_all_reservations()), 0)

    def test_simple_view_hides_fit_scores_and_links_to_full_details(self):
        response = self.search(category="SUV", priority="savings", budget="2000")
        page = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        for tier, label in (("top", "TOP MATCH"), ("middle", "SECOND CHOICE"),
                            ("lower", "THIRD CHOICE")):
            self.assertIn(f'recommendation-{tier} recommendation-link', page)
            self.assertIn(label, page)
        self.assertNotIn('aria-label="Fit score"', page)
        self.assertNotIn('class="breakdown score-breakdown"', page)
        self.assertNotIn('/100', page)
        self.assertNotIn('How we calculate your fit score', page)

        # Every coloured badge opens the same ranked search at its own vehicle.
        links = re.findall(r'class="recommendation-badge recommendation-\w+ recommendation-link" href="([^"]+)"', page)
        self.assertEqual(len(links), 3)
        anchors = set()
        for link in links:
            url = urlsplit(html.unescape(link))
            criteria = parse_qs(url.query)
            criteria = {key: value[0] for key, value in criteria.items()}
            self.assertEqual(criteria, {**self.criteria, "category": "SUV",
                                        "priority": "savings", "budget": "2000",
                                        "view": "details"})
            anchors.add(url.fragment)
            detailed = self.client.get(f"{url.path}?{url.query}")
            detail_page = detailed.get_data(as_text=True)
            self.assertEqual(detailed.status_code, 200)
            self.assertIn(f'id="{url.fragment}"', detail_page)
            self.assertEqual(detail_page.count('aria-label="Fit score"'), 3)
            self.assertEqual(detail_page.count('class="breakdown score-breakdown"'), 3)
            self.assertIn("How we calculate your fit score", detail_page)
            self.assertIn("remaining in budget", detail_page)
            self.assertIn("Simple view", detail_page)
            # The detailed view never changes the order or the reservation links.
            self.assertEqual(re.findall(r'<article id="match-(\d+)"', page),
                             re.findall(r'<article id="match-(\d+)"', detail_page))
            self.assertEqual(re.findall(r'href="(/cars/[^"]+)"', page),
                             re.findall(r'href="(/cars/[^"]+)"', detail_page))
            # Locate the simple-view navigation by the fragment and no view parameter.
            simple_links = [html.unescape(href) for href in re.findall(r'href="([^"]+)"', detail_page)
                            if href.startswith("/smartmatch?") and href.endswith("#matches")]
            self.assertEqual(len(simple_links), 1)
            simple_url = urlsplit(simple_links[0])
            self.assertNotIn("view", parse_qs(simple_url.query))
            simple = self.client.get(f"{simple_url.path}?{simple_url.query}")
            self.assertNotIn(b'aria-label="Fit score"', simple.data)
        self.assertEqual(len(anchors), 3)

    def test_recommendation_colours_for_one_two_or_no_eligible_vehicles(self):
        for budget, count in (("716", 1), ("950", 2), ("1", 0)):
            with self.subTest(budget=budget):
                result = self.search(budget=budget)
                page = result.get_data(as_text=True)
                self.assertEqual(page.count("recommendation-link"), count)
                self.assertEqual("recommendation-top recommendation-link" in page, count >= 1)
                self.assertEqual("recommendation-middle recommendation-link" in page, count >= 2)
                self.assertNotIn("recommendation-lower recommendation-link", page)

    def test_detailed_view_validation_and_empty_results(self):
        self.assertEqual(self.search(view="details", budget="NaN").status_code, 400)
        response = self.search(view="details", budget="1")
        self.assertIn(b"No eligible vehicles", response.data)
        self.assertNotIn(b'aria-label="Fit score"', response.data)

    def test_preferred_category_changes_top_match(self):
        result = self.search(category="SUV")
        self.assertLess(result.data.index(b"Mercedes-Benz GLE"), result.data.index(b"Honda Accord"))

    def test_budget_capacity_and_unavailable(self):
        database.update_car_availability(3, 0)
        result = self.search(budget="850")
        self.assertIn(b"No eligible vehicles", result.data)
        self.assertIn(b"1 unavailable or booked", result.data)
        self.assertIn(b"3 over budget", result.data)
        result = self.search(passengers="6")
        self.assertIn(b"3 too few seats", result.data)
        self.assertIn(b"No eligible vehicles", result.data)

    def test_pending_confirmed_and_boundary(self):
        from auth import create_user
        user = create_user("Demo", "demo@example.test", "test-password")
        _, token = database.create_reservation(3, user, self.start.isoformat(), self.end.isoformat())
        self.assertNotIn(b"Honda Accord", self.search().data)
        database.simulate_payment(token, "Success")
        self.assertNotIn(b"Honda Accord", self.search().data)
        boundary = self.search(pickup_date=self.end.isoformat(),
                               return_date=(self.end + timedelta(days=2)).isoformat())
        self.assertIn(b"Honda Accord", boundary.data)
        with database.get_connection() as conn:
            conn.execute("UPDATE reservations SET status = 'Cancelled' WHERE access_token = ?", (token,))
        self.assertIn(b"Honda Accord", self.search().data)

    def test_priorities_and_tie_breaking(self):
        vehicles = [
            dict(id=1, seats=5, category="Sedan", daily_price_cents=10000, available=1, date_conflict=0),
            dict(id=2, seats=8, category="Minivan", daily_price_cents=18000, available=1, date_conflict=0),
            dict(id=3, seats=5, category="Sedan", daily_price_cents=10000, available=1, date_conflict=0),
        ]
        for priority, expected in (("savings", 1), ("space", 2)):
            matches, _ = rank_vehicles(vehicles, 2, 2, 100000, "Any", priority)
            self.assertEqual(matches[0]["car"]["id"], expected)
            self.assertTrue(all(0 <= m["score"] <= 100 for m in matches))
        self.assertEqual(matches[1]["car"]["id"], 1)

    def test_validation(self):
        for data in ({"budget": "NaN"}, {"budget": "-1"}, {"budget": "12.345"},
                     {"passengers": "0"}, {"pickup_date": "not-a-date"},
                     {"pickup_date": (date.today() - timedelta(days=1)).isoformat()},
                     {"return_date": self.start.isoformat()},
                     {"category": "Unknown"}, {"priority": "Unknown"}):
            with self.subTest(data=data):
                self.assertEqual(self.search(**data).status_code, 400)

    def test_free_vehicle_and_exact_budget(self):
        database.add_car("Demo", "Free", "Sedan", 5, 0)
        self.assertIn(b"Demo Free", self.search(budget="0.01").data)
        self.assertIn(b"Honda Accord", self.search(budget="716.00").data)

    def test_dates_pass_into_booking_form(self):
        self.client.get("/register")
        with self.client.session_transaction() as session:
            csrf = session["_csrf"]
        self.client.post("/register", data={
            "name": "Demo", "email": "demo@example.test", "password": "test-password",
            "confirm_password": "test-password", "csrf_token": csrf,
        })
        result = self.search()
        self.assertIn(f"pickup_date={self.start.isoformat()}".encode(), result.data)
        detail = self.client.get("/cars/3", query_string={
            "pickup_date": self.start.isoformat(), "return_date": self.end.isoformat(),
        })
        self.assertIn(f'value="{self.start.isoformat()}"'.encode(), detail.data)
        self.assertIn(f'value="{self.end.isoformat()}"'.encode(), detail.data)
