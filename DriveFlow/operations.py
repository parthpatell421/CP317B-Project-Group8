"""Rental operations: transaction-safe workflow and audit records for the demo."""
from datetime import date, timedelta
import database as db

PAID = ('Confirmed', 'Active', 'Returned', 'Completed')
DELIVERY_FEE = 2500


def migrate(conn):
    columns = {r['name'] for r in conn.execute('PRAGMA table_info(reservations)')}
    for name, definition in [('picked_up_at','TEXT'), ('returned_at','TEXT'), ('completed_at','TEXT'), ('delivery_status',"TEXT NOT NULL DEFAULT 'None'"), ('delivery_address',"TEXT NOT NULL DEFAULT ''"), ('delivery_fee_cents','INTEGER NOT NULL DEFAULT 0'), ('cancellation_fee_cents','INTEGER NOT NULL DEFAULT 0 CHECK(cancellation_fee_cents>=0)'), ('cancellation_refund_cents','INTEGER')]:
        if name not in columns:
            conn.execute(f'ALTER TABLE reservations ADD COLUMN {name} {definition}')
    columns = {r['name'] for r in conn.execute('PRAGMA table_info(reviews)')}
    if 'reservation_id' not in columns:
        conn.execute('ALTER TABLE reviews ADD COLUMN reservation_id INTEGER REFERENCES reservations(id)')
    if 'hidden' not in columns:
        conn.execute('ALTER TABLE reviews ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0 CHECK(hidden IN (0,1))')
    conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS review_booking_unique ON reviews(reservation_id) WHERE reservation_id IS NOT NULL')
    conn.execute('''CREATE TABLE IF NOT EXISTS rental_events (id INTEGER PRIMARY KEY, reservation_id INTEGER NOT NULL REFERENCES reservations(id), actor_id INTEGER REFERENCES users(id), action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', adjustment_cents INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS fleet_blocks (id INTEGER PRIMARY KEY, car_id INTEGER NOT NULL REFERENCES cars(id), start_date TEXT NOT NULL, end_date TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('Maintenance','Cleaning')), reason TEXT NOT NULL, created_by INTEGER REFERENCES users(id))''')
    columns = {r['name'] for r in conn.execute('PRAGMA table_info(cars)')}
    for name in ('transmission','fuel_type','luggage','vehicle_class','mileage_policy'):
        if name not in columns:
            conn.execute(f"ALTER TABLE cars ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")


def dates(start, end):
    try:
        s, e = date.fromisoformat(start), date.fromisoformat(end)
    except (TypeError, ValueError):
        raise ValueError('Choose valid pickup and return dates.')
    if s < date.today() or e <= s or (e-s).days > 90:
        raise ValueError('Choose future dates in order, with a maximum of 90 days.')
    return s.isoformat(), e.isoformat(), (e-s).days


def conflict(conn, car_id, start, end, exclude=0):
    return conn.execute('''SELECT 1 FROM reservations WHERE car_id=? AND id<>? AND (
        (status IN ('Pending','Confirmed','Active') AND pickup_date < ? AND return_date > ?)
        OR (status='Active' AND return_date <= ?)) LIMIT 1''', (car_id,exclude,end,start,date.today().isoformat())).fetchone() or conn.execute('''SELECT 1 FROM fleet_blocks WHERE car_id=? AND start_date < ? AND end_date > ? LIMIT 1''',(car_id,end,start)).fetchone()


def event(conn, row, actor, action, detail='', adjustment=0):
    conn.execute('INSERT INTO rental_events(reservation_id,actor_id,action,detail,adjustment_cents) VALUES(?,?,?,?,?)',(row['id'],actor,action,detail,adjustment))


def booking(conn, booking_id):
    row=conn.execute('SELECT * FROM reservations WHERE id=?',(booking_id,)).fetchone()
    if not row: raise ValueError('Reservation not found.')
    return row


