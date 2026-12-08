
from datetime import date, timedelta, datetime, time
from zoneinfo import ZoneInfo
import secrets
import sqlite3
from pathlib import Path
from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)
import re


BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "driveflow.db"


# LOYALTY PLANS

MEMBERSHIP_PLANS = {
    "Standard": {
        "price_cents": 0,
        "discount": 0,
        "cancellation_hours": None
    },

    "Silver": {
        "price_cents": 1999,
        "discount": 5,
        "cancellation_hours": 120
    },

    "Gold": {
        "price_cents": 3999,
        "discount": 10,
        "cancellation_hours": 48
    },

    "Platinum": {
        "price_cents": 6999,
        "discount": 15,
        "cancellation_hours": 24
    }
}

CANCELLATION_FEE_CENTS = 5000

PICKUP_TIME = time(9, 0)

RENTAL_TIMEZONE = ZoneInfo("America/Toronto")


def get_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def initialize_database():
    with get_connection() as conn:

        # Customers
        conn.execute("""
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                phone_number TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP
            )
        """)
        columns = conn.execute(
            "PRAGMA table_info(customers)"
        ).fetchall()

        column_names = [
            column["name"] for column in columns
        ]

        if "phone_number" not in column_names:
            conn.execute("""
                ALTER TABLE customers
                ADD COLUMN phone_number TEXT NOT NULL DEFAULT ''
            """)

        # Loyalty membership

        columns = conn.execute(
            "PRAGMA table_info(customers)"
        ).fetchall()

        column_names = [
            column["name"] for column in columns
        ]

        if "membership_tier" not in column_names:
            conn.execute("""
                ALTER TABLE customers
                ADD COLUMN membership_tier TEXT
                NOT NULL DEFAULT 'Standard'
            """)

        if "membership_expiry" not in column_names:
            conn.execute("""
                ALTER TABLE customers
                ADD COLUMN membership_expiry TEXT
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
                status TEXT NOT NULL DEFAULT 'Pending',
                access_token TEXT NOT NULL UNIQUE,
                FOREIGN KEY (car_id) REFERENCES cars(id)
            )
        """)
        # Add customer ID to existing reservations table

        columns = conn.execute(
            "PRAGMA table_info(reservations)"
        ).fetchall()

        column_names = [
            column["name"] for column in columns
        ]

        if "customer_id" not in column_names:
            conn.execute("""
                ALTER TABLE reservations
                ADD COLUMN customer_id INTEGER
                REFERENCES customers(id)
            """)

        # Loyalty discount

        columns = conn.execute(
            "PRAGMA table_info(reservations)"
        ).fetchall()

        column_names = [
            column["name"] for column in columns
        ]

        if "subtotal_cents" not in column_names:
            conn.execute("""
                ALTER TABLE reservations
                ADD COLUMN subtotal_cents INTEGER
                NOT NULL DEFAULT 0
            """)

            conn.execute("""
                UPDATE reservations
                SET subtotal_cents = total_cents
            """)

        if "discount_percent" not in column_names:
            conn.execute("""
                ALTER TABLE reservations
                ADD COLUMN discount_percent INTEGER
                NOT NULL DEFAULT 0
            """)

        if "discount_cents" not in column_names:
            conn.execute("""
                ALTER TABLE reservations
                ADD COLUMN discount_cents INTEGER
                NOT NULL DEFAULT 0
            """)

        if "membership_tier" not in column_names:
            conn.execute("""
                ALTER TABLE reservations
                ADD COLUMN membership_tier TEXT
                NOT NULL DEFAULT 'Standard'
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

        # Simulated membership payments

        conn.execute("""
            CREATE TABLE IF NOT EXISTS membership_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL,
                previous_tier TEXT NOT NULL,
                membership_tier TEXT NOT NULL,
                amount_cents INTEGER NOT NULL,
                payment_token TEXT NOT NULL UNIQUE,
                outcome TEXT NOT NULL
                    CHECK(outcome IN ('Success', 'Failed')),
                created_at TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (customer_id)
                    REFERENCES customers(id)
            )
        """)

        # Reservation cancellations

        conn.execute("""
            CREATE TABLE IF NOT EXISTS cancellations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,

                reservation_id INTEGER NOT NULL UNIQUE,

                customer_id INTEGER NOT NULL,

                membership_tier TEXT NOT NULL,

                amount_paid_cents INTEGER NOT NULL,

                cancellation_fee_cents INTEGER NOT NULL,

                refund_cents INTEGER NOT NULL,

                cancelled_at TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (reservation_id)
                    REFERENCES reservations(id),

                FOREIGN KEY (customer_id)
                    REFERENCES customers(id)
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
    return_date,
    customer_id=None
):
    # Convert date strings into Python dates
    start = date.fromisoformat(pickup_date)
    end = date.fromisoformat(return_date)

    # Check rental dates
    if start < date.today():
        raise ValueError("Pickup date cannot be in the past.")

    pickup_datetime = datetime.combine(
        start,
        PICKUP_TIME,
        tzinfo=RENTAL_TIMEZONE
    )

    if pickup_datetime <= datetime.now(RENTAL_TIMEZONE):

        raise ValueError(
            "The scheduled pickup time has already passed."
        )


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

        rental_days = (end - start).days

        subtotal_cents = (
            rental_days * car["daily_price_cents"]
        )

        # Determine membership

        membership_tier = "Standard"

        if customer_id is not None:

            customer = conn.execute("""
                SELECT * FROM customers
                WHERE id = ?
            """, (customer_id,)).fetchone()

            if customer is None:
                raise ValueError("Customer account not found.")

            membership_tier = get_active_membership(
                customer
            )

        # Calculate membership discount

        discount_percent = MEMBERSHIP_PLANS[
            membership_tier
        ]["discount"]

        discount_cents = (
            subtotal_cents * discount_percent + 50
        ) // 100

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
                status,
                access_token,
                customer_id,
                subtotal_cents,
                discount_percent,
                discount_cents,
                membership_tier
            )
            VALUES (
                ?, ?, ?, ?, ?, ?,
                'Pending', ?, ?, ?, ?, ?, ?
            )
        """, (
            car_id,
            customer_name,
            customer_email,
            pickup_date,
            return_date,
            total_cents,
            token,
            customer_id,
            subtotal_cents,
            discount_percent,
            discount_cents,
            membership_tier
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

def simulate_payment(token, outcome):
    if outcome not in ("Success", "Failed"):
        raise ValueError("Invalid simulation outcome.")

    conn = get_connection()

    try:
        # Lock writes during the status update.
        conn.execute("BEGIN IMMEDIATE")

        reservation = conn.execute("""
            SELECT *
            FROM reservations
            WHERE access_token = ?
        """, (token,)).fetchone()

        if reservation is None:
            raise ValueError("Reservation not found.")

        if reservation["status"] != "Pending":
            raise ValueError(
                "This reservation is no longer pending."
            )

        # The amount comes from the stored reservation,
        # never from browser input.
        amount_cents = reservation["total_cents"]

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



# CUSTOMER ACCOUNT
def normalize_phone_number(phone_number):

    phone_number = phone_number.strip()

    if not re.fullmatch(r"\+?[0-9() -]+", phone_number):
        raise ValueError("Please enter a valid phone number.")

    digits = re.sub(r"\D", "", phone_number)

    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]

    if len(digits) != 10:
        raise ValueError(
            "Phone number must contain 10 digits."
        )

    return "+1" + digits

def create_customer(full_name, email, phone_number, password):

    full_name = full_name.strip()
    email = email.strip().lower()
    phone_number = phone_number.strip()

    if not full_name or len(full_name) > 100:
        raise ValueError("Please enter a valid name.")

    if not email or "@" not in email or len(email) > 254:
        raise ValueError("Please enter a valid email.")

    # Validate phone number
    if not re.fullmatch(r"\+?[0-9()\s-]+", phone_number):
        raise ValueError("Please enter a valid phone number.")

    phone_number = normalize_phone_number(phone_number)

    if len(password) < 8 or len(password) > 128:
        raise ValueError(
            "Password must be between 8 and 128 characters."
        )

    password_hash = generate_password_hash(password)

    with get_connection() as conn:

        try:
            cursor = conn.execute("""
                INSERT INTO customers (
                    full_name,
                    email,
                    phone_number,
                    password_hash
                )
                VALUES (?, ?, ?, ?)
            """, (
                full_name,
                email,
                phone_number,
                password_hash
            ))

            return cursor.lastrowid

        except sqlite3.IntegrityError:
            raise ValueError(
                "An account with this email already exists."
            )

def authenticate_customer(email, password):

    email = email.strip().lower()

    with get_connection() as conn:

        customer = conn.execute("""
            SELECT * FROM customers
            WHERE email = ?
        """, (email,)).fetchone()

        if customer is None:
            return None

        if not check_password_hash(
            customer["password_hash"],
            password
        ):
            return None

        return customer


def get_customer(customer_id):

    with get_connection() as conn:

        return conn.execute("""
            SELECT
                id,
                full_name,
                email,
                phone_number,
                created_at,
                membership_tier,
                membership_expiry
            FROM customers
            WHERE id = ?
        """, (customer_id,)).fetchone()


def get_customer_reservations(customer_id):

    with get_connection() as conn:

        return conn.execute("""
            SELECT
                reservations.*,
                cars.make,
                cars.model,
                cars.category
            FROM reservations
            JOIN cars
                ON reservations.car_id = cars.id
            WHERE reservations.customer_id = ?
            ORDER BY reservations.id DESC
        """, (customer_id,)).fetchall()

# ----------------------------------
# EDIT CUSTOMER PROFILE
# ----------------------------------

def update_customer(customer_id, full_name, email, phone_number):

    full_name = full_name.strip()
    email = email.strip().lower()
    phone_number = phone_number.strip()

    # Validate full name
    if not full_name or len(full_name) > 100:
        raise ValueError("Please enter a valid name.")

    # Validate email
    if not email or "@" not in email or len(email) > 254:
        raise ValueError("Please enter a valid email.")

    # Validate phone number
    if len(phone_number) > 25 or not re.fullmatch(
        r"\+?[0-9() -]+", phone_number
    ):
        raise ValueError("Please enter a valid phone number.")

    digits = re.sub(r"\D", "", phone_number)

    if not 10 <= len(digits) <= 15:
        raise ValueError("Please enter a valid phone number.")

    with get_connection() as conn:

        try:

            conn.execute("""
                UPDATE customers
                SET full_name = ?,
                    email = ?,
                    phone_number = ?
                WHERE id = ?
            """, (
                full_name,
                email,
                phone_number,
                customer_id
            ))

        except sqlite3.IntegrityError:
            raise ValueError(
                "This email is already being used by another account."
            )

        
# ----------------------------------
# LOYALTY MEMBERSHIP FUNCTIONS
# ----------------------------------

def get_active_membership(customer):

    if customer is None:
        return "Standard"

    tier = customer["membership_tier"]
    expiry = customer["membership_expiry"]

    if tier not in MEMBERSHIP_PLANS:
        return "Standard"

    if tier == "Standard" or not expiry:
        return "Standard"

    if expiry <= date.today().isoformat():
        return "Standard"

    return tier


def simulate_membership_payment(
    customer_id, tier, outcome, payment_token
):

    if tier not in ("Silver", "Gold", "Platinum"):
        raise ValueError("Invalid membership plan.")

    if outcome not in ("Success", "Failed"):
        raise ValueError("Invalid payment outcome.")

    with get_connection() as conn:

        conn.execute("BEGIN IMMEDIATE")

        customer = conn.execute("""
            SELECT * FROM customers
            WHERE id = ?
        """, (customer_id,)).fetchone()

        if customer is None:
            raise ValueError("Customer account not found.")

        previous_payment = conn.execute("""
            SELECT * FROM membership_payments
            WHERE payment_token = ?
            AND customer_id = ?
        """, (
            payment_token,
            customer_id
        )).fetchone()

        if previous_payment:
            return previous_payment["id"]

        previous_tier = get_active_membership(customer)

        if previous_tier == tier:
            raise ValueError(
                "You already have this membership."
            )

        amount_cents = MEMBERSHIP_PLANS[tier]["price_cents"]

        cursor = conn.execute("""
            INSERT INTO membership_payments (
                customer_id,
                previous_tier,
                membership_tier,
                amount_cents,
                payment_token,
                outcome
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            customer_id,
            previous_tier,
            tier,
            amount_cents,
            payment_token,
            outcome
        ))

        if outcome == "Success":

            expiry = (
                date.today() + timedelta(days=30)
            ).isoformat()

            conn.execute("""
                UPDATE customers
                SET membership_tier = ?,
                    membership_expiry = ?
                WHERE id = ?
            """, (
                tier,
                expiry,
                customer_id
            ))

        return cursor.lastrowid



