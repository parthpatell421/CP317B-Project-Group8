import os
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
    session,
    flash
)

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
    simulate_payment,
    get_latest_simulated_payment,
    get_reservation_by_token,
    create_customer,
    authenticate_customer,
    get_customer,
    get_customer_reservations,
    update_customer,
    MEMBERSHIP_PLANS,
    get_active_membership,
    simulate_membership_payment,
    get_membership_payment,
    cancel_membership,
    get_customer_savings,
    get_customer_booking,
    calculate_cancellation,
    cancel_reservation,
    CANCELLATION_FEE_CENTS,
)

app = Flask(__name__)

app.secret_key = os.environ.get(
    "SECRET_KEY", "driveflow-local-demo-key"
)

initialize_database()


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

    return render_template(
        "cars.html",
        cars=vehicles,
        selected_category=category
    )


@app.route("/cars/<int:car_id>")
def car_details(car_id):
    car = get_car(car_id)

    if car is None:
        abort(404)

    reviews = get_car_reviews(car_id)

    return render_template(
        "car_details.html",
        car=car,
        reviews=reviews
    )


# ----------------------------------
# CREATE A RESERVATION
# ----------------------------------

@app.route("/reserve/<int:car_id>", methods=["POST"])
def reserve_car(car_id):

    car = get_car(car_id)

    if car is None:
        abort(404)

    name = request.form.get(
        "customer_name", ""
    ).strip()

    email = request.form.get(
        "customer_email", ""
    ).strip()


    customer_id = session.get("customer_id")

    if customer_id:

        customer = get_customer(customer_id)

        if customer is None:
            session.clear()
            return redirect(url_for("login"))

        name = customer["full_name"]
        email = customer["email"]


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
            return_date,
            customer_id=customer_id
        )

    except ValueError as error:
        return render_template(
            "car_details.html",
            car=car,
            reviews=get_car_reviews(car_id),
            error=str(error)
        ), 400

    if session.get("cart_car_id") == car_id:
        session.pop("cart_car_id", None)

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

    reservation = get_reservation_by_token(token)

    if reservation is None:
        abort(404)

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
    reservation = get_reservation_by_token(token)

    if reservation is None:
        abort(404)

    if reservation["status"] != "Pending":
        return redirect(
            url_for("demo_payment_result", token=token)
        )

    return render_template(
        "demo_checkout.html",
        reservation=reservation
    )


# ----------------------------------
# PROCESS SIMULATED PAYMENT
# ----------------------------------

@app.route(
    "/demo-checkout/<token>/submit",
    methods=["POST"]
)
def submit_demo_payment(token):
    outcome = request.form.get("outcome", "")

    try:
        simulate_payment(token, outcome)

    except ValueError as error:
        return str(error), 400

    return redirect(
        url_for("demo_payment_result", token=token)
    )


# ----------------------------------
# SIMULATED PAYMENT RESULT
# ----------------------------------

@app.route("/demo-payment-result/<token>")
def demo_payment_result(token):
    reservation = get_reservation_by_token(token)

    if reservation is None:
        abort(404)

    payment = get_latest_simulated_payment(
        reservation["id"]
    )

    return render_template(
        "demo_payment_result.html",
        reservation=reservation,
        payment=payment
    )


# Cart


@app.context_processor
def inject_cart():
    car_id = session.get("cart_car_id")

    cart_car = None

    if car_id:
        cart_car = get_car(car_id)

    return {
        "cart_car": cart_car,
        "cart_count": 1 if cart_car else 0
    }


@app.route("/cart/add/<int:car_id>", methods=["POST"])
def add_to_cart(car_id):

    car = get_car(car_id)

    if car is None:
        abort(404)

    if not car["available"]:
        abort(400, "This vehicle is unavailable.")

    session["cart_car_id"] = car_id

    return redirect(
        url_for("car_details", car_id=car_id)
    )


@app.route("/cart/remove", methods=["POST"])
def remove_from_cart():

    session.pop("cart_car_id", None)

    return redirect(url_for("cars"))




# CUSTOMER ACCOUNT

