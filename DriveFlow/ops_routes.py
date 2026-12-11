"""Authenticated rental operations and customer self-service routes."""
from datetime import date
from time import time
from secrets import token_urlsafe
from flask import Blueprint, abort, g, request, redirect, render_template, url_for, session, flash
from werkzeug.security import check_password_hash, generate_password_hash
from auth import owned_reservation
import database as db
import operations as op

ops=Blueprint('ops',__name__)

@ops.get('/admin/overview')
def overview():
    return render_template('ops_overview.html', **op.dashboard())

@ops.get('/admin/schedule')
def schedule():
    return render_template('ops_schedule.html', **op.dashboard())

@ops.post('/admin/schedule/block')
def block():
    try: op.add_block(int(request.form.get('car_id','')),g.user['id'],request.form.get('start',''),request.form.get('end',''),request.form.get('kind',''),request.form.get('reason',''))
    except ValueError as e: abort(400,str(e))
    return redirect(url_for('ops.schedule'))

@ops.post('/admin/schedule/<int:block_id>/remove')
def remove_block(block_id):
    with db.get_connection() as conn:
        if not conn.execute('DELETE FROM fleet_blocks WHERE id=?',(block_id,)).rowcount: abort(404)
    return redirect(url_for('ops.schedule'))

@ops.post('/admin/reservations/<int:booking_id>/action')
def action(booking_id):
    try: op.staff_action(booking_id,g.user['id'],request.form.get('action',''))
    except ValueError as e: abort(400,str(e))
    return redirect(url_for('admin_reservations'))

@ops.route('/reservation/<token>/change',methods=['GET','POST'])
def change(token):
    r=owned_reservation(token)
    return change_view(r,False)

@ops.route('/admin/reservations/<int:booking_id>/change',methods=['GET','POST'])
def staff_change(booking_id):
    with db.get_connection() as conn:
        try: r=op.booking(conn,booking_id)
        except ValueError: abort(404)
    return change_view(r,True)


def change_view(r,admin):
    destination=url_for('admin_reservations' if admin else 'auth.my_reservations')
    error=None; quote=None; nonce=None
    if request.method=='POST':
        try:
            if request.form.get('action')=='apply':
                saved=session.pop('rental_change',None)
                if not saved or saved['id']!=r['id'] or saved['actor']!=g.user['id'] or saved['nonce']!=request.form.get('nonce') or saved['expires']<time(): raise ValueError('Preview expired. Choose the dates again.')
                op.change_dates(r['id'],g.user['id'],saved['quote'],admin)
                if not admin: flash('Reservation dates updated. Any price adjustment is simulated.')
                return redirect(destination)
            session.pop('rental_change',None)
            with db.get_connection() as conn:
                db.expire_pending(conn)
                quote=op.quote_change(conn,op.booking(conn,r['id']),request.form.get('start',''),request.form.get('end',''))
            nonce=token_urlsafe(20)
            session['rental_change']=dict(id=r['id'],actor=g.user['id'],nonce=nonce,expires=time()+300,quote=quote)
        except ValueError as e: error=str(e)
    return render_template('ops_change.html',booking=r,quote=quote,nonce=nonce,error=error,destination=destination),400 if error else 200

@ops.route('/reservation/<token>/delivery',methods=['GET','POST'])
def delivery(token):
    r=owned_reservation(token); error=None
    if request.method=='POST':
        try:
            op.request_delivery(r['id'],g.user['id'],request.form.get('address',''))
            flash('Delivery requested. The simulated $25 fee applies only after staff approval.')
            return redirect(url_for('auth.my_reservations'))
        except ValueError as e: error=str(e)
    return render_template('ops_delivery.html',booking=r,error=error,fee=op.DELIVERY_FEE),400 if error else 200

@ops.route('/reservation/<token>/review',methods=['GET','POST'])
def review(token):
    r=owned_reservation(token)
    if r['status']!='Completed': abort(400,'Reviews require a completed rental.')
    error=None
    if request.method=='POST':
        try:
            op.review(r['id'],g.user['id'],request.form.get('rating',''),request.form.get('comment',''))
            flash('Your verified rental review was saved.')
            return redirect(url_for('auth.my_reservations'))
        except ValueError as e: error=str(e)
    with db.get_connection() as conn:
        prior=conn.execute('SELECT * FROM reviews WHERE reservation_id=?',(r['id'],)).fetchone()
    return render_template('ops_review.html',booking=r,prior=prior,error=error),400 if error else 200

@ops.route('/account/password',methods=['GET','POST'])
def password():
    error=None
    if request.method=='POST':
        current=request.form.get('current',''); new=request.form.get('new','')
        if not 8<=len(new)<=128 or new!=request.form.get('confirm'): error='Choose a matching password of 8–128 characters.'
        elif len(current)>128 or new==current: error='Enter your current password and a different new password.'
        else:
            with db.get_connection() as conn:
                conn.execute('BEGIN IMMEDIATE'); row=conn.execute('SELECT password_hash FROM users WHERE id=? AND active=1',(g.user['id'],)).fetchone()
                if not row or not check_password_hash(row['password_hash'],current): error='Incorrect current password.'
                else: conn.execute('UPDATE users SET password_hash=? WHERE id=?',(generate_password_hash(new),g.user['id']))
            if not error:
                session.clear()
                return redirect(url_for('auth.login'))
    return render_template('ops_password.html',error=error),400 if error else 200

@ops.route('/admin/specifications/<int:car_id>',methods=['GET','POST'])
def specs(car_id):
    car=db.get_car(car_id)
    if not car: abort(404)
    fields={'transmission':'Transmission','fuel_type':'Fuel type','luggage':'Luggage capacity','vehicle_class':'Vehicle class','mileage_policy':'Mileage policy'}
    if request.method=='POST':
        values=[request.form.get(k,'').strip() for k in fields]
        if any(len(v)>80 for v in values): abort(400,'Specifications must be at most 80 characters.')
        with db.get_connection() as conn:
            conn.execute('UPDATE cars SET transmission=?,fuel_type=?,luggage=?,vehicle_class=?,mileage_policy=? WHERE id=?',(*values,car_id))
        return redirect(url_for('admin_edit_car',car_id=car_id))
    return render_template('ops_specs.html',car=car,fields=fields)

@ops.get('/rental-information')
def information():
    return render_template('ops_information.html')

@ops.route('/admin/reviews',methods=['GET','POST'])
def moderate_reviews():
    with db.get_connection() as conn:
        if request.method=='POST':
            try: rid=int(request.form.get('review_id',''))
            except ValueError: abort(400,'Invalid review.')
            visible=request.form.get('visible')
            if visible not in ('0','1'): abort(400,'Invalid visibility.')
            if not conn.execute('UPDATE reviews SET hidden=? WHERE id=?',(1-int(visible),rid)).rowcount: abort(404)
            return redirect(url_for('ops.moderate_reviews'))
        reviews=conn.execute('SELECT r.*,c.make,c.model FROM reviews r JOIN cars c ON c.id=r.car_id ORDER BY r.id DESC').fetchall()
    return render_template('ops_moderation.html',reviews=reviews)