def get_membership_payment(payment_id, customer_id):

    with get_connection() as conn:

        return conn.execute("""
            SELECT * FROM membership_payments
            WHERE id = ?
            AND customer_id = ?
        """, (
            payment_id,
            customer_id
        )).fetchone()


def cancel_membership(customer_id):

    with get_connection() as conn:

        conn.execute("""
            UPDATE customers
            SET membership_tier = 'Standard',
                membership_expiry = NULL
            WHERE id = ?
        """, (customer_id,))


# ----------------------------------
# CUSTOMER LOYALTY SAVINGS
# ----------------------------------

def get_customer_savings(customer_id):

    today = date.today()

    month_start = today.replace(day=1).isoformat()

    year_start = today.replace(
        month=1,
        day=1
    ).isoformat()

    with get_connection() as conn:

        savings = conn.execute("""
            SELECT

                COALESCE(SUM(
                    CASE
                        WHEN payment_date >= ?
                        THEN discount_cents
                        ELSE 0
                    END
                ), 0) AS monthly_savings,

                COALESCE(SUM(
                    CASE
                        WHEN payment_date >= ?
                        THEN discount_cents
                        ELSE 0
                    END
                ), 0) AS yearly_savings,

                COALESCE(SUM(
                    discount_cents
                ), 0) AS lifetime_savings

            FROM (
                SELECT
                    reservations.id,
                    reservations.discount_cents,
                    DATE(MIN(
                        simulated_payments.created_at
                    ), 'localtime') AS payment_date

                FROM reservations

                JOIN simulated_payments
                    ON reservations.id =
                    simulated_payments.reservation_id

                WHERE reservations.customer_id = ?
                    AND reservations.status = 'Confirmed'
                    AND simulated_payments.outcome = 'Success'

                GROUP BY reservations.id
            ) AS paid_rentals

        """, (
            month_start,
            year_start,
            customer_id
        )).fetchone()

        return savings


