
import os
import re
import secrets
from datetime import date
from decimal import (
    Decimal,
    InvalidOperation
)

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    abort,
    g,
    session
)
from werkzeug.security import check_password_hash, generate_password_hash


from promotion import WELCOME_DISCOUNT_PERCENT, WELCOME_RENTAL_LIMIT, welcome_savings

from database import (
    initialize_database,
    get_all_cars,
    get_car,
    get_car_reviews,
    create_reservation,
    get_reservation_by_token,
    get_all_reservations,
    add_car,
    update_car,
    update_car_availability,
    apply_checkout_coupon,
    available_coupons,
    simulate_payment,
    get_latest_simulated_payment,
    create_customer,
    get_customer,
    get_customer_login,
    get_welcome_rentals_remaining
)

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("DRIVEFLOW_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=64 * 1024,
)

initialize_database()


CUSTOMER_FORM_ENDPOINTS = {
    "signup", "login", "logout", "reserve_car", "demo_checkout_coupon", "submit_demo_payment",
}


@app.before_request
def load_customer():
    # Load the signed-in account and reject customer forms with an invalid CSRF token.
    customer_id = session.get("customer_id")
    g.customer = get_customer(customer_id) if customer_id is not None else None
    g.welcome_remaining = (
        get_welcome_rentals_remaining(g.customer["email"])
        if g.customer else WELCOME_RENTAL_LIMIT
    )
    if request.method == "POST" and request.endpoint in CUSTOMER_FORM_ENDPOINTS:
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            abort(400, "Please reopen the form and try again.")


@app.context_processor
def customer_form_tokens():
    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    return {"csrf_token": csrf_token}


def account_destination(car_id):
    if car_id is not None and get_car(car_id) is not None:
        return url_for("car_details", car_id=car_id)
    return url_for("cars")


def handle_account_form(signup):
    # Share validation between signup and login, then remember the account in the session.
    car_id = request.values.get("car_id", type=int)
    if g.customer:
        return redirect(account_destination(car_id))

    error = None
    email = request.form.get("email", "").strip().lower()
    name = request.form.get("name", "").strip()

    if request.method == "POST":
        password = request.form.get("password", "")
        if signup:
            if (not name or len(name) > 100 or len(email) > 254
                    or not re.fullmatch(r"[!-?A-~]+@[!-?A-~]+\.[!-?A-~]+", email)
                    or email.count("@") != 1 or not 8 <= len(password) <= 128):
                error = "Enter your name, a valid email, and a password of 8 to 128 characters."
                customer_id = None
            else:
                customer_id = create_customer(name, email, generate_password_hash(password))
                if customer_id is None:
                    error = "An account already uses that email. Sign in instead."
        else:
            account = get_customer_login(email)
            customer_id = (
                account["id"] if account and len(password) <= 128
                and check_password_hash(account["password_hash"], password) else None
            )
            if customer_id is None:
                error = "That email or password didn't match."

        if customer_id is not None:
            session.clear()
            session["customer_id"] = customer_id
            return redirect(account_destination(car_id))

    return render_template(
        "customer_account.html", signup=signup, car_id=car_id,
        error=error, email=email, name=name
    ), 400 if error else 200


@app.route("/signup", methods=["GET", "POST"])
def signup():
    return handle_account_form(signup=True)


@app.route("/login", methods=["GET", "POST"])
def login():
    return handle_account_form(signup=False)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("cars"))


def customer_reservation(token):
    # A booking token alone is insufficient: the signed-in account must own this reservation.
    reservation = get_reservation_by_token(token)
    if (not g.customer or reservation is None or
            reservation["customer_email"].strip().lower() != g.customer["email"]):
        abort(404)
    return reservation


@app.template_filter("cad")
def format_cad(cents):
    return f"CA${cents / 100:,.2f}"


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/cars")
def cars():
    category = request.args.get("category", "All")
    allowed_categories = {"All", "SUV", "Sedan", "Minivan"}

    if category not in allowed_categories:
        category = "All"

    if category == "All":
        vehicles = get_all_cars()
    else:
        vehicles = get_all_cars(category)

    # Show introductory prices to guests and accounts with welcome rentals remaining.
    welcome_prices = {
        car["id"]: car["daily_price_cents"] - welcome_savings(car["daily_price_cents"])
        for car in vehicles if g.welcome_remaining and car["available"] and car["daily_price_cents"] > 0
    }

    return render_template(
        "cars.html",
        cars=vehicles,
        selected_category=category,
        welcome_prices=welcome_prices,
        discount_percent=WELCOME_DISCOUNT_PERCENT,
        welcome_rentals=WELCOME_RENTAL_LIMIT
    )


def render_reservation_form(car, error=None, form=None):
    return render_template(
        "car_details.html",
        car=car,
        reviews=get_car_reviews(car["id"]),
        discount_percent=WELCOME_DISCOUNT_PERCENT,
        welcome_rentals=WELCOME_RENTAL_LIMIT,
        form=form or {},
        error=error
    )


@app.route("/cars/<int:car_id>")
def car_details(car_id):
    car = get_car(car_id)

    if car is None:
        abort(404)

    return render_reservation_form(car)


# ----------------------------------
# CREATE A RESERVATION
# ----------------------------------