def staff_action(booking_id, actor, action):
    with db.get_connection() as conn:
        conn.execute('BEGIN IMMEDIATE'); db.expire_pending(conn)
        r=booking(conn,booking_id); status=r['status']; today=date.today().isoformat()
        if action=='pickup' and status=='Confirmed' and r['pickup_date']<=today<r['return_date']:
            if not conn.execute('SELECT available FROM cars WHERE id=?',(r['car_id'],)).fetchone()['available']: raise ValueError('Vehicle is disabled.')
            if r['delivery_status']=='Requested': raise ValueError('Resolve delivery before pickup.')
            if conn.execute("SELECT 1 FROM reservations WHERE car_id=? AND id<>? AND status='Active'",(r['car_id'],r['id'])).fetchone(): raise ValueError('Vehicle has not been returned from another rental.')
            if conn.execute('SELECT 1 FROM fleet_blocks WHERE car_id=? AND start_date<=? AND end_date>?',(r['car_id'],today,today)).fetchone(): raise ValueError('Vehicle is blocked for servicing.')
            conn.execute("UPDATE reservations SET status='Active', picked_up_at=CURRENT_TIMESTAMP WHERE id=?",(booking_id,))
        elif action=='return' and status=='Active':
            conn.execute("UPDATE reservations SET status='Returned',returned_at=CURRENT_TIMESTAMP WHERE id=?",(booking_id,))
        elif action=='complete' and status=='Returned':
            conn.execute("UPDATE reservations SET status='Completed',completed_at=CURRENT_TIMESTAMP WHERE id=?",(booking_id,))
        elif action=='cancel' and status in ('Pending','Confirmed'):
            conn.execute("UPDATE reservations SET status='Cancelled',delivery_status=CASE WHEN delivery_status IN ('Requested','Approved') THEN 'Cancelled' ELSE delivery_status END,delivery_fee_cents=0 WHERE id=?",(booking_id,))
        elif action in ('approve_delivery','reject_delivery') and status=='Confirmed' and r['delivery_status']=='Requested' and (action=='reject_delivery' or today<r['return_date']):
            approved=action=='approve_delivery'
            conn.execute('UPDATE reservations SET delivery_status=?,delivery_fee_cents=? WHERE id=?',('Approved' if approved else 'Rejected',DELIVERY_FEE if approved else 0,booking_id))
        else: raise ValueError('This action is not available for the current reservation status or dates.')
        event(conn,r,actor,action)


def request_delivery(booking_id,user_id,address):
    address=address.strip()
    if not 10<=len(address)<=250: raise ValueError('Enter a delivery address (10–250 characters).')
    with db.get_connection() as conn:
        conn.execute('BEGIN IMMEDIATE'); r=booking(conn,booking_id)
        if r['user_id']!=user_id or r['status']!='Confirmed' or r['pickup_date']<=date.today().isoformat() or r['delivery_status'] not in ('None','Rejected'):
            raise ValueError('Delivery can only be requested for a future confirmed booking without an active delivery request.')
        conn.execute("UPDATE reservations SET delivery_status='Requested',delivery_address=? WHERE id=?",(address,booking_id)); event(conn,r,user_id,'request_delivery')


def review(booking_id,user_id,rating,comment):
    comment=comment.strip()
    try: rating=int(rating)
    except (ValueError,TypeError): raise ValueError('Select a rating from 1 to 5.')
    if not 1<=rating<=5 or not 5<=len(comment)<=1000: raise ValueError('Select a rating and enter 5–1,000 characters.')
    with db.get_connection() as conn:
        conn.execute('BEGIN IMMEDIATE'); r=booking(conn,booking_id)
        if r['user_id']!=user_id or r['status']!='Completed': raise ValueError('Only the customer of a completed rental can review it.')
        previous=conn.execute('SELECT id FROM reviews WHERE reservation_id=?',(booking_id,)).fetchone()
        if previous: conn.execute('UPDATE reviews SET rating=?,comment=? WHERE id=?',(rating,comment,previous['id']))
        else: conn.execute('INSERT INTO reviews(car_id,reviewer_name,rating,comment,reservation_id) VALUES(?,?,?,?,?)',(r['car_id'],r['customer_name'],rating,comment,booking_id))


