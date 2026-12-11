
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
    g, session, flash, make_response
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
    release_pending, cancel_customer_reservation, customer_reservations, can_customer_cancel, cancellation_fee,
    get_latest_simulated_payment
)

from secrets import token_urlsafe
from time import time
from price_import import (
    DEFAULT_LIVE_LOCATION, LIVE_LOCATIONS, RENT_TRIP_LOCATIONS,
    check_rent_trip_rates, live_market_report, rent_trip_url, compare_live_vehicle,
)
from database import apply_rate_import, recent_price_history
from promotion import automatic_discount, checkout_offers
from pricing_policy import MAX_OFFER_PERCENT, safe_market_rate, validate_manual_rate, MIN_DAILY_CENTS, MAX_MANUAL_DAILY_CENTS
from auth import init_auth, owned_reservation
from smartmatch import smartmatch
from loyalty import loyalty, get_active_membership, MEMBERSHIP_PLANS
from catalogue import catalogue_options, filter_vehicles, rental_dates, vehicle_image, CATEGORIES

app = Flask(__name__)

initialize_database()
init_auth(app)
app.register_blueprint(smartmatch)
app.register_blueprint(loyalty)
from ops_routes import ops
app.register_blueprint(ops)


@app.template_filter("cad")
def format_cad(cents):
    return f"CA${cents / 100:,.2f}"


@app.context_processor
def presentation_context():
    user = g.get("user")
    wallet = wallet_for(user["id"]) if user and user["role"] == "customer" else None
    welcome_offer = not user or bool(wallet and wallet["welcome"])
    membership_percent = MEMBERSHIP_PLANS[get_active_membership(user)]["discount"]
    name = user["name"].strip() if user else ""
    return dict(today=date.today().isoformat(), first_name=name.split()[0] if name else "",
                initials="".join(part[0].upper() for part in name.split()[:2]),
                can_customer_cancel=can_customer_cancel, cancellation_fee=lambda booking: cancellation_fee(booking, user),
                vehicle_image=vehicle_image, categories=CATEGORIES, welcome_offer=welcome_offer,
                rental_savings=lambda base: automatic_discount(base, wallet, membership_percent),
                automatic_discount_label="Welcome discount" if wallet and wallet["welcome"] else "Membership discount", max_offer_percent=MAX_OFFER_PERCENT, rent_trip_locations=RENT_TRIP_LOCATIONS,
                live_locations=LIVE_LOCATIONS, default_live_location=DEFAULT_LIVE_LOCATION,
                price_history=recent_price_history() if request.endpoint == "admin_prices" and user and user["role"] == "admin" else [])


@app.template_filter("date_label")
def date_label(value):
    try:
        day = date.fromisoformat(value)
        return day.strftime("%b") + f" {day.day}, {day.year}"
    except (ValueError, TypeError):
        return value or "Not selected"


@app.get("/health")
def health():
    import database
    with database.get_connection() as conn:
        conn.execute("SELECT id FROM cars LIMIT 1").fetchone()
    return {"status": "ok"}


@app.route("/")
def home():
    bookings = customer_reservations(g.user["id"], home=True) if g.user and g.user["role"] == "customer" else []
    response = make_response(render_template("index.html", home_bookings=bookings))
    if g.user:
        response.headers["Cache-Control"] = "private, no-store"
    return response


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


@app.post("/reservation/<token>/cancel")
def cancel_reservation(token):
    owned_reservation(token)
    try:
        fee = cancel_customer_reservation(token, g.user["id"], request.form.get("expected_fee"))
    except ValueError as exc:
        abort(409, str(exc))
    if fee is None:
        abort(400, "Only pending bookings or confirmed bookings up to pickup day can be cancelled before handover.")
    flash(f"Your reservation was cancelled. Simulated cancellation fee: {format_cad(fee)}. No real money was transferred.")
    if request.form.get("source") == "home":
        return redirect(url_for("home", _anchor="my-trips"))
    return redirect(url_for("auth.my_reservations"))


