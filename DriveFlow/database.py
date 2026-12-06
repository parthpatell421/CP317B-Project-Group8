
from datetime import date
import secrets
import sqlite3
from pathlib import Path

from promotion import customer_coupons, welcome_discount, welcome_rentals_remaining

BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "driveflow.db"


def get_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def initialize_database():
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                password_hash TEXT NOT NULL
            )
        """)

        # Vehicles
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cars (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                make TEXT NOT NULL,
                model TEXT NOT NULL,
                category TEXT NOT NULL,
                seats INTEGER NOT NULL CHECK(seats > 0),
                daily_price_cents INTEGER NOT NULL
                    CHECK(daily_price_cents >= 0),
                available INTEGER NOT NULL DEFAULT 1
                    CHECK(available IN (0, 1)),
                image_filename TEXT NOT NULL
                    DEFAULT 'default-car.jpg'
            )
        """)

        # Reservations
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reservations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                car_id INTEGER NOT NULL,
                customer_name TEXT NOT NULL,
                customer_email TEXT NOT NULL,
                pickup_date TEXT NOT NULL,
                return_date TEXT NOT NULL,
                total_cents INTEGER NOT NULL,
                discount_cents INTEGER NOT NULL DEFAULT 0 CHECK(discount_cents >= 0),
                coupon_code TEXT,
                status TEXT NOT NULL DEFAULT 'Pending',
                access_token TEXT NOT NULL UNIQUE,
                FOREIGN KEY (car_id) REFERENCES cars(id)
            )
        """)

        # Keep existing reservations at their original price.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(reservations)")}
        if "discount_cents" not in columns:
            conn.execute("""ALTER TABLE reservations ADD COLUMN discount_cents
                          INTEGER NOT NULL DEFAULT 0 CHECK(discount_cents >= 0)""")

        if "coupon_code" not in columns:
            conn.execute("ALTER TABLE reservations ADD COLUMN coupon_code TEXT")

        conn.execute("""
            CREATE INDEX IF NOT EXISTS reservations_confirmed_email
            ON reservations (LOWER(TRIM(customer_email)))
            WHERE status = 'Confirmed'
        """)

        # Reviews
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                car_id INTEGER NOT NULL,
                reviewer_name TEXT NOT NULL,
                rating INTEGER NOT NULL
                    CHECK(rating BETWEEN 1 AND 5),
                comment TEXT NOT NULL,
                FOREIGN KEY (car_id) REFERENCES cars(id)
            )
        """)
        
        
        
        # Sprint 03 - Simulated payments
        conn.execute("""
            CREATE TABLE IF NOT EXISTS simulated_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reservation_id INTEGER NOT NULL,
                amount_cents INTEGER NOT NULL,
                outcome TEXT NOT NULL
                    CHECK(outcome IN ('Success', 'Failed')),
                created_at TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (reservation_id)
                    REFERENCES reservations(id)
            )
        """)

        # Insert sample vehicles once
        count = conn.execute(
            "SELECT COUNT(*) FROM cars"
        ).fetchone()[0]

        if count == 0:
            sample_cars = [
                (
                    "Mercedes-Benz", "GLE",
                    "SUV", 5, 47200, 1,
                    "mercedes-gle.jpg"
                ),
                (
                    "Porsche", "Cayenne",
                    "SUV", 5, 48900, 1,
                    "porsche-cayenne.jpg"
                ),
                (
                    "Honda", "Accord",
                    "Sedan", 5, 35800, 1,
                    "honda-accord.jpg"
                ),
                (
                    "Audi", "A5",
                    "Sedan", 5, 48400, 1,
                    "audi-a5.jpg"
                )
            ]

            conn.executemany("""
                INSERT INTO cars (
                    make, model, category, seats,
                    daily_price_cents, available,
                    image_filename
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, sample_cars)


def get_all_cars(category=None):
    with get_connection() as conn:
        if category:
            return conn.execute("""
                SELECT * FROM cars
                WHERE category = ?
                ORDER BY id
            """, (category,)).fetchall()

        return conn.execute("""
            SELECT * FROM cars ORDER BY id
        """).fetchall()


def get_car(car_id):
    with get_connection() as conn:
        return conn.execute("""
            SELECT * FROM cars WHERE id = ?
        """, (car_id,)).fetchone()


def get_car_reviews(car_id):
    with get_connection() as conn:
        return conn.execute("""
            SELECT * FROM reviews
            WHERE car_id = ?
            ORDER BY id DESC
        """, (car_id,)).fetchall()
        
        

# ----------------------------------
# RESERVATION FUNCTIONS
# ----------------------------------

def create_reservation(
    car_id,
    customer_name,
    customer_email,
    pickup_date,
    return_date
):
    # Convert date strings into Python dates
    start = date.fromisoformat(pickup_date)
    end = date.fromisoformat(return_date)

    # Check rental dates
    if start < date.today():
        raise ValueError("Pickup date cannot be in the past.")

    if end <= start:
        raise ValueError(
            "Return date must be after pickup date."
        )

    customer_name = customer_name.strip()
    customer_email = customer_email.strip()

    if (
        not customer_name
        or len(customer_name) > 100
        or not customer_email
        or len(customer_email) > 254
        or "@" not in customer_email
    ):
        raise ValueError("Please enter valid customer details.")

    conn = get_connection()

    try:
        # Reserve SQLite's write lock before checking
        conn.execute("BEGIN IMMEDIATE")

        car = conn.execute("""
            SELECT * FROM cars
            WHERE id = ?
        """, (car_id,)).fetchone()

        if car is None or not car["available"]:
            raise ValueError("This vehicle is unavailable.")

        # Find conflicting reservations
        conflict = conn.execute("""
            SELECT id FROM reservations
            WHERE car_id = ?
              AND status IN ('Pending', 'Confirmed')
              AND pickup_date < ?
              AND return_date > ?
            LIMIT 1
        """, (
            car_id,
            return_date,
            pickup_date
        )).fetchone()

        if conflict:
            raise ValueError(
                "Vehicle already booked for these dates."
            )

        rental_days = (end - start).days

        subtotal_cents = rental_days * car["daily_price_cents"]
        discount_cents = welcome_discount(conn, customer_email, subtotal_cents)
        total_cents = subtotal_cents - discount_cents

        token = secrets.token_urlsafe(24)

        cursor = conn.execute("""
            INSERT INTO reservations (
                car_id,
                customer_name,
                customer_email,
                pickup_date,
                return_date,
                total_cents,
                discount_cents,
                status,
                access_token
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 'Pending', ?)
        """, (
            car_id,
            customer_name,
            customer_email,
            pickup_date,
            return_date,
            total_cents,
            discount_cents,
            token
        ))

        conn.commit()

        return cursor.lastrowid, token

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def get_reservation_by_token(token):
    with get_connection() as conn:
        return conn.execute("""
            SELECT
                reservations.*,
                cars.make,
                cars.model
            FROM reservations
            JOIN cars
                ON reservations.car_id = cars.id
            WHERE reservations.access_token = ?
        """, (token,)).fetchone()


def get_all_reservations():
    with get_connection() as conn:
        return conn.execute("""
            SELECT
                reservations.*,
                cars.make,
                cars.model
            FROM reservations
            JOIN cars
                ON reservations.car_id = cars.id
            ORDER BY reservations.id DESC
        """).fetchall()


# ----------------------------------
# ADMIN VEHICLE MANAGEMENT
# ----------------------------------

def add_car(
    make, model, category,
    seats, daily_price_cents
):
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO cars (
                make, model, category,
                seats, daily_price_cents,
                available, image_filename
            )
            VALUES (?, ?, ?, ?, ?, 1, 'default-car.jpg')
        """, (
            make, model, category,
            seats, daily_price_cents
        ))


