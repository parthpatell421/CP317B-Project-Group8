import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import database
from auth import create_user


class CancellationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db_patch = patch.object(database, 'DATABASE', Path(tmp.name) / 'test.db')
        db_patch.start()
        self.addCleanup(db_patch.stop)
        database.initialize_database()
        from app import app
        self.client = app.test_client()
        self.user = create_user('Demo Customer', 'cancel@example.test', 'test-password')
        self.other = create_user('Other Customer', 'other@example.test', 'test-password')
        self.start = (date.today() + timedelta(days=5)).isoformat()
        self.end = (date.today() + timedelta(days=7)).isoformat()

    def login(self, user):
        with self.client.session_transaction() as session:
            session.clear()
            session['user_id'] = user
            session['_csrf'] = 'test-token'

    def reserve(self, confirmed=True, start=None, end=None):
        _, token = database.create_reservation(1, self.user, start or self.start, end or self.end)
        if confirmed:
            self.assertEqual(database.simulate_payment(token, 'Success'), 'Success')
        return token

    def post_cancel(self, token):
        return self.client.post(f'/reservation/{token}/cancel', data={'csrf_token': 'test-token'})

    def test_confirmed_cancellation_releases_dates_preserves_payment_and_total(self):
        token = self.reserve()
        old = database.get_reservation_by_token(token)
        self.login(self.user)
        self.assertIn(b'Cancel reservation', self.client.get('/my-reservations').data)
        self.assertEqual(self.post_cancel(token).status_code, 302)
        new = database.get_reservation_by_token(token)
        self.assertEqual(new['status'], 'Cancelled')
        self.assertEqual(old['total_cents'], new['total_cents'])
        self.assertEqual(database.get_latest_simulated_payment(new['id'])['outcome'], 'Success')
        car = next(row for row in database.get_catalogue_vehicles(self.start, self.end) if row['id'] == 1)
        self.assertFalse(car['date_conflict'])
        self.assertEqual(self.post_cancel(token).status_code, 400)
        self.assertIn(b'Your reservation was cancelled.', self.client.get(f'/demo-payment-result/{token}').data)

    def test_cancellation_requires_owner_and_csrf(self):
        token = self.reserve()
        self.assertEqual(self.post_cancel(token).status_code, 302)
        self.login(self.other)
        self.assertEqual(self.post_cancel(token).status_code, 404)
        self.login(self.user)
        self.assertEqual(self.client.post(f'/reservation/{token}/cancel').status_code, 400)
        self.assertEqual(database.get_reservation_by_token(token)['status'], 'Confirmed')

    def test_cannot_cancel_on_pickup_day(self):
        token = self.reserve(start=date.today().isoformat(), end=(date.today()+timedelta(days=2)).isoformat())
        self.login(self.user)
        self.assertEqual(self.post_cancel(token).status_code, 400)
        self.assertEqual(database.get_reservation_by_token(token)['status'], 'Confirmed')

    def test_pending_release_still_works(self):
        token = self.reserve(confirmed=False)
        self.login(self.user)
        self.assertEqual(self.post_cancel(token).status_code, 400)
        self.assertEqual(self.client.post(f'/reservation/{token}/release', data={'csrf_token': 'test-token'}).status_code, 302)
        self.assertEqual(database.get_reservation_by_token(token)['status'], 'Cancelled')