@app.route("/reserve/<int:car_id>", methods=["POST"])
def reserve_car(car_id):

    car = get_car(car_id)

    if car is None:
        abort(404)

    if not g.customer:
        return redirect(url_for("signup", car_id=car_id))

    name = g.customer["name"]
    email = g.customer["email"]

    pickup = request.form.get(
        "pickup_date", ""
    )

    return_date = request.form.get(
        "return_date", ""
    )

    try:
        reservation_id, token = create_reservation(
            car_id,
            name,
            email,
            pickup,
            return_date
        )

    except ValueError as error:
        return render_reservation_form(car, str(error), request.form), 400

    return redirect(
        url_for(
            "reservation_success",
            token=token
        )
    )


# ----------------------------------
# RESERVATION CONFIRMATION
# ----------------------------------

@app.route("/reservation/<token>")
def reservation_success(token):

    reservation = customer_reservation(token)

    return render_template(
        "reservation_success.html",
        reservation=reservation
    )


# ----------------------------------
# ADMIN FORM VALIDATION
# ----------------------------------

def validate_car_form(form):
    make = form.get("make", "").strip()
    model = form.get("model", "").strip()
    category = form.get("category", "")

    if (
        not make or not model
        or len(make) > 80 or len(model) > 80
        or category not in ("SUV", "Sedan", "Minivan")
    ):
        raise ValueError("Invalid vehicle details.")

    try:
        seats = int(form.get("seats", ""))
        price = Decimal(form.get("daily_price", ""))
    except (ValueError, InvalidOperation):
        raise ValueError("Invalid seats or price.")

    if (
        seats < 1 or seats > 30
        or not price.is_finite()
        or price < 0 or price > 1000000
        or price.as_tuple().exponent < -2
    ):
        raise ValueError("Invalid seats or price.")

    cents = int(price * 100)

    return make, model, category, seats, cents


# ----------------------------------
# ADMIN DASHBOARD
# ----------------------------------

@app.route("/admin")
def admin():
    vehicles = get_all_cars()

    return render_template(
        "admin.html",
        cars=vehicles
    )


# ----------------------------------
# ADD VEHICLE
# ----------------------------------

@app.route("/admin/add", methods=["POST"])
def admin_add_car():

    try:
        values = validate_car_form(request.form)
    except ValueError as error:
        return str(error), 400

    add_car(*values)

    return redirect(url_for("admin"))


# ----------------------------------
# EDIT VEHICLE
# ----------------------------------

@app.route(
    "/admin/edit/<int:car_id>",
    methods=["GET", "POST"]
)
def admin_edit_car(car_id):

    car = get_car(car_id)

    if car is None:
        abort(404)

    if request.method == "POST":

        try:
            values = validate_car_form(request.form)
        except ValueError as error:
            return str(error), 400

        available = request.form.get("available", "")

        if available not in ("0", "1"):
            abort(400, "Invalid availability.")

        update_car(
            car_id,
            *values,
            int(available)
        )

        return redirect(url_for("admin"))

    return render_template(
        "edit_car.html",
        car=car
    )


# ----------------------------------
# TOGGLE AVAILABILITY
# ----------------------------------

@app.route(
    "/admin/availability/<int:car_id>",
    methods=["POST"]
)
def admin_toggle_availability(car_id):

    car = get_car(car_id)

    if car is None:
        abort(404)

    available = 0 if car["available"] else 1

    update_car_availability(car_id, available)

    return redirect(url_for("admin"))


# ----------------------------------
# STAFF RESERVATIONS
# ----------------------------------

@app.route("/admin/reservations")
def admin_reservations():
    reservations = get_all_reservations()

    return render_template(
        "admin_reservations.html",
        reservations=reservations
    )


# ----------------------------------
# SPRINT 03 - DEMO CHECKOUT
# ----------------------------------

@app.route("/demo-checkout/<token>")
def demo_checkout(token):
    reservation = customer_reservation(token)

    if reservation["status"] != "Pending":
        return redirect(
            url_for("demo_payment_result", token=token)
        )

    return render_template(
        "demo_checkout.html",
        reservation=reservation,
        coupons=available_coupons(reservation),
        coupon_error=request.args.get("coupon_error") == "1"
    )


@app.post("/demo-checkout/<token>/coupon")
def demo_checkout_coupon(token):
    # Verify ownership before accepting a coupon choice; eligibility is checked in the database.
    customer_reservation(token)
    try:
        apply_checkout_coupon(token, request.form.get("coupon_code", ""))
    except ValueError:
        return redirect(url_for("demo_checkout", token=token, coupon_error=1))
    return redirect(url_for("demo_checkout", token=token))


# ----------------------------------
# PROCESS SIMULATED PAYMENT
# ----------------------------------

@app.route(
    "/demo-checkout/<token>/submit",
    methods=["POST"]
)
def submit_demo_payment(token):
    customer_reservation(token)
    outcome = request.form.get("outcome", "")

    try:
        result = simulate_payment(token, outcome, request.form.get("reviewed_total_cents"))

    except ValueError as error:
        return str(error), 400

    if result == "PriceChanged":
        reservation = customer_reservation(token)
        return render_template(
            "demo_checkout.html",
            reservation=reservation,
            coupons=available_coupons(reservation),
            price_changed=True
        ), 409

    return redirect(
        url_for("demo_payment_result", token=token)
    )


# ----------------------------------
# SIMULATED PAYMENT RESULT
# ----------------------------------

@app.route("/demo-payment-result/<token>")
def demo_payment_result(token):
    reservation = customer_reservation(token)

    payment = get_latest_simulated_payment(
        reservation["id"]
    )

    return render_template(
        "demo_payment_result.html",
        reservation=reservation,
        payment=payment
    )




if __name__ == "__main__":
    app.run(debug=True)