def update_car(
    car_id, make, model, category,
    seats, daily_price_cents, available
):
    with get_connection() as conn:
        conn.execute("""
            UPDATE cars
            SET make = ?,
                model = ?,
                category = ?,
                seats = ?,
                daily_price_cents = ?,
                available = ?
            WHERE id = ?
        """, (
            make, model, category,
            seats, daily_price_cents,
            available, car_id
        ))


def update_car_availability(car_id, available):
    with get_connection() as conn:
        conn.execute("""
            UPDATE cars
            SET available = ?
            WHERE id = ?
        """, (available, car_id))


# ----------------------------------
# SPRINT 03 - SIMULATED CHECKOUT
# ----------------------------------

def available_coupons(reservation):
    # Build checkout choices from this customer's history and the selected car category.
    with get_connection() as conn:
        category = conn.execute(
            "SELECT category FROM cars WHERE id = ?", (reservation["car_id"],)
        ).fetchone()["category"]
        return customer_coupons(conn, reservation["customer_email"], category)


def pending_booking_for_checkout(conn, token):
    reservation = conn.execute("""
        SELECT reservations.*, cars.category
        FROM reservations JOIN cars ON cars.id = reservations.car_id
        WHERE access_token = ?
    """, (token,)).fetchone()
    if reservation is None or reservation["status"] != "Pending":
        raise ValueError("This reservation is no longer pending.")
    return reservation


