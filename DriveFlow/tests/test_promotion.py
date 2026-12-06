from datetime import date, timedelta
from importlib import import_module
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import database


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(database, "DATABASE", tmp_path / "driveflow.db")
    app = import_module("app").app
    database.initialize_database()
    with app.test_client() as client:
        yield client


def csrf(client):
    with client.session_transaction() as state:
        return state["csrf_token"]


def sign_in_as(client, email, car_id=None):
    account = database.get_customer_login(email.strip().lower())
    with client.session_transaction() as state:
        if account and state.get("customer_id") == account["id"]:
            return
        state.clear()
    endpoint = "/login" if account else "/signup"
    assert client.get(endpoint).status_code == 200
    data = {"name": "Test Renter", "email": email, "password": "driveflow-test-password",
            "csrf_token": csrf(client)}
    if car_id is not None:
        data["car_id"] = str(car_id)
    response = client.post(endpoint, data=data)
    assert response.status_code == 302
    if car_id is not None:
        assert response.location == f"/cars/{car_id}"


def reserve(client, day, email="test@example.com", car_id=1):
    sign_in_as(client, email)
    assert client.get(f"/cars/{car_id}").status_code == 200
    start = date.today() + timedelta(days=day)
    response = client.post(f"/reserve/{car_id}", data={
        "customer_name": "Test Renter",
        "customer_email": "other-booking-email@example.com",
        "csrf_token": csrf(client),
        "pickup_date": start.isoformat(),
        "return_date": (start + timedelta(days=1)).isoformat(),
        "total_cents": "1",
    })
    assert response.status_code == 302
    return response.location.rsplit("/", 1)[-1]


def pay(client, token, outcome="Success", reviewed_total=None):
    if reviewed_total is None:
        reviewed_total = database.get_reservation_by_token(token)["total_cents"]
    return client.post(f"/demo-checkout/{token}/submit", data={
        "outcome": outcome,
        "csrf_token": csrf(client),
        "reviewed_total_cents": str(reviewed_total),
    })


def test_first_three_paid_bookings_only(client):
    base = database.get_car(1)["daily_price_cents"]
    savings = (base + 2) // 5
    assert b"20% off your first 3 paid rentals" in client.get("/cars/1").data
    abandoned = reserve(client, 1)
    assert pay(client, abandoned, "Failed").status_code == 302

    for day in range(2, 6):
        email = " TEST@Example.com " if day == 3 else "test@example.com"
        token = reserve(client, day, email)
        row = database.get_reservation_by_token(token)
        discount = savings if day < 5 else 0
        assert row["customer_email"] == "test@example.com"
        assert row["discount_cents"] == discount
        assert row["total_cents"] == base - discount
        assert (b"Welcome Discount" in client.get(f"/demo-checkout/{token}").data) == bool(discount)
        assert pay(client, token).status_code == 302
        assert database.get_latest_simulated_payment(row["id"])["amount_cents"] == base - discount

    another_customer = reserve(client, 6, "another@example.com")
    assert database.get_reservation_by_token(another_customer)["discount_cents"] == savings


def test_stale_quote_requires_review_after_final_discount_is_used(client):
    for day in (1, 2):
        assert pay(client, reserve(client, day)).status_code == 302
    third = reserve(client, 3)
    fourth = reserve(client, 4)
    previous_amount = database.get_reservation_by_token(fourth)["total_cents"]
    assert pay(client, third).status_code == 302

    response = pay(client, fourth, reviewed_total=previous_amount)
    assert response.status_code == 409
    assert b"Review the updated amount" in response.data
    row = database.get_reservation_by_token(fourth)
    assert row["status"] == "Pending"
    assert row["discount_cents"] == 0
    assert database.get_latest_simulated_payment(row["id"]) is None
    assert pay(client, fourth, reviewed_total=previous_amount).status_code == 409
    assert pay(client, fourth).status_code == 302


def test_existing_confirmed_booking_keeps_total_and_counts_toward_limit(client):
    with database.get_connection() as conn:
        conn.execute("ALTER TABLE reservations DROP COLUMN discount_cents")
        conn.execute("""
            INSERT INTO reservations
                (car_id, customer_name, customer_email, pickup_date, return_date,
                 status, total_cents, access_token)
            VALUES (1, 'Existing', ' Test@Example.com ', '2025-01-01',
                    '2025-01-02', 'Confirmed', 12345, 'existing-booking')
        """)
    database.initialize_database()
    existing = database.get_reservation_by_token("existing-booking")
    assert existing["total_cents"] == 12345
    assert existing["discount_cents"] == 0
    for day in (1, 2):
        token = reserve(client, day)
        assert database.get_reservation_by_token(token)["discount_cents"] > 0
        assert pay(client, token).status_code == 302
    token = reserve(client, 3)
    assert database.get_reservation_by_token(token)["discount_cents"] == 0


def choose_coupon(client, token, code):
    return client.post(f"/demo-checkout/{token}/coupon", data={"coupon_code": code, "csrf_token": csrf(client)},
                       follow_redirects=True)


