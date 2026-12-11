"""Account authentication, roles and session protection."""
import os
import re
import secrets
import sqlite3
from datetime import timedelta
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import click
from dotenv import load_dotenv
from flask import (
    Blueprint,
    abort,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
    flash
)
from werkzeug.security import check_password_hash, generate_password_hash

import database

auth = Blueprint("auth", __name__)
CUSTOMER_ROUTES = {
    "reserve_car",
    "reservation_success",
    "demo_checkout",
    "submit_demo_payment",
    "demo_payment_result",
    "auth.my_reservations",
    "car_details",
    "release_reservation",
    "my_coupons",
    "select_coupon",
    "auth.edit_profile",
    "loyalty.checkout",
    "loyalty.submit_payment",
    "loyalty.payment_result",
    "loyalty.cancel_membership",
    "cancel_booking",
}



# ----------------------------------
# UPDATE CUSTOMER INFORMATION
# ----------------------------------

def update_user(user_id, name, email):

    name = name.strip()
    email = email.strip().lower()

    if not name or len(name) > 100:
        raise ValueError("Enter a valid name.")

    if len(email) > 254 or not re.fullmatch(
        r"[^\s@]+@[^\s@]+\.[^\s@]+", email
    ):
        raise ValueError("Enter a valid email address.")

    try:

        with database.get_connection() as conn:

            cursor = conn.execute("""
                UPDATE users
                SET name = ?,
                    email = ?
                WHERE id = ?
                    AND role = 'customer'
                    AND active = 1
            """, (
                name,
                email,
                user_id
            ))

            if cursor.rowcount != 1:
                raise ValueError(
                    "Customer account not found."
                )

    except sqlite3.IntegrityError:

        raise ValueError(
            "An account with that email already exists."
        ) from None



def create_user(name, email, password, role="customer"):

    name = name.strip()
    email = email.strip().lower()

    if not name or len(name) > 100:
        raise ValueError("Enter a valid name.")

    if len(email) > 254 or not re.fullmatch(
        r"[^\s@]+@[^\s@]+\.[^\s@]+", email
    ):
        raise ValueError("Enter a valid email address.")

    if not 8 <= len(password) <= 128:
        raise ValueError(
            "Password must contain 8 to 128 characters."
        )

    if role not in ("customer", "admin"):
        raise ValueError("Invalid account role.")

    try:

        with database.get_connection() as conn:

            cursor = conn.execute("""
                INSERT INTO users (
                    name,
                    email,
                    password_hash,
                    role
                )
                VALUES (?, ?, ?, ?)
            """, (
                name,
                email,
                generate_password_hash(password),
                role
            ))

            return cursor.lastrowid

    except sqlite3.IntegrityError:

        raise ValueError(
            "An account with that email already exists."
        ) from None


def find_user(email):
    with database.get_connection() as conn:
        return conn.execute("SELECT * FROM users WHERE email = ?",
                            (email.strip().lower(),)).fetchone()


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def owned_reservation(token):
    reservation = database.get_reservation_by_token(token)
    if reservation is None or reservation["user_id"] != g.user["id"]:
        abort(404)
    return reservation


def init_auth(app):
    load_dotenv(Path(__file__).with_name(".env"))
    app.config.update(
        SECRET_KEY=os.getenv("DRIVEFLOW_SECRET_KEY") or secrets.token_hex(32),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(days=7),
    )

    @app.before_request
    def authorize_request():
        g.user = None
        if request.endpoint == "static":
            return
        if session.get("user_id") is not None:
            with database.get_connection() as conn:
                g.user = conn.execute(
                    """
                    SELECT id, name, email, role,
                        membership_tier,
                        membership_expiry
                    FROM users
                    WHERE id = ? AND active = 1
                    """,
                    (session["user_id"],),
                ).fetchone()
            if g.user is None:
                session.clear()

        admin_route = request.path == "/admin" or request.path.startswith("/admin/")
        customer_route = request.endpoint in CUSTOMER_ROUTES
        if admin_route or customer_route:
            if g.user is None:
                if request.endpoint == "car_details":
                    return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
                return redirect(url_for("auth.login"))
            if g.user["role"] != ("admin" if admin_route else "customer"):
                abort(403)

        if request.method == "POST":
            expected = session.get("_csrf", "")
            submitted = request.form.get("csrf_token", "")
            if not expected or not secrets.compare_digest(
                expected.encode(), submitted.encode()
            ):
                abort(400, "Invalid form token. Refresh the page and try again.")

    @app.context_processor
    def account_context():
        return {"current_user": g.get("user"), "csrf_token": csrf_token}

    @app.cli.command("create-admin")
    @click.option("--name", prompt=True)
    @click.option("--email", prompt=True)
    @click.password_option(confirmation_prompt=True)
    def create_admin(name, email, password):
        try:
            create_user(name, email, password, "admin")
        except ValueError as error:
            raise click.ClickException(str(error)) from None
        click.echo("Administrator created.")

    app.register_blueprint(auth)


