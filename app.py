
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
    abort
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
    get_reservation_by_token
)

app = Flask(__name__)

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
        return render_template(
            "car_details.html",
            car=car,
            reviews=get_car_reviews(car_id),
            error=str(error)
        ), 400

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




if __name__ == "__main__":
    app.run(debug=True)
