import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
import database as db
import operations as op
from auth import create_user


class CustomerHomeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.object(db, 'DATABASE', Path(tmp.name) / 'test.db')
        p.start()
        self.addCleanup(p.stop)
        db.initialize_database()
        from app import app
        self.client = app.test_client()
        self.user = create_user('Home Customer', 'home@example.test', 'password123')
        self.other = create_user('Other Customer', 'other@example.test', 'password123')
        self.staff = create_user('Staff', 'staff@example.test', 'password123', role='admin')
        self.login(self.user)

    def login(self, user):
        with self.client.session_transaction() as s:
            s.clear()
            s['user_id'] = user
            s['_csrf'] = 'test-csrf'

    def booking(self, car=1, start=3, paid=True, user=None):
        today = date.today()
        rid, token = db.create_reservation(car, user or self.user, (today+timedelta(days=start)).isoformat(), (today+timedelta(days=start+2)).isoformat())
        if paid:
            db.simulate_payment(token, 'Success')
        return rid, token

    def cancel(self, token):
        return self.client.post(f'/reservation/{token}/cancel', data={'csrf_token':'test-csrf', 'source':'home', 'expected_fee':'0'})

    def test_home_is_private_and_customer_only(self):
        _, mine = self.booking()
        _, theirs = self.booking(car=2, user=self.other)
        response = self.client.get('/')
        self.assertIn(mine.encode(), response.data)
        self.assertNotIn(theirs.encode(), response.data)
        self.assertIn('no-store', response.headers['Cache-Control'])
        self.assertIn(b'Cancel reservation', response.data)
        self.login(self.staff)
        self.assertNotIn(b'id="my-trips"', self.client.get('/').data)
        with self.client.session_transaction() as s: s.clear()
        self.assertNotIn(mine.encode(), self.client.get('/').data)

    def test_home_empty_and_recent_limit(self):
        self.assertIn(b'No reservations yet', self.client.get('/').data)
        tokens = [self.booking(car=n, start=3)[1] for n in range(1,6)]
        response = self.client.get('/')
        self.assertEqual(response.data.count(b'class="panel home-trip-card"'), 4)
        self.assertNotIn(tokens[0].encode(), response.data)
        self.assertIn(tokens[0].encode(), self.client.get('/my-reservations').data)

    def test_pending_cancel_from_home(self):
        rid, token = self.booking(paid=False)
        response = self.cancel(token)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, '/#my-trips')
        row = db.get_reservation_by_token(token)
        self.assertEqual(row['status'], 'Cancelled')
        self.assertFalse(next(c for c in db.get_catalogue_vehicles(row['pickup_date'], row['return_date']) if c['id']==1)['date_conflict'])
        self.assertIn(b'Your reservation was cancelled', self.client.get('/').data)
        with db.get_connection() as c:
            self.assertEqual(c.execute('SELECT action FROM rental_events WHERE reservation_id=?',(rid,)).fetchone()['action'],'cancel')

    def test_active_and_past_cannot_cancel(self):
        rid, token = self.booking(start=0)
        op.staff_action(rid, self.staff, 'pickup')
        self.assertEqual(self.cancel(token).status_code, 400)
        self.assertNotIn(b'Cancel reservation', self.client.get('/').data)
        rid2, past = self.booking(car=2, start=0)
        with db.get_connection() as c:
            c.execute('UPDATE reservations SET pickup_date=? WHERE id=?',((date.today()-timedelta(days=1)).isoformat(),rid2))
        self.assertEqual(self.cancel(past).status_code,400)

    def test_home_review_actions_and_rating(self):
        rid, token = self.booking(start=0)
        self.assertNotIn(b'Leave a review', self.client.get('/').data)
        for action in ('pickup','return','complete'):
            op.staff_action(rid, self.staff, action)
        self.assertIn(b'Leave a review', self.client.get('/').data)
        self.assertIn(b'Leave a review', self.client.get('/my-reservations').data)
        self.assertIn(b'Leave or edit review', self.client.get(f'/demo-payment-result/{token}').data)
        self.assertIn(b'name="rating"', self.client.get(f'/reservation/{token}/review').data)
        self.assertEqual(self.client.post(f'/reservation/{token}/review',data={'csrf_token':'test-csrf','rating':'5','comment':'Great rental experience'}).status_code,302)
        self.assertIn(b'Edit review', self.client.get('/').data)
        self.assertTrue(any(r['reservation_id']==rid for r in db.get_car_reviews(1)))
        self.login(self.other)
        self.assertEqual(self.client.get(f'/reservation/{token}/review').status_code,404)

    def test_receipt_removed_payment_history_preserved(self):
        rid, token = self.booking()
        self.assertNotIn(b'Receipt', self.client.get('/my-reservations').data)
        self.assertNotIn(b'Receipt', self.client.get(f'/demo-payment-result/{token}').data)
        self.assertEqual(self.client.get(f'/reservation/{token}/receipt?download=1').status_code,404)
        self.assertEqual(db.get_latest_simulated_payment(rid)['outcome'],'Success')