@app.post("/reservation/<token>/release")
def release_reservation(token):
    reservation = owned_reservation(token)
    if not release_pending(token, g.user["id"]):
        abort(400, "Only pending reservations can be released.")
    return redirect(url_for("car_details", car_id=reservation["car_id"],
                            pickup_date=reservation["pickup_date"], return_date=reservation["return_date"]))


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
        if not 1 <= len(name) <= 80 or percent is None or not 1 <= percent <= MAX_OFFER_PERCENT:
            error = f"Enter an offer name and a whole percentage between 1 and {MAX_OFFER_PERCENT}."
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
            if action == "preview_manual":
                session.pop("price_preview", None)
                car = get_car(request.form.get("manual_car_id", type=int))
                if car is None:
                    raise ValueError("Choose a DriveFlow vehicle.")
                reason = request.form.get("reason", "").strip()
                try:
                    rate = Decimal(request.form.get("manual_rate", ""))
                except InvalidOperation:
                    raise ValueError("Enter a valid CAD daily rate.")
                if (not rate.is_finite() or rate < Decimal(MIN_DAILY_CENTS)/100
                        or rate > Decimal(MAX_MANUAL_DAILY_CENTS)/100
                        or rate.as_tuple().exponent < -2):
                    raise ValueError("Enter a daily rate of CA$25–CA$2,000 with at most two decimal places.")
                new = int(rate * 100)
                old = car["daily_price_cents"]
                validate_manual_rate(old, new, reason)
                token = token_urlsafe(16)
                change = {"id": car["id"], "old": old, "new": new, "reason": reason}
                session["price_preview"] = {"source": "manual", "expires": time() + 300,
                    "token": token, "admin_id": g.user["id"], "changes": [change]}
                return render_template("admin_prices.html", manual_preview=change,
                    manual_vehicle=car, manual_token=token, live_cars=get_all_cars())
            if action == "apply_manual":
                saved = session.get("price_preview")
                if (not saved or saved.get("source") != "manual" or saved.get("expires", 0) < time()
                        or saved.get("admin_id") != g.user["id"]
                        or request.form.get("preview_token") != saved.get("token")):
                    raise ValueError("Manual correction preview expired or is out of date. Preview it again.")
                if request.form.get("confirm_manual") != "yes":
                    raise ValueError("Confirm the manual rate correction before applying it.")
                session.pop("price_preview", None)
                apply_rate_import(saved["changes"], source="manual", admin_id=g.user["id"])
                return redirect(url_for("admin_prices", updated=1))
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
                if source == "rent_trip":
                    raise ValueError("Advertised rates are reference only; use verified live quotes or edit the fleet manually.")
                apply_rate_import(changes, source=source, admin_id=g.user["id"])
                return redirect(url_for("admin_prices", updated=len(changes)))
            session.pop("price_preview", None)
            if action == "rent_trip_posted":
                location = request.form.get("rent_trip_location", "")
                rates = check_rent_trip_rates(location)
                suggestions = []  # Advertised listings are not independent live quotes.
                return render_template("admin_prices.html", rent_trip_rates=rates,
                                       rent_trip_suggestions=suggestions,
                                       rent_trip_source=rent_trip_url(location), live_cars=get_all_cars())
            if action in ("live_market", "demo_market"):
                car = get_car(request.form.get("live_car_id", type=int))
                if car is None or not car["available"]:
                    raise ValueError("Choose an active DriveFlow vehicle.")
                pickup, returned = request.form.get("pickup", ""), request.form.get("return", "")
                matches = get_catalogue_vehicles(pickup, returned)
                if any(row["id"] == car["id"] and row["date_conflict"] for row in matches):
                    raise ValueError("That DriveFlow vehicle is already booked for the selected dates.")
                location = request.form.get("live_location", DEFAULT_LIVE_LOCATION)
                if action == "demo_market":
                    start, end = date.fromisoformat(pickup), date.fromisoformat(returned)
                    days = (end - start).days
                    if location not in LIVE_LOCATIONS or start < date.today() or not 1 <= days <= 30:
                        raise ValueError("Choose a supported location and future rental of 1–30 days.")
                    offers = [{"supplier": {"name": f"Demo supplier {i}"},
                               "vehicle": {"name": f"{car['make']} {car['model']}", "category": car["category"]},
                               "price": {"currency": "CAD", "amount": str(Decimal(car["daily_price_cents"] * days * ratio) / 10000)}}
                              for i, ratio in enumerate((93, 95, 97), 1)]
                    report = compare_live_vehicle(offers, car, start, end, location)
                    return render_template("admin_prices.html", report=report, demo_market=True,
                                           live_car=car, live_cars=get_all_cars())
                report = live_market_report(pickup, returned, car["category"], car, location)
                quote_token = None
                suggested, reason = safe_market_rate(car["daily_price_cents"], report.get("market_daily", report["suggested_daily"]), report["pricing_count"], report["pricing_tier"])
                report = dict(report, suggested_daily=suggested, safety_reason=reason)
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

    return render_template(
        "demo_payment_result.html",
        reservation=reservation,
        payment=payment
    )




@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
def error_page(error):
    return render_template("error.html", error=error), error.code


if __name__ == "__main__":
    app.run(debug=True)