def update_checkout_discount(conn, reservation, code, *, require_eligible=False):
    # Rebuild the original subtotal and apply one eligible discount, without stacking.
    subtotal = reservation["total_cents"] + reservation["discount_cents"]
    discount = welcome_discount(conn, reservation["customer_email"], subtotal)
    if code:
        offers = customer_coupons(conn, reservation["customer_email"], reservation["category"])
        selected = next((offer for offer in offers if offer["code"] == code), None)
        if selected is None:
            if require_eligible:
                raise ValueError("That coupon isn't available for this rental.")
            code = None
        else:
            discount = (subtotal * selected["percent"] + 50) // 100
    else:
        code = None

    total = subtotal - discount
    if (discount, code) != (reservation["discount_cents"], reservation["coupon_code"]):
        conn.execute("""
            UPDATE reservations
            SET total_cents = ?, discount_cents = ?, coupon_code = ?
            WHERE id = ?
        """, (total, discount, code, reservation["id"]))
    return total


def apply_checkout_coupon(token, code):
    # Update the stored quote under a write lock so concurrent checkouts cannot conflict.
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        reservation = pending_booking_for_checkout(conn, token)
        update_checkout_discount(conn, reservation, code, require_eligible=True)


def simulate_payment(token, outcome, reviewed_total_cents):
    if outcome not in ("Success", "Failed"):
        raise ValueError("Invalid simulation outcome.")

    conn = get_connection()

    try:
        # Lock writes during the status update.
        conn.execute("BEGIN IMMEDIATE")

        reservation = pending_booking_for_checkout(conn, token)
        # Recheck eligibility at payment time in case another booking used the last reward.
        amount_cents = update_checkout_discount(conn, reservation, reservation["coupon_code"])

        # The form acknowledges the displayed price; it never sets the price.
        if reviewed_total_cents != str(amount_cents):
            conn.commit()
            return "PriceChanged"

        conn.execute("""
            INSERT INTO simulated_payments (
                reservation_id,
                amount_cents,
                outcome
            )
            VALUES (?, ?, ?)
        """, (
            reservation["id"],
            amount_cents,
            outcome
        ))

        if outcome == "Success":
            conn.execute("""
                UPDATE reservations
                SET status = 'Confirmed'
                WHERE id = ?
                  AND status = 'Pending'
            """, (reservation["id"],))

        conn.commit()
        return outcome

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def get_latest_simulated_payment(reservation_id):
    with get_connection() as conn:
        return conn.execute("""
            SELECT *
            FROM simulated_payments
            WHERE reservation_id = ?
            ORDER BY id DESC
            LIMIT 1
        """, (reservation_id,)).fetchone()

def create_customer(name, email, password_hash):
    # Store the password hash, never the plain password; duplicate emails return None.
    try:
        with get_connection() as conn:
            return conn.execute("""
                INSERT INTO customers (name, email, password_hash)
                VALUES (?, ?, ?)
            """, (name, email, password_hash)).lastrowid
    except sqlite3.IntegrityError:
        return None


def get_customer(customer_id):
    with get_connection() as conn:
        return conn.execute(
            "SELECT id, name, email FROM customers WHERE id = ?", (customer_id,)
        ).fetchone()


def get_customer_login(email):
    with get_connection() as conn:
        return conn.execute(
            "SELECT id, password_hash FROM customers WHERE email = ?", (email,)
        ).fetchone()


def get_welcome_rentals_remaining(email):
    with get_connection() as conn:
        return welcome_rentals_remaining(conn, email)