def quote_change(conn,r,start,end):
    start,end,days=dates(start,end)
    if r['status']!='Confirmed' or r['pickup_date']<=date.today().isoformat() or r['delivery_status'] in ('Requested','Approved'):
        raise ValueError('Only future confirmed bookings without an active delivery request can be rescheduled.')
    if (start,end)==(r['pickup_date'],r['return_date']): raise ValueError('Choose different dates.')
    car=conn.execute('SELECT available FROM cars WHERE id=?',(r['car_id'],)).fetchone()
    if not car['available'] or conflict(conn,r['car_id'],start,end,r['id']): raise ValueError('Vehicle is unavailable for the new dates.')
    old_days=(date.fromisoformat(r['return_date'])-date.fromisoformat(r['pickup_date'])).days
    if old_days<=0: raise ValueError('Original rental duration is invalid.')
    # Keep the original contracted base rate and proportional saved discount.
    base=((r['total_cents']+r['discount_cents'])*days+old_days//2)//old_days
    discount=(r['discount_cents']*days+old_days//2)//old_days
    return dict(start=start,end=end,total=base-discount,discount=discount,old_start=r['pickup_date'],old_end=r['return_date'],old_total=r['total_cents'],old_discount=r['discount_cents'])


def change_dates(booking_id,actor,quote,admin=False):
    with db.get_connection() as conn:
        conn.execute('BEGIN IMMEDIATE'); db.expire_pending(conn); r=booking(conn,booking_id)
        if not admin and r['user_id']!=actor: raise ValueError('Reservation not found.')
        actual=quote_change(conn,r,quote['start'],quote['end'])
        if actual!=quote: raise ValueError('Booking changed. Preview the new dates again.')
        conn.execute('UPDATE reservations SET pickup_date=?,return_date=?,total_cents=?,discount_cents=? WHERE id=?',(actual['start'],actual['end'],actual['total'],actual['discount'],booking_id))
        event(conn,r,actor,'reschedule',f"{actual['old_start']}–{actual['old_end']} → {actual['start']}–{actual['end']}",actual['total']-actual['old_total'])


def add_block(car_id,actor,start,end,kind,reason):
    start,end,_=dates(start,end); reason=reason.strip()
    if kind not in ('Maintenance','Cleaning') or not 3<=len(reason)<=200: raise ValueError('Choose a block type and enter a reason.')
    with db.get_connection() as conn:
        conn.execute('BEGIN IMMEDIATE'); db.expire_pending(conn)
        if not conn.execute('SELECT 1 FROM cars WHERE id=?',(car_id,)).fetchone(): raise ValueError('Vehicle not found.')
        if conflict(conn,car_id,start,end): raise ValueError('Dates overlap a booking or existing service block.')
        conn.execute('INSERT INTO fleet_blocks(car_id,start_date,end_date,kind,reason,created_by) VALUES(?,?,?,?,?,?)',(car_id,start,end,kind,reason,actor))


def dashboard():
    today=date.today(); end=today+timedelta(days=14)
    with db.get_connection() as conn:
        db.expire_pending(conn)
        cars=conn.execute('SELECT * FROM cars ORDER BY make,model').fetchall()
        bookings=conn.execute('SELECT r.*,c.make,c.model FROM reservations r JOIN cars c ON c.id=r.car_id ORDER BY pickup_date').fetchall()
        blocks=conn.execute('SELECT b.*,c.make,c.model FROM fleet_blocks b JOIN cars c ON c.id=b.car_id ORDER BY start_date').fetchall()
    days=[(today+timedelta(days=i)).isoformat() for i in range(14)]
    schedule=[]; booked=capacity=0
    for c in cars:
        states=[]
        for d in days:
            service=next((b['kind'] for b in blocks if b['car_id']==c['id'] and b['start_date']<=d<b['end_date']),None)
            active=next((r for r in bookings if r['car_id']==c['id'] and ((r['status'] in ('Pending','Confirmed','Active') and r['pickup_date']<=d<r['return_date']) or (r['status']=='Active' and r['return_date']<=today.isoformat()))),None)
            state=service or ('On rent' if active and active['status']=='Active' else 'Reserved' if active else 'Disabled' if not c['available'] else 'Available')
            states.append(state)
            if c['available'] and not service:
                capacity+=1; booked+=bool(active and active['status'] in ('Confirmed','Active'))
        schedule.append((c,states))
    month=today.isoformat()[:7]
    return dict(cars=cars,bookings=bookings,blocks=blocks,days=days,schedule=schedule,utilization=round(100*booked/capacity) if capacity else 0,active=sum(r['status']=='Active' for r in bookings),overdue=sum(r['status']=='Active' and r['return_date']<=today.isoformat() for r in bookings),pickups=sum(r['status']=='Confirmed' and today.isoformat()<=r['pickup_date']<end.isoformat() for r in bookings),delivery=sum(r['delivery_status']=='Requested' and r['status']=='Confirmed' for r in bookings),value=sum(r['total_cents']+r['delivery_fee_cents'] for r in bookings if r['status'] in PAID and r['pickup_date'].startswith(month)))
