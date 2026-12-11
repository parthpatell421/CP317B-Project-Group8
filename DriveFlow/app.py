
from datetime import date
from urllib.parse import urlsplit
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
    g, session
)


from database import (
    initialize_database, wallet_for, apply_coupon,
    list_staff_offers, create_staff_offer, set_staff_offer_active,
    get_all_cars,
    get_car,
    get_car_reviews,
    create_reservation,
    get_all_reservations,
    add_car,
    update_car,
    update_car_availability,
    simulate_payment,
    get_catalogue_vehicles,
    release_pending,
    get_latest_simulated_payment,
    calculate_cancellation,
    cancel_reservation,
    get_cancellation
)

from secrets import token_urlsafe
from time import time
from price_import import (
    DEFAULT_LIVE_LOCATION, LIVE_LOCATIONS, RENT_TRIP_LOCATIONS,
    check_rent_trip_rates, live_market_report, rent_trip_url, suggest_rent_trip_rates,
)
from database import apply_rate_import
from promotion import checkout_offers
from auth import init_auth, owned_reservation
from smartmatch import smartmatch
from loyalty import loyalty
from catalogue import catalogue_options, filter_vehicles, rental_dates, vehicle_image, CATEGORIES

from flask import flash
from secrets import compare_digest

app = Flask(__name__)

initialize_database()
init_auth(app)
app.register_blueprint(smartmatch)
app.register_blueprint(loyalty)


@app.template_filter("cad")
def format_cad(cents):
    return f"CA${cents / 100:,.2f}"


@app.context_processor
def presentation_context():
    user = g.get("user")
    welcome_offer = not user or (user["role"] == "customer" and wallet_for(user["id"])["welcome"])
    name = user["name"].strip() if user else ""
    return dict(today=date.today().isoformat(), first_name=name.split()[0] if name else "",
                initials="".join(part[0].upper() for part in name.split()[:2]),
                vehicle_image=vehicle_image, categories=CATEGORIES, welcome_offer=welcome_offer, rent_trip_locations=RENT_TRIP_LOCATIONS,
                live_locations=LIVE_LOCATIONS, default_live_location=DEFAULT_LIVE_LOCATION)


@app.template_filter("date_label")
def date_label(value):
    try:
        day = date.fromisoformat(value)
        return day.strftime("%b") + f" {day.day}, {day.year}"
    except (ValueError, TypeError):
        return value or "Not selected"


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/cars")
def cars():
    try:
        values, start, end, days, passengers, max_cents, min_rating = catalogue_options(request.args)
    except ValueError as error:
        values, start, end, days, passengers, max_cents, min_rating = catalogue_options({})
        return render_template("cars.html", cars=[], values=values, days=days,
                               error=str(error)), 400
    vehicles = filter_vehicles(get_catalogue_vehicles(start, end), values["category"],
                               passengers, max_cents, min_rating, values["sort"], days)
    return render_template("cars.html", cars=vehicles, values=values, days=days)


def catalogue_back(value, start=None, end=None):
    if value and not any(c in value for c in ("\\", "\r", "\n")):
        try:
            parsed = urlsplit(value)
            if not parsed.scheme and not parsed.netloc and parsed.path == "/cars" and value.startswith("/cars"):
                return value
        except ValueError:
            pass
    return url_for("cars", pickup_date=start or "", return_date=end or "")


def detail_context(car_id, pickup="", returned="", back="", error=None):
    car = get_car(car_id)
    if car is None:
        abort(404)
    start, end, days = None, None, None
    try:
        start, end, days = rental_dates(pickup, returned)
    except ValueError as exc:
        error = error or str(exc)
    row = next((c for c in get_catalogue_vehicles(start, end) if c["id"] == car_id), None)
    if row is None:
        abort(404)
    return dict(car=row, reviews=get_car_reviews(car_id), start=start or pickup,
                end=end or returned, days=days,
                bookable=bool(days and row["available"] and not row["date_conflict"]),
                back=catalogue_back(back, start, end), error=error)


@app.route("/cars/<int:car_id>")
def car_details(car_id):
    context = detail_context(car_id, request.args.get("pickup_date", ""),
                             request.args.get("return_date", ""), request.args.get("back", ""))
    return render_template("car_details.html", **context), 400 if context["error"] else 200


# ----------------------------------
# CREATE A RESERVATION
# ----------------------------------

