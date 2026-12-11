import tempfile, unittest
from pathlib import Path
from datetime import date,timedelta
from unittest.mock import patch
import database as db
import operations as op
from auth import create_user, find_user
from werkzeug.security import check_password_hash

class OperationsTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        p=patch.object(db,'DATABASE',Path(tmp.name)/'ops.db');p.start();self.addCleanup(p.stop)
        db.initialize_database()
        from app import app
        self.client=app.test_client()
        self.staff=create_user('Staff','staff@example.test','password123',role='admin')
        self.user=create_user('Customer','customer@example.test','password123')
        self.other=create_user('Other','other@example.test','password123')
        self.login(self.user)
    def day(self,n): return (date.today()+timedelta(days=n)).isoformat()
    def login(self,uid):
        with self.client.session_transaction() as s:s.clear();s['user_id']=uid;s['_csrf']='csrf-test'
    def post(self,path,**kwargs): return self.client.post(path,data={'csrf_token':'csrf-test',**kwargs})
    def paid(self,car=1,start=0,end=2,user=None):
        rid,token=db.create_reservation(car,user or self.user,self.day(start),self.day(end));db.simulate_payment(token,'Success');return rid,token
    def action(self,rid,action): return self.post(f'/admin/reservations/{rid}/action',action=action)
    def test_lifecycle_and_coupon_history(self):
        rid,t=self.paid();self.login(self.staff)
        for action,status in [('pickup','Active'),('return','Returned'),('complete','Completed')]:
            self.assertEqual(self.action(rid,action).status_code,302);self.assertEqual(db.get_reservation_by_token(t)['status'],status)
            self.assertFalse(db.wallet_for(self.user)['welcome'])
        self.assertEqual(self.action(rid,'pickup').status_code,400)
        with db.get_connection() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM rental_events').fetchone()[0],3)
        self.login(self.user);self.assertIn(b'Rental completed',self.client.get(f'/demo-payment-result/{t}').data)
    def test_admin_authorization_and_csrf(self):
        rid,t=self.paid();self.assertEqual(self.action(rid,'pickup').status_code,403)
        self.login(self.staff);self.assertEqual(self.client.post(f'/admin/reservations/{rid}/action',data={'action':'pickup'}).status_code,400)
        self.assertEqual(db.get_reservation_by_token(t)['status'],'Confirmed')
    def test_early_pickup_and_out_of_order(self):
        rid,t=self.paid(start=3,end=5);self.login(self.staff)
        for action in ('pickup','complete','return'):self.assertEqual(self.action(rid,action).status_code,400)
        self.assertEqual(self.action(rid,'cancel').status_code,302)
        self.assertEqual(db.get_reservation_by_token(t)['status'],'Cancelled')
        self.assertIsNotNone(db.get_latest_simulated_payment(rid))
    def test_overdue_blocks_future_rental_and_return_releases(self):
        rid,t=self.paid();op.staff_action(rid,self.staff,'pickup')
        with db.get_connection() as c:c.execute('UPDATE reservations SET pickup_date=?,return_date=? WHERE id=?',(self.day(-2),self.day(-1),rid))
        self.assertTrue(next(c for c in db.get_catalogue_vehicles(self.day(5),self.day(6)) if c['id']==1)['date_conflict'])
        with self.assertRaises(ValueError):db.create_reservation(1,self.other,self.day(5),self.day(6))
        op.staff_action(rid,self.staff,'return');db.create_reservation(1,self.other,self.day(5),self.day(6))
    def test_maintenance_conflict_and_boundary(self):
        op.add_block(1,self.staff,self.day(3),self.day(5),'Cleaning','Routine cleaning')
        with self.assertRaises(ValueError):db.create_reservation(1,self.user,self.day(4),self.day(6))
        self.assertTrue(next(c for c in db.get_catalogue_vehicles(self.day(4),self.day(6)) if c['id']==1)['date_conflict'])
        rid,t=self.paid(start=5,end=6)
        with self.assertRaises(ValueError):op.add_block(1,self.staff,self.day(5),self.day(7),'Maintenance','Service')
        self.login(self.staff);self.assertEqual(self.client.get('/admin/schedule').status_code,200)
    def test_verified_review_owner_one_per_booking_and_moderation(self):
        rid,t=self.paid();self.assertEqual(self.post(f'/reservation/{t}/review',rating=5,comment='Good rental').status_code,400)
        for action in ('pickup','return','complete'):op.staff_action(rid,self.staff,action)
        self.login(self.other);self.assertEqual(self.post(f'/reservation/{t}/review',rating=5,comment='Not mine').status_code,404)
        self.login(self.user);self.assertEqual(self.post(f'/reservation/{t}/review',rating=5,comment='Good rental').status_code,302)
        self.assertEqual(self.post(f'/reservation/{t}/review',rating=4,comment='Updated review').status_code,302)
        with db.get_connection() as c:rows=c.execute('SELECT * FROM reviews WHERE reservation_id=?',(rid,)).fetchall()
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['rating'],4)
        self.login(self.staff);self.assertEqual(self.post('/admin/reviews',review_id=rows[0]['id'],visible='0').status_code,302)
        self.assertNotIn(rows[0]['id'],[r['id'] for r in db.get_car_reviews(1)])
    def test_delivery_approval_and_saved_price(self):
        rid,t=self.paid(start=3,end=5);base=db.get_reservation_by_token(t)['total_cents']
        self.assertEqual(self.post(f'/reservation/{t}/delivery',address='123 Fictional Demo Avenue').status_code,302)
        self.assertEqual(db.get_reservation_by_token(t)['delivery_fee_cents'],0)
        self.login(self.staff);self.assertEqual(self.action(rid,'approve_delivery').status_code,302)
        r=db.get_reservation_by_token(t);self.assertEqual(r['delivery_fee_cents'],2500);self.assertEqual(r['total_cents'],base)
        self.assertEqual(self.action(rid,'approve_delivery').status_code,400)
        self.login(self.user);self.assertEqual(self.post(f'/reservation/{t}/cancel',expected_fee='3000').status_code,302)
        self.assertEqual(db.get_reservation_by_token(t)['delivery_fee_cents'],0)
    def test_delivery_can_be_rejected_on_pickup_day(self):
        rid,t=self.paid(start=1,end=3);op.request_delivery(rid,self.user,'123 Fictional Demo Avenue')
        with db.get_connection() as c:c.execute('UPDATE reservations SET pickup_date=? WHERE id=?',(self.day(0),rid))
        self.login(self.staff);self.assertEqual(self.action(rid,'pickup').status_code,400);self.assertEqual(self.action(rid,'reject_delivery').status_code,302);self.assertEqual(self.action(rid,'pickup').status_code,302)
    def preview(self,t,start,end):
        response=self.post(f'/reservation/{t}/change',action='preview',start=self.day(start),end=self.day(end))
        with self.client.session_transaction() as s: saved=s.get('rental_change',{})
        return response,saved.get('nonce')
    def test_reschedule_and_saved_adjustment(self):
        rid,t=self.paid(start=3,end=5);old=db.get_reservation_by_token(t)['total_cents']
        response,nonce=self.preview(t,4,8);self.assertEqual(response.status_code,200)
        self.assertEqual(db.get_reservation_by_token(t)['total_cents'],old)
        self.assertEqual(self.post(f'/reservation/{t}/change',action='apply',nonce=nonce).status_code,302)
        self.assertEqual(db.get_reservation_by_token(t)['total_cents'],2*old)
        self.assertEqual(db.get_latest_simulated_payment(rid)['amount_cents'],old)
        with db.get_connection() as c:
            adjustment=c.execute("SELECT adjustment_cents FROM rental_events WHERE reservation_id=? AND action='reschedule'",(rid,)).fetchone()
        self.assertEqual(adjustment['adjustment_cents'],old)
        self.assertEqual(self.client.get(f'/reservation/{t}/receipt?download=1').status_code,404)
        self.login(self.other);self.assertEqual(self.client.get(f'/reservation/{t}').status_code,404)
    def test_reschedule_stale_conflict_and_forged_quote(self):
        rid,t=self.paid(start=3,end=5);response,nonce=self.preview(t,6,8);self.assertEqual(response.status_code,200)
        db.create_reservation(1,self.other,self.day(6),self.day(8))
        self.assertEqual(self.post(f'/reservation/{t}/change',action='apply',nonce=nonce).status_code,400)
        self.assertEqual(db.get_reservation_by_token(t)['pickup_date'],self.day(3))
        self.assertEqual(self.post(f'/reservation/{t}/change',action='apply',nonce='forged').status_code,400)
    def test_password_change_and_wrong_current(self):
        self.assertEqual(self.post('/account/password',current='bad',new='newpassword123',confirm='newpassword123').status_code,400)
        self.assertEqual(self.post('/account/password',current='password123',new='newpassword123',confirm='newpassword123').status_code,302)
        self.assertTrue(check_password_hash(find_user('customer@example.test')['password_hash'],'newpassword123'))
        self.assertEqual(self.client.get('/account/password').status_code,302)
    def test_specs_and_dashboard(self):
        self.login(self.staff);self.assertEqual(self.post('/admin/specifications/1',transmission='Automatic',fuel_type='Gasoline',luggage='2 bags',vehicle_class='Premium',mileage_policy='Demo mileage').status_code,302)
        self.assertEqual(self.client.get('/admin/overview').status_code,200)
        self.assertEqual(db.get_car(1)['transmission'],'Automatic')
        self.login(self.user);self.assertIn(b'Automatic',self.client.get('/cars/1').data);self.assertEqual(self.client.get('/admin/overview').status_code,403)
    def test_repeat_migration_keeps_data(self):
        rid,t=self.paid(start=3,end=5);op.request_delivery(rid,self.user,'123 Fictional Demo Avenue')
        db.initialize_database();db.initialize_database()
        self.assertEqual(db.get_reservation_by_token(t)['delivery_status'],'Requested')
        with db.get_connection() as c:self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok');self.assertEqual(c.execute('PRAGMA foreign_key_check').fetchall(),[])