# ----------------------------------
# RESERVATION CANCELLATION POLICY
# ----------------------------------

def calculate_cancellation(booking):

    if booking["status"] not in ("Pending", "Confirmed"):

        raise ValueError(
            "This reservation cannot be cancelled."
        )

    pickup_date = date.fromisoformat(
        booking["pickup_date"]
    )

    pickup_datetime = datetime.combine(
        pickup_date,
        PICKUP_TIME,
        tzinfo=RENTAL_TIMEZONE
    )

    now = datetime.now(RENTAL_TIMEZONE)

    hours_remaining = (
        pickup_datetime.timestamp() -
        now.timestamp()
    ) / 3600

    if hours_remaining <= 0:

        raise ValueError(
            "You cannot cancel after the pickup time."
        )

    tier = booking["membership_tier"]

    plan = MEMBERSHIP_PLANS.get(
        tier,
        MEMBERSHIP_PLANS["Standard"]
    )

    required_hours = plan["cancellation_hours"]

    # Calculate free cancellation deadline

    cancellation_deadline = None

    if required_hours is not None:

        cancellation_deadline = int(
            pickup_datetime.timestamp() -
            (required_hours * 3600)
        ) * 1000

    # Unpaid reservations can be cancelled for free

    if booking["status"] == "Pending":

        amount_paid = 0
        cancellation_fee = 0

    else:

        amount_paid = booking["total_cents"]

        if (
            required_hours is not None
            and hours_remaining >= required_hours
        ):

            cancellation_fee = 0

        else:

            cancellation_fee = min(
                CANCELLATION_FEE_CENTS,
                amount_paid
            )

    refund = amount_paid - cancellation_fee

    return {
        "membership_tier": tier,
        "hours_remaining": hours_remaining,
        "required_hours": required_hours,
        "amount_paid_cents": amount_paid,
        "cancellation_fee_cents": cancellation_fee,
        "refund_cents": refund,

        "cancellation_deadline": cancellation_deadline,

        "pickup_timestamp": int(
            pickup_datetime.timestamp() * 1000
        )
    }