@app.route("/reserve/<int:car_id>", methods=["POST"])
def reserve_car(car_id):

    car = get_car(car_id)

    if car is None:
        abort(404)

    pickup = request.form.get(
        "pickup_date", ""
    )

    return_date = request.form.get(
        "return_date", ""
    )

    try:
        start, end, days = rental_dates(pickup, return_date)
        if not days:
            raise ValueError("Choose both rental dates.")
        reservation_id, token = create_reservation(
            car_id,
            g.user["id"],
            pickup,
            return_date
        )

    except ValueError as error:
        return render_template("car_details.html", **detail_context(
            car_id, pickup, return_date, request.form.get("back", ""), str(error)
        )), 400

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

    reservation = owned_reservation(token)

    if reservation is None:
        abort(404)

    if reservation["status"] == "Pending":
        return redirect(url_for("demo_checkout", token=token))
    return redirect(url_for("demo_payment_result", token=token))


@app.post("/reservation/<token>/release")
def release_reservation(token):
    reservation = owned_reservation(token)
    if not release_pending(token, g.user["id"]):
        abort(400, "Only pending reservations can be released.")
    return redirect(url_for("car_details", car_id=reservation["car_id"],
                            pickup_date=reservation["pickup_date"], return_date=reservation["return_date"]))


# ----------------------------------
# CANCEL CUSTOMER RESERVATION
# ----------------------------------