def safe_next(value):
    """Allow only local vehicle detail destinations; reject open redirects."""
    if not value or any(char in value for char in ("\\", "\r", "\n")):
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme or parsed.netloc or not re.fullmatch(r"/cars/[0-9]+", parsed.path):
        return None
    return value if value.startswith("/cars/") else None


def start_session(user):
    session.clear()
    session["user_id"] = user["id"]
    session.permanent = True
    destination = safe_next(request.values.get("next")) if user["role"] == "customer" else None
    return redirect(destination or url_for("admin" if user["role"] == "admin" else "cars"))


@auth.route("/register", methods=["GET", "POST"])
def register():

    error = None

    if request.method == "POST":

        name = request.form.get("name", "")
        email = request.form.get("email", "")
        password = request.form.get("password", "")

        if password != request.form.get(
            "confirm_password", ""
        ):

            error = "Passwords must match."

        else:

            try:

                create_user(name, email, password)

                return start_session(find_user(email))

            except ValueError as exc:

                error = str(exc)

    return render_template(
        "account.html",
        registering=True,
        error=error,
        next_url=safe_next(request.values.get("next"))
    ), 400 if error else 200


@auth.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        user = find_user(request.form.get("email", ""))
        password = request.form.get("password", "")
        if user and user["active"] and len(password) <= 128 and check_password_hash(
            user["password_hash"], password
        ):
            return start_session(user)
        error = "Incorrect email or password."
    return render_template("account.html", registering=False, error=error, next_url=safe_next(request.values.get("next"))), 400 if error else 200


@auth.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


@auth.get("/my-reservations")
def my_reservations():

    user_id = g.user["id"]

    with database.get_connection() as conn:

        database.expire_pending(conn)

        reservations = conn.execute("""
            SELECT reservations.*,
                   cars.make,
                   cars.model,
                   cars.category,
                   cars.seats

            FROM reservations

            JOIN cars
                ON cars.id = reservations.car_id

            WHERE user_id = ?

            ORDER BY reservations.id DESC

        """, (user_id,)).fetchall()

    # Calculate customer savings

    savings = database.get_customer_savings(user_id)

    # Determine which reservations can be cancelled

    cancellable_ids = []

    for booking in reservations:

        try:

            database.calculate_cancellation(booking)

            cancellable_ids.append(booking["id"])

        except ValueError:

            pass

    today = date.today()

    return render_template(
        "my_reservations.html",
        reservations=reservations,
        savings=savings,
        cancellable_ids=cancellable_ids,
        current_month=today.strftime("%B %Y"),
        current_year=today.year
    )


# ----------------------------------
# EDIT CUSTOMER PROFILE
# ----------------------------------

@auth.route("/account/edit", methods=["GET", "POST"])
def edit_profile():

    error = None

    if request.method == "POST":

        name = request.form.get("name", "")
        email = request.form.get("email", "")

        current_password = request.form.get(
            "current_password", ""
        )

        with database.get_connection() as conn:

            user = conn.execute("""
                SELECT * FROM users
                WHERE id = ?
                    AND active = 1
                    AND role = 'customer'
            """, (g.user["id"],)).fetchone()

        if (
            user is None
            or len(current_password) > 128
            or not check_password_hash(
                user["password_hash"],
                current_password
            )
        ):

            error = "Incorrect current password."

        else:

            try:

                update_user(
                    g.user["id"],
                    name,
                    email
                )

                flash(
                    "Your account information has been updated."
                )

                return redirect(
                    url_for("auth.my_reservations")
                )

            except ValueError as exc:

                error = str(exc)

    return render_template(
        "edit_profile.html",
        error=error
    ), 400 if error else 200