@app.context_processor
def inject_customer():

    customer_id = session.get("customer_id")

    customer = None

    if customer_id:
        customer = get_customer(customer_id)

    active_membership = get_active_membership(
        customer
    )

    return {
        "current_customer": customer,
        "active_membership": active_membership,
        "membership_plans": MEMBERSHIP_PLANS,
        "membership_discount": MEMBERSHIP_PLANS[
            active_membership
        ]["discount"]
    }

@app.route("/register", methods=["GET", "POST"])
def register():

    if session.get("customer_id"):
        return redirect(url_for("account"))

    if request.method == "POST":

        full_name = request.form.get("full_name", "")
        email = request.form.get("email", "")
        phone_number = request.form.get("phone_number", "")
        password = request.form.get("password", "")
        confirm_password = request.form.get(
            "confirm_password", ""
        )

        if password != confirm_password:
            return render_template(
                "register.html",
                error="Passwords do not match."
            ), 400

        try:
            customer_id = create_customer(
                full_name,
                email,
                phone_number,
                password
            )

        except ValueError as error:
            return render_template(
                "register.html",
                error=str(error)
            ), 400

        session["customer_id"] = customer_id

        return redirect(url_for("account"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():

    if session.get("customer_id"):
        return redirect(url_for("account"))

    if request.method == "POST":

        email = request.form.get("email", "")
        password = request.form.get("password", "")

        customer = authenticate_customer(
            email,
            password
        )

        if customer is None:
            return render_template(
                "login.html",
                error="Invalid email or password."
            ), 401

        session["customer_id"] = customer["id"]

        return redirect(url_for("account"))

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():

    session.clear()

    return redirect(url_for("home"))


@app.route("/account")
def account():

    customer_id = session.get("customer_id")

    if not customer_id:
        return redirect(url_for("login"))

    customer = get_customer(customer_id)

    if customer is None:
        session.clear()
        return redirect(url_for("login"))

    reservations = get_customer_reservations(
        customer_id
    )
    
    savings = get_customer_savings(customer_id)
    
    cancellable_ids = []

    cancellation_details = {}

    for booking in reservations:

        try:

            details = calculate_cancellation(booking)

            cancellable_ids.append(booking["id"])

            cancellation_details[booking["id"]] = details

        except ValueError:

            pass

    return render_template(
        "account.html",
        customer=customer,
        reservations=reservations,
        savings=savings,
        today=date.today().isoformat(),
        current_month=date.today().strftime("%B %Y"),
        current_year=date.today().year,
        cancellable_ids=cancellable_ids,
        cancellation_details=cancellation_details,
    )



# EDIT CUSTOMER 

@app.route("/account/edit", methods=["GET", "POST"])
def edit_profile():

    customer_id = session.get("customer_id")

    if not customer_id:
        return redirect(url_for("login"))

    customer = get_customer(customer_id)

    if customer is None:
        session.clear()
        return redirect(url_for("login"))

    if request.method == "POST":

        full_name = request.form.get("full_name", "")
        email = request.form.get("email", "")
        phone_number = request.form.get("phone_number", "")

        current_password = request.form.get(
            "current_password", ""
        )

        # Verify current password
        verified_customer = authenticate_customer(
            customer["email"],
            current_password
        )

        if verified_customer is None:
            return render_template(
                "edit_profile.html",
                customer=customer,
                error="Incorrect current password."
            ), 400

        try:

            update_customer(
                customer_id,
                full_name,
                email,
                phone_number
            )

        except ValueError as error:

            return render_template(
                "edit_profile.html",
                customer=customer,
                error=str(error)
            ), 400

        flash("Your account information has been updated.")

        return redirect(url_for("account"))

    return render_template(
        "edit_profile.html",
        customer=customer
    )



# ----------------------------------
# LOYALTY MEMBERSHIP ROUTES
# ----------------------------------

@app.route("/loyalty")
def loyalty():

    return render_template("loyalty.html")


# ----------------------------------
# MEMBERSHIP CHECKOUT
# ----------------------------------

@app.route("/membership-checkout/<tier>")
def membership_checkout(tier):

    customer_id = session.get("customer_id")

    if not customer_id:
        return redirect(url_for("login"))

    customer = get_customer(customer_id)

    if customer is None:
        session.clear()
        return redirect(url_for("login"))

    if tier not in ("Silver", "Gold", "Platinum"):
        abort(400, "Invalid membership plan.")

    current_tier = get_active_membership(customer)

    if current_tier == tier:
        return redirect(url_for("loyalty"))

    payment_token = secrets.token_urlsafe(24)

    session["membership_checkout"] = {
        "tier": tier,
        "token": payment_token
    }

    return render_template(
        "membership_checkout.html",
        tier=tier,
        plan=MEMBERSHIP_PLANS[tier],
        current_tier=current_tier,
        payment_token=payment_token
    )


# ----------------------------------
# PROCESS MEMBERSHIP PAYMENT
# ----------------------------------

@app.route(
    "/membership-checkout/<tier>/submit",
    methods=["POST"]
)
def submit_membership_payment(tier):

    customer_id = session.get("customer_id")

    if not customer_id:
        return redirect(url_for("login"))

    checkout = session.get("membership_checkout", {})

    payment_token = request.form.get(
        "payment_token", ""
    )

    if (
        not payment_token
        or checkout.get("tier") != tier
        or checkout.get("token") != payment_token
    ):
        abort(400, "Invalid or expired checkout.")

    outcome = request.form.get("outcome", "")

    try:

        payment_id = simulate_membership_payment(
            customer_id,
            tier,
            outcome,
            payment_token
        )

    except ValueError as error:
        return str(error), 400

    session.pop("membership_checkout", None)

    return redirect(
        url_for(
            "membership_payment_result",
            payment_id=payment_id
        )
    )


# ----------------------------------
# MEMBERSHIP PAYMENT RESULT
# ----------------------------------

@app.route("/membership-payment-result/<int:payment_id>")
def membership_payment_result(payment_id):

    customer_id = session.get("customer_id")

    if not customer_id:
        return redirect(url_for("login"))

    payment = get_membership_payment(
        payment_id,
        customer_id
    )

    if payment is None:
        abort(404)

    return render_template(
        "membership_payment_result.html",
        payment=payment
    )


# ----------------------------------
# CANCEL MEMBERSHIP
# ----------------------------------

@app.route("/membership/cancel", methods=["POST"])
def cancel_customer_membership():

    customer_id = session.get("customer_id")

    if not customer_id:
        return redirect(url_for("login"))

    customer = get_customer(customer_id)

    if customer is None:
        session.clear()
        return redirect(url_for("login"))

    cancel_membership(customer_id)

    session.pop("membership_checkout", None)

    flash("Your membership has been cancelled.")

    return redirect(url_for("account"))



# ----------------------------------
# CANCEL RESERVATION
# ----------------------------------

@app.route(
    "/reservation/cancel/<int:reservation_id>",
    methods=["GET", "POST"]
)
def cancel_booking(reservation_id):

    customer_id = session.get("customer_id")

    if not customer_id:

        return redirect(url_for("login"))

    booking = get_customer_booking(
        reservation_id,
        customer_id
    )

    if booking is None:

        abort(404)

    if request.method == "POST":

        quote = session.get(
            "cancellation_quote", {}
        )

        token = request.form.get(
            "cancellation_token", ""
        )

        if (
            not token
            or quote.get("token") != token
            or quote.get("reservation_id") != reservation_id
            or quote.get("customer_id") != customer_id
        ):

            abort(400, "Invalid cancellation request.")

        try:

            result = cancel_reservation(
                reservation_id,
                customer_id,
                quote["fee"],
                quote["refund"]
            )

        except ValueError as error:

            flash(str(error))

            return redirect(url_for("account"))

        session.pop("cancellation_quote", None)

        refund = format_cad(
            result["refund_cents"]
        )

        flash(
            f"Reservation #{reservation_id} cancelled. "
            f"Simulated refund: {refund}."
        )

        return redirect(url_for("account"))

    try:

        cancellation = calculate_cancellation(
            booking
        )

    except ValueError as error:

        flash(str(error))

        return redirect(url_for("account"))

    token = secrets.token_urlsafe(24)

    session["cancellation_quote"] = {
        "token": token,
        "customer_id": customer_id,
        "reservation_id": reservation_id,
        "fee": cancellation["cancellation_fee_cents"],
        "refund": cancellation["refund_cents"]
    }

    return render_template(
        "cancel_reservation.html",
        booking=booking,
        cancellation=cancellation,
        cancellation_token=token
    )


if __name__ == "__main__":
    app.run(debug=True)
