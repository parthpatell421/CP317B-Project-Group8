import tempfile
import unittest
from pathlib import Path
from datetime import date, timedelta
from unittest.mock import patch
import database as db
import operations as op
from auth import create_user


class CancellationFeeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        p = patch.object(db, 'DATABASE', Path(tmp.name)/'fee.db'); p.start(); self.addCleanup(p.stop)
        db.initialize_database()
        from app import app
        self.client=app.test_client()
        self.user=create_user('Customer','fee@example.test','password123')
        self.staff=create_user('Staff','staff@example.test','password123',role='admin')
        with self.client.session_transaction() as s:
            s.clear();s['user_id']=self.user;s['_csrf']='csrf-test'

    def day(self,n): return (date.today()+timedelta(days=n)).isoformat()
    def tier(self,tier,expiry):
        with db.get_connection() as c:
            c.execute('UPDATE users SET membership_tier=?,membership_expiry=? WHERE id=?',(tier,expiry,self.user))
    def reserve(self,car=1,paid=True,days=2):
        rid,t=db.create_reservation(car,self.user,self.day(4),self.day(4+days))
        if paid: self.assertEqual(db.simulate_payment(t,'Success'),'Success')
        return rid,t
    def cancel(self,t,fee):
        return self.client.post(f'/reservation/{t}/cancel',data={'csrf_token':'csrf-test','expected_fee':str(fee)})
    def test_standard_fee_preserves_payment_and_audit(self):
        rid,t=self.reserve();old=db.get_reservation_by_token(t)['total_cents']
        for page in ('/','/my-reservations',f'/demo-payment-result/{t}'):
            self.assertIn(b'CA$30.00 simulated cancellation fee',self.client.get(page).data)
        self.assertEqual(self.cancel(t,3000).status_code,302)
        r=db.get_reservation_by_token(t)
        self.assertEqual((r['total_cents'],r['cancellation_fee_cents'],r['cancellation_refund_cents']),(old,3000,old-3000))
        self.assertEqual(db.get_latest_simulated_payment(rid)['amount_cents'],old)
        self.assertEqual(self.cancel(t,3000).status_code,400)
        with db.get_connection() as c:
            self.assertEqual(c.execute('SELECT adjustment_cents FROM rental_events WHERE reservation_id=?',(rid,)).fetchone()[0],-(old-3000))
        self.assertIn(b'Cancellation fee (simulated)',self.client.get(f'/demo-payment-result/{t}').data)
    def test_all_active_memberships_waive_fee(self):
        for car,tier in enumerate(('Silver','Gold','Platinum'),1):
            rid,t=self.reserve(car);self.tier(tier,self.day(30))
            self.assertIn(b'No cancellation fee',self.client.get(f'/demo-payment-result/{t}').data)
            self.assertEqual(self.cancel(t,0).status_code,302)
            r=db.get_reservation_by_token(t)
            self.assertEqual(r['cancellation_fee_cents'],0);self.assertEqual(r['cancellation_refund_cents'],r['total_cents'])
    def test_expired_membership_stale_confirmation_rejected(self):
        self.tier('Gold',self.day(30));rid,t=self.reserve()
        self.assertIn(b'No cancellation fee',self.client.get(f'/demo-payment-result/{t}').data)
        self.tier('Gold',self.day(0))
        self.assertEqual(self.cancel(t,0).status_code,409)
        self.assertEqual(db.get_reservation_by_token(t)['status'],'Confirmed')
        self.assertEqual(self.cancel(t,3000).status_code,302)
    def test_pending_and_staff_cancellations_free(self):
        rid,t=self.reserve(paid=False)
        self.assertEqual(self.cancel(t,0).status_code,302)
        r=db.get_reservation_by_token(t);self.assertEqual(r['cancellation_fee_cents'],0);self.assertIsNone(r['cancellation_refund_cents'])
        rid,t=self.reserve(car=2);op.staff_action(rid,self.staff,'cancel')
        self.assertEqual(db.get_reservation_by_token(t)['cancellation_fee_cents'],0)
    def test_fee_capped_at_saved_total(self):
        with db.get_connection() as c: c.execute('UPDATE cars SET daily_price_cents=2500 WHERE id=1')
        rid,t=self.reserve(days=1);total=db.get_reservation_by_token(t)['total_cents'];self.assertLess(total,3000)
        self.assertEqual(self.cancel(t,total).status_code,302)
        r=db.get_reservation_by_token(t);self.assertEqual(r['cancellation_fee_cents'],total);self.assertEqual(r['cancellation_refund_cents'],0)
    def test_delivery_waived_and_migration_idempotent(self):
        rid,t=self.reserve();op.request_delivery(rid,self.user,'123 Fictional Demo Street');op.staff_action(rid,self.staff,'approve_delivery')
        self.assertEqual(self.cancel(t,3000).status_code,302)
        db.initialize_database();r=db.get_reservation_by_token(t)
        self.assertEqual(r['delivery_fee_cents'],0);self.assertEqual(r['cancellation_fee_cents'],3000)
        with db.get_connection() as c: self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok')
