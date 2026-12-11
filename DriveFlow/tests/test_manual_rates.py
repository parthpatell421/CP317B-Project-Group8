import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import database
from auth import create_user


class ManualRateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db_patch = patch.object(database, 'DATABASE', Path(tmp.name) / 'test.db')
        db_patch.start()
        self.addCleanup(db_patch.stop)
        database.initialize_database()
        from app import app
        self.client = app.test_client()
        self.admin = create_user('Admin', 'admin@example.test', 'test-password', role='admin')
        self.customer = create_user('Customer', 'customer@example.test', 'test-password')
        self.login(self.admin)

    def login(self, user):
        with self.client.session_transaction() as state:
            state.clear()
            state['user_id'] = user
            state['_csrf'] = 'test-token'

    def post(self, **fields):
        return self.client.post('/admin/prices', data={'csrf_token': 'test-token', **fields})

    def preview(self, amount='185.50', reason='Correct outdated base rate'):
        response = self.post(action='preview_manual', manual_car_id='1', manual_rate=amount, reason=reason)
        with self.client.session_transaction() as state:
            token = state.get('price_preview', {}).get('token')
        return response, token

    def apply(self, token, confirmed='yes', **extra):
        return self.post(action='apply_manual', preview_token=token, confirm_manual=confirmed, **extra)

    def test_large_increase_requires_preview_and_confirmation(self):
        with database.get_connection() as conn:
            conn.execute('UPDATE cars SET daily_price_cents=8400 WHERE id=1')
        response, token = self.preview()
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'+120.8%', response.data)
        self.assertEqual(database.get_car(1)['daily_price_cents'], 8400)
        self.assertEqual(self.apply(token, confirmed='no').status_code, 400)
        self.assertEqual(self.apply(token, manual_rate='1', manual_car_id='2').status_code, 302)
        self.assertEqual(database.get_car(1)['daily_price_cents'], 18550)
        row = database.recent_price_history()[0]
        self.assertEqual((row['old_cents'], row['new_cents'], row['source'], row['reason'], row['admin_id']), (8400,18550,'manual','Correct outdated base rate',self.admin))
        self.assertEqual(self.apply(token).status_code,400)

    def test_large_decrease_preserves_existing_booking(self):
        start = (date.today()+timedelta(days=5)).isoformat()
        end = (date.today()+timedelta(days=7)).isoformat()
        _, reservation_token = database.create_reservation(1, self.customer, start, end)
        database.simulate_payment(reservation_token,'Success')
        before = dict(database.get_reservation_by_token(reservation_token))
        response, token = self.preview('80.00')
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.apply(token).status_code,302)
        self.assertEqual(database.get_car(1)['daily_price_cents'],8000)
        self.assertEqual(database.get_reservation_by_token(reservation_token)['total_cents'],before['total_cents'])

    def test_invalid_amount_and_reason_rejected(self):
        for amount, reason in [('24.99','Valid reason'),('2000.01','Valid reason'),('NaN','Valid reason'),('100.001','Valid reason'),('100','x'),('472','No change')]:
            with self.subTest(amount=amount,reason=reason):
                response, token = self.preview(amount,reason)
                self.assertEqual(response.status_code,400)
                self.assertIsNone(token)
        self.assertEqual(database.get_car(1)['daily_price_cents'],47200)
        self.assertEqual(len(database.recent_price_history()),0)

    def test_stale_preview_rejected(self):
        response, token = self.preview('100')
        self.assertEqual(response.status_code,200)
        with database.get_connection() as conn:
            conn.execute('UPDATE cars SET daily_price_cents=30000 WHERE id=1')
        self.assertEqual(self.apply(token).status_code,400)
        self.assertEqual(database.get_car(1)['daily_price_cents'],30000)
        self.assertEqual(len(database.recent_price_history()),0)

    def test_unauthorized_and_forged_requests(self):
        self.assertEqual(self.apply('forged').status_code,400)
        response, token = self.preview('100')
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.client.post('/admin/prices',data={'action':'apply_manual','preview_token':token,'confirm_manual':'yes'}).status_code,400)
        self.login(self.customer)
        self.assertEqual(self.apply(token).status_code,403)
        self.assertEqual(database.get_car(1)['daily_price_cents'],47200)

    def test_expired_preview_rejected(self):
        _, token = self.preview('100')
        with self.client.session_transaction() as state:
            preview = state['price_preview']; preview['expires'] = 0; state['price_preview'] = preview
        self.assertEqual(self.apply(token).status_code,400)
        self.assertEqual(database.get_car(1)['daily_price_cents'],47200)

    def test_existing_price_history_migrates(self):
        with database.get_connection() as conn:
            conn.execute('DROP TABLE price_history')
            conn.execute('CREATE TABLE price_history (id INTEGER PRIMARY KEY, car_id INTEGER, old_cents INTEGER, new_cents INTEGER, source TEXT, admin_id INTEGER, changed_at TEXT DEFAULT CURRENT_TIMESTAMP)')
            conn.execute('INSERT INTO price_history (car_id,old_cents,new_cents,source,admin_id) VALUES (1, 45000, 47200, \'reefapi\', ?)',(self.admin,))
        database.initialize_database()
        self.assertEqual(database.recent_price_history()[0]['reason'],'')
        _, token = self.preview('100')
        self.assertEqual(self.apply(token).status_code,302)
        self.assertEqual(len(database.recent_price_history()),2)