def test_coupon_options_follow_each_customers_history(client):
    other_car = next(car for car in database.get_all_cars()
                     if car["category"] != database.get_car(1)["category"])
    new_customer = reserve(client, 1, "another@example.com")
    assert b"Your coupons" not in client.get(f"/demo-checkout/{new_customer}").data
    assert b"isn't available" in choose_coupon(client, new_customer, "LOYALTY15").data

    for day in range(2, 8):
        assert pay(client, reserve(client, day)).status_code == 302

    token = reserve(client, 8)
    checkout = client.get(f"/demo-checkout/{token}")
    assert b"Your usual ride: 10% off" in checkout.data
    assert b"Frequent renter reward: 15% off" in checkout.data
    assert b"Welcome back: 10% off" not in checkout.data
    other_token = reserve(client, 8, car_id=other_car["id"])
    assert b"Your usual ride" not in client.get(f"/demo-checkout/{other_token}").data
    assert b"isn't available" in choose_coupon(client, other_token, "FAVORITE10").data

    subtotal = database.get_car(1)["daily_price_cents"]
    old_token = reserve(client, 9)
    assert choose_coupon(client, token, "LOYALTY15").status_code == 200
    assert choose_coupon(client, old_token, "LOYALTY15").status_code == 200
    discounted = subtotal - (subtotal * 15 + 50) // 100
    assert database.get_reservation_by_token(token)["total_cents"] == discounted
    assert pay(client, token, "Failed").status_code == 302
    assert pay(client, token).status_code == 302
    assert pay(client, old_token, reviewed_total=discounted).status_code == 409
    assert database.get_reservation_by_token(old_token)["total_cents"] == subtotal
    assert b"isn't available" in choose_coupon(client, old_token, "LOYALTY15").data
    assert choose_coupon(client, old_token, "FAVORITE10").status_code == 200
    assert choose_coupon(client, old_token, "").status_code == 200
    assert database.get_reservation_by_token(old_token)["total_cents"] == subtotal


def test_inactive_customer_cannot_use_removed_comeback_offer(client):
    for day in (1, 2, 3):
        assert pay(client, reserve(client, day)).status_code == 302
    with database.get_connection() as conn:
        conn.execute("UPDATE simulated_payments SET created_at = datetime('now', '-61 days')")
    token = reserve(client, 4)
    assert b"Welcome back: 10% off" not in client.get(f"/demo-checkout/{token}").data
    assert b"isn't available" in choose_coupon(client, token, "WELCOME_BACK10").data
    assert database.get_reservation_by_token(token)["discount_cents"] == 0
    assert pay(client, token).status_code == 302
    token = reserve(client, 5)
    assert b"Welcome back: 10% off" not in client.get(f"/demo-checkout/{token}").data

def test_guest_sees_offer_and_signed_in_customer_sees_remaining_uses(client):
    guest = client.get("/cars")
    assert b"20% off your first 3 paid rentals" in guest.data
    assert b"CA$377.60" in guest.data
    assert b"Create account to book" in client.get("/cars/1").data
    assert client.post("/signup", data={}).status_code == 400

    sign_in_as(client, "test@example.com", car_id=1)
    assert b"3 discounted rentals left" in client.get("/cars").data
    token = reserve(client, 1)
    assert pay(client, token).status_code == 302
    assert b"2 discounted rentals left" in client.get("/cars").data
    for day in (2, 3):
        assert pay(client, reserve(client, day)).status_code == 302
    returning = client.get("/cars")
    assert b"20% off your first 3 paid rentals" not in returning.data
    assert b"CA$377.60" not in returning.data
    assert b"CA$472.00" in returning.data

    assert client.post("/logout", data={"csrf_token": csrf(client)}).status_code == 302
    assert b"20% off your first 3 paid rentals" in client.get("/cars").data
    assert client.get(f"/reservation/{token}").status_code == 404
    sign_in_as(client, "other@example.com")
    assert client.get(f"/reservation/{token}").status_code == 404
    assert b"3 discounted rentals left" in client.get("/cars").data
    sign_in_as(client, "TEST@example.com")
    assert client.get(f"/reservation/{token}").status_code == 200
    assert b"CA$377.60" not in client.get("/cars").data


@pytest.mark.parametrize("use_first_reward", [True, False])
def test_frequent_renter_reward_repeats_after_every_six_paid_rentals(client, use_first_reward):
    for day in range(1, 7):
        assert pay(client, reserve(client, day)).status_code == 302

    seventh = reserve(client, 7)
    assert b"1 reward available" in client.get(f"/demo-checkout/{seventh}").data
    if use_first_reward:
        assert choose_coupon(client, seventh, "LOYALTY15").status_code == 200
    assert pay(client, seventh).status_code == 302

    for day in range(8, 13):
        token = reserve(client, day)
        checkout = client.get(f"/demo-checkout/{token}")
        assert (b"Frequent renter reward" in checkout.data) != use_first_reward
        assert pay(client, token).status_code == 302

    thirteenth = reserve(client, 13)
    expected = b"1 reward available" if use_first_reward else b"2 rewards available"
    assert expected in client.get(f"/demo-checkout/{thirteenth}").data
    assert choose_coupon(client, thirteenth, "LOYALTY15").status_code == 200
    assert pay(client, thirteenth).status_code == 302
    fourteenth = reserve(client, 14)
    assert (b"1 reward available" in client.get(f"/demo-checkout/{fourteenth}").data) != use_first_reward
