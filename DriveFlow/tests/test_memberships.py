"""Membership integration and rental price regression tests."""
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import database
from auth import create_user
from loyalty import get_active_membership, simulate_membership_payment


class MembershipTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db_patch = patch.object(database, 'DATABASE', Path(tmp.name) / 'test.db')
        db_patch.start()
        self.addCleanup(db_patch.stop)
        database.initialize_database()
        from app import app
        self.client = app.test_client()
        self.user = create_user('Member', 'member@example.test', 'test-password')
        self.other = create_user('Other', 'other@example.test', 'test-password')
        self.start = (date.today() + timedelta(days=5)).isoformat()
        self.end = (date.today() + timedelta(days=7)).isoformat()
        self.car = next(c for c in database.get_all_cars() if c['model'] == 'Versa')

    def login(self, user):
        with self.client.session_transaction() as state:
            state.clear()
            state['user_id'] = user
            state['_csrf'] = 'test-token'

    def account(self):
        with database.get_connection() as conn:
            return conn.execute('SELECT * FROM users WHERE id=?', (self.user,)).fetchone()

    def first_rental(self):
        _, token = database.create_reservation(1, self.user, self.start, self.end)
        self.assertEqual(database.simulate_payment(token, 'Success'), 'Success')
        return token

    def test_membership_payment_success_and_duplicate_token(self):
        payment = simulate_membership_payment(self.user, 'Gold', 'Success', 'one')
        self.assertEqual(get_active_membership(self.account()), 'Gold')
        self.assertEqual(self.account()['membership_expiry'], (date.today()+timedelta(days=30)).isoformat())
        self.assertEqual(simulate_membership_payment(self.user, 'Gold', 'Success', 'one'), payment)
        with database.get_connection() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM membership_payments').fetchone()[0], 1)
        with self.assertRaises(ValueError):
            simulate_membership_payment(self.other, 'Gold', 'Success', 'one')

    def test_failed_payment_and_expiry(self):
        simulate_membership_payment(self.user, 'Silver', 'Failed', 'fail')
        self.assertEqual(get_active_membership(self.account()), 'Standard')
        simulate_membership_payment(self.user, 'Silver', 'Success', 'success')
        with database.get_connection() as conn:
            conn.execute('UPDATE users SET membership_expiry=? WHERE id=?', (date.today().isoformat(), self.user))
        self.assertEqual(get_active_membership(self.account()), 'Standard')

    def test_membership_checkout_route_and_ownership(self):
        self.assertEqual(self.client.get('/membership-checkout/Gold').status_code, 302)
        self.login(self.user)
        self.assertEqual(self.client.get('/loyalty').status_code, 200)
        self.assertEqual(self.client.get('/membership-checkout/Gold').status_code, 200)
        with self.client.session_transaction() as state:
            token = state['membership_checkout']['token']
        path = '/membership-checkout/Gold/submit'
        self.assertEqual(self.client.post(path, data={'payment_token':token,'outcome':'Success'}).status_code, 400)
        self.assertEqual(self.client.post(path, data={'csrf_token':'test-token','payment_token':'wrong','outcome':'Success'}).status_code, 400)
        response = self.client.post(path, data={'csrf_token':'test-token','payment_token':token,'outcome':'Success'})
        self.assertEqual(response.status_code,302)
        self.assertEqual(self.client.get(response.location).status_code,200)
        self.login(self.other)
        self.assertEqual(self.client.get(response.location).status_code,404)

    def test_welcome_takes_priority(self):
        simulate_membership_payment(self.user, 'Platinum', 'Success', 'one')
        _, token = database.create_reservation(self.car['id'], self.user, self.start, self.end)
        r = database.get_reservation_by_token(token)
        self.assertEqual((r['total_cents'],r['discount_source'],r['membership_tier']), (11040,'Welcome','Platinum'))

    def test_membership_smartmatch_and_detail_agree_with_booking(self):
        self.first_rental()
        simulate_membership_payment(self.user,'Gold','Success','one')
        self.login(self.user)
        query = {'pickup_date':self.start,'return_date':self.end,'budget':'124.20','passengers':'2','category':'Any','priority':'savings'}
        response = self.client.get('/smartmatch',query_string=query)
        self.assertIn(b'Nissan Versa',response.data)
        self.assertIn(b'CA$124.20',response.data)
        response = self.client.get(f'/cars/{self.car["id"]}',query_string=query)
        self.assertIn(b'CA$124.20',response.data)
        _, token = database.create_reservation(self.car['id'],self.user,self.start,self.end)
        r = database.get_reservation_by_token(token)
        self.assertEqual((r['total_cents'],r['discount_source']), (12420,'Membership'))

    def test_coupon_only_beats_membership_if_larger(self):
        from promotion import calculate_best_discount
        wallet = {'welcome':0,'usual':[],'loyalty':0,'staff_offers':[{'code':'STAFF_1','name':'Five','percent':5},{'code':'STAFF_2','name':'Twenty','percent':20}]}
        a = calculate_best_discount(10000,10,wallet,'Sedan','STAFF_1')
        b = calculate_best_discount(10000,10,wallet,'Sedan','STAFF_2')
        self.assertEqual((a['discount_cents'],a['coupon_code']), (1000,None))
        self.assertEqual((b['discount_cents'],b['coupon_code']), (2000,'STAFF_2'))

    def test_cancel_membership_preserves_existing_booking(self):
        self.first_rental()
        simulate_membership_payment(self.user,'Gold','Success','one')
        _, token = database.create_reservation(self.car['id'],self.user,self.start,self.end)
        self.login(self.user)
        self.assertEqual(self.client.post('/membership/cancel',data={'csrf_token':'test-token'}).status_code,302)
        self.assertEqual(get_active_membership(self.account()),'Standard')
        self.assertEqual(database.simulate_payment(token,'Success'),'Success')
        r=database.get_reservation_by_token(token)
        self.assertEqual((r['total_cents'],r['membership_tier']), (12420,'Gold'))

    def test_membership_pages_and_reservation_history(self):
        self.first_rental()
        simulate_membership_payment(self.user,'Gold','Success','one')
        self.login(self.user)
        self.assertIn(b'Gold Membership',self.client.get('/my-reservations').data)
        self.assertEqual(self.client.get('/my-coupons').status_code,200)
        self.assertNotIn(b"hours' notice",self.client.get('/loyalty').data)