def get_customer_booking(reservation_id, customer_id):

    with get_connection() as conn:

        return conn.execute("""
            SELECT
                reservations.*,
                cars.make,
                cars.model

            FROM reservations

            JOIN cars
                ON reservations.car_id = cars.id

            WHERE reservations.id = ?
                AND reservations.customer_id = ?

        """, (
            reservation_id,
            customer_id
        )).fetchone()
    

def cancel_reservation(
    reservation_id,
    customer_id,
    expected_fee,
    expected_refund
):

    conn = get_connection()

    try:

        conn.execute("BEGIN IMMEDIATE")

        booking = conn.execute("""
            SELECT * FROM reservations

            WHERE id = ?
                AND customer_id = ?

        """, (
            reservation_id,
            customer_id
        )).fetchone()

        if booking is None:

            raise ValueError(
                "Reservation not found."
            )

        cancellation = calculate_cancellation(
            booking
        )

        fee = cancellation[
            "cancellation_fee_cents"
        ]

        refund = cancellation["refund_cents"]

        # Check that the fee has not changed
        # since the confirmation page was opened

        if fee != expected_fee or refund != expected_refund:

            raise ValueError(
                "Cancellation terms have changed. "
                "Please review the updated amount."
            )

        conn.execute("""
            INSERT INTO cancellations (
                reservation_id,
                customer_id,
                membership_tier,
                amount_paid_cents,
                cancellation_fee_cents,
                refund_cents
            )

            VALUES (?, ?, ?, ?, ?, ?)

        """, (
            reservation_id,
            customer_id,
            cancellation["membership_tier"],
            cancellation["amount_paid_cents"],
            fee,
            refund
        ))

        conn.execute("""
            UPDATE reservations

            SET status = 'Cancelled'

            WHERE id = ?

        """, (reservation_id,))

        conn.commit()

        return cancellation

    except Exception:

        conn.rollback()
        raise

    finally:

        conn.close()