@app.route(
    "/reservation/<token>/cancel",
    methods=["GET", "POST"]
)
def cancel_booking(token):

    reservation = owned_reservation(token)

    if reservation is None:
        abort(404)

    reservation_id = reservation["id"]

    user_id = g.user["id"]

    if request.method == "POST":

        quote = session.get(
            "cancellation_quote", {}
        )

        submitted_token = request.form.get(
            "cancellation_token", ""
        )

        expected_token = quote.get("token", "")

        if (
            quote.get("reservation_id") != reservation_id

            or quote.get("user_id") != user_id

            or not expected_token

            or not compare_digest(
                expected_token,
                submitted_token
            )
        ):

            abort(
                400,
                "Invalid cancellation request. Please try again."
            )

        try:

            details = cancel_reservation(
                reservation_id,
                user_id,
                quote["fee"],
                quote["refund"]
            )

        except ValueError as error:

            session.pop("cancellation_quote", None)

            flash(str(error))

            return redirect(
                url_for(
                    "cancel_booking",
                    token=token
                )
            )

        session.pop("cancellation_quote", None)

        return redirect(
            url_for(
                "demo_payment_result",
                token=token
            )
        )

    # Calculate the cancellation quote

    try:

        details = calculate_cancellation(
            reservation
        )

    except ValueError as error:

        flash(str(error))

        return redirect(
            url_for("auth.my_reservations")
        )

    cancellation_token = token_urlsafe(32)

    session["cancellation_quote"] = {
        "reservation_id": reservation_id,
        "user_id": user_id,
        "token": cancellation_token,
        "fee": details["cancellation_fee_cents"],
        "refund": details["refund_cents"]
    }

    return render_template(
        "cancel_reservation.html",
        reservation=reservation,
        cancellation=details,
        cancellation_token=cancellation_token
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
    reservations = get_all_reservations()
    stats = dict(fleet=len(vehicles), active=sum(c["available"] for c in vehicles),
                 pending=sum(r["status"] == "Pending" for r in reservations),
                 confirmed=sum(r["status"] == "Confirmed" for r in reservations),
                 booked=sum(r["total_cents"] for r in reservations if r["status"] == "Confirmed"))
    return render_template("admin.html", cars=vehicles, stats=stats)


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

@app.route("/admin/offers", methods=["GET", "POST"])
def admin_offers():
    # Publish offers from the admin area; validate the discount before saving.
    error = None
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        percent = request.form.get("percent", type=int)
        if not 1 <= len(name) <= 80 or percent is None or not 1 <= percent <= 100:
            error = "Enter an offer name and a whole percentage between 1 and 100."
        else:
            create_staff_offer(name, percent)
            return redirect(url_for("admin_offers"))
    return render_template("admin_offers.html", offers=list_staff_offers(), error=error), 400 if error else 200


@app.post("/admin/offers/<int:offer_id>/availability")
def admin_offer_availability(offer_id):
    active = request.form.get("active")
    if active not in ("0", "1"):
        abort(400)
    if not set_staff_offer_active(offer_id, int(active)):
        abort(404)
    return redirect(url_for("admin_offers"))


@app.route("/admin/prices", methods=["GET", "POST"])
def admin_prices():
    error = None
    if request.method == "POST":
        try:
            action = request.form.get("action")
            if action in ("apply", "apply_live"):
                saved = session.get("price_preview")
                source = "reefapi" if action == "apply_live" else "rent_trip"
                if not saved or saved.get("source") != source or saved["expires"] < time():
                    raise ValueError("Preview the rates again before applying them.")
                # Tie the Apply button to the live rate preview the admin reviewed.
                if source == "reefapi" and request.form.get("preview_token") != saved["token"]:
                    raise ValueError("This price preview is out of date. Search for live rates again.")
                chosen = set(request.form.getlist("car_id"))
                changes = [change for change in saved["changes"] if str(change["id"]) in chosen]
                if not changes:
                    raise ValueError("No previewed rate was selected. Preview the rates again.")
                session.pop("price_preview", None)
                apply_rate_import(changes)
                return redirect(url_for("admin_prices", updated=len(changes)))
            session.pop("price_preview", None)
            if action == "rent_trip_posted":
                location = request.form.get("rent_trip_location", "")
                rates = check_rent_trip_rates(location)
                suggestions = suggest_rent_trip_rates(get_all_cars(), rates)
                if len(suggestions) > 50:
                    raise ValueError("Too many matching price changes to preview at once.")
                if suggestions:
                    session["price_preview"] = {
                        "expires": time() + 300, "source": "rent_trip",
                        "changes": [{key: row[key] for key in ("id", "old", "new")} for row in suggestions],
                    }
                return render_template("admin_prices.html", rent_trip_rates=rates,
                                       rent_trip_suggestions=suggestions,
                                       rent_trip_source=rent_trip_url(location), live_cars=get_all_cars())
            if action == "live_market":
                car = get_car(request.form.get("live_car_id", type=int))
                if car is None or not car["available"]:
                    raise ValueError("Choose an active DriveFlow vehicle.")
                pickup, returned = request.form.get("pickup", ""), request.form.get("return", "")
                matches = get_catalogue_vehicles(pickup, returned)
                if any(row["id"] == car["id"] and row["date_conflict"] for row in matches):
                    raise ValueError("That DriveFlow vehicle is already booked for the selected dates.")
                location = request.form.get("live_location", DEFAULT_LIVE_LOCATION)
                report = live_market_report(pickup, returned, car["category"], car, location)
                quote_token = None
                suggested = report["suggested_daily"]
                current = car["daily_price_cents"]
                if suggested and suggested != current:
                    quote_token = token_urlsafe(16)
                    session["price_preview"] = {
                        "expires": time() + 300, "source": "reefapi", "token": quote_token,
                        "changes": [{"id": car["id"], "old": current, "new": suggested}],
                    }
                return render_template("admin_prices.html", report=report,
                                       live_car=car, live_quote_token=quote_token,
                                       live_cars=get_all_cars())
            abort(400)
        except ValueError as problem:
            error = str(problem)
    return render_template("admin_prices.html", error=error,
                           updated=request.args.get("updated", type=int),
                           live_cars=get_all_cars()), 400 if error else 200



@app.get("/my-coupons")
def my_coupons():
    # Build the coupon wallet from the signed-in customer’s paid booking history.
    return render_template("my_coupons.html", wallet=wallet_for(g.user["id"]))


@app.post("/demo-checkout/<token>/coupon")
def select_coupon(token):
    # Check ownership before changing the discount on a pending booking.
    owned_reservation(token)
    try:
        apply_coupon(token, g.user["id"], request.form.get("coupon_code", ""))
    except ValueError as error:
        return str(error), 400
    return redirect(url_for("demo_checkout", token=token))


@app.route("/demo-checkout/<token>")
def demo_checkout(token):
    reservation = owned_reservation(token)

    if reservation is None:
        abort(404)

    if reservation["status"] != "Pending":
        return redirect(
            url_for("demo_payment_result", token=token)
        )

    days = (date.fromisoformat(reservation["return_date"]) -
            date.fromisoformat(reservation["pickup_date"])).days
    return render_template("demo_checkout.html", reservation=reservation,
                           days=days, daily_cents=(reservation["total_cents"] + reservation["discount_cents"]) // days if days > 0 else 0,
                           offers=checkout_offers(wallet_for(g.user["id"]), reservation["category"]),
                           price_changed=request.args.get("price_changed") == "1")


# ----------------------------------
# PROCESS SIMULATED PAYMENT
# ----------------------------------

@app.route(
    "/demo-checkout/<token>/submit",
    methods=["POST"]
)
def submit_demo_payment(token):
    owned_reservation(token)
    outcome = request.form.get("outcome", "")

    try:
        result = simulate_payment(token, outcome, request.form.get("reviewed_total_cents"))
        if result == "PriceChanged":
            return redirect(url_for("demo_checkout", token=token, price_changed=1))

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

    reservation = owned_reservation(token)

    if reservation is None:
        abort(404)

    payment = get_latest_simulated_payment(
        reservation["id"]
    )

    cancellation = get_cancellation(
        reservation["id"]
    )

    return render_template(
        "demo_payment_result.html",
        reservation=reservation,
        payment=payment,
        cancellation=cancellation
    )




@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
def error_page(error):
    return render_template("error.html", error=error), error.code


if __name__ == "__main__":
    app.run(debug=True)
