
from datetime import date, datetime, time
from zoneinfo import ZoneInfo
import secrets
import sqlite3
import os
from pathlib import Path

from promotion import (
    checkout_offers,
    coupon_wallet,
    savings,
    calculate_best_discount
)

# Reservation cancellation settings

CANCELLATION_FEE_CENTS = 5000

PICKUP_TIME = time(9, 0)

RENTAL_TIMEZONE = ZoneInfo("America/Toronto")


BASE_DIR = Path(__file__).resolve().parent
DATABASE = Path(os.environ.get(
    "DRIVEFLOW_DATABASE_PATH",
    str(BASE_DIR / "driveflow.db")
))
DATABASE.parent.mkdir(parents=True, exist_ok=True)


def get_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def initialize_database():
    with get_connection() as conn:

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

        # Account schema; old reservations deliberately remain unassigned.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('customer', 'admin')),
                active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1))
                )
            """)

        # Customer phone number migration
        user_columns = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(users)"
            )
        }



        # Loyalty membership migrations

        if "membership_tier" not in user_columns:
            conn.execute("""
                ALTER TABLE users
                ADD COLUMN membership_tier TEXT
                NOT NULL DEFAULT 'Standard'
                CHECK(membership_tier IN (
                    'Standard', 'Silver', 'Gold', 'Platinum'
                ))
            """)

        if "membership_expiry" not in user_columns:
            conn.execute("""
                ALTER TABLE users
                ADD COLUMN membership_expiry TEXT
            """)

        # Membership payment history

        conn.execute("""
            CREATE TABLE IF NOT EXISTS membership_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                previous_tier TEXT NOT NULL,
                membership_tier TEXT NOT NULL,
                amount_cents INTEGER NOT NULL
                    CHECK(amount_cents >= 0),
                payment_token TEXT NOT NULL UNIQUE,
                outcome TEXT NOT NULL
                    CHECK(outcome IN ('Success', 'Failed')),
                membership_expiry TEXT,
                created_at TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (user_id)
                    REFERENCES users(id)
            )
        """)

        
        conn.execute("""
            CREATE TABLE IF NOT EXISTS staff_offers (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                percent INTEGER NOT NULL CHECK (percent BETWEEN 1 AND 100),
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
            )
        """)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(reservations)")}
        if "discount_cents" not in columns:
            conn.execute("ALTER TABLE reservations ADD COLUMN discount_cents INTEGER NOT NULL DEFAULT 0")
        if "coupon_code" not in columns:
            conn.execute("ALTER TABLE reservations ADD COLUMN coupon_code TEXT")

        # Loyalty reservation migrations

        if "membership_tier" not in columns:
            conn.execute("""
                ALTER TABLE reservations
                ADD COLUMN membership_tier TEXT
                NOT NULL DEFAULT 'Standard'
            """)

        if "membership_discount_percent" not in columns:
            conn.execute("""
                ALTER TABLE reservations
                ADD COLUMN membership_discount_percent INTEGER
                NOT NULL DEFAULT 0
            """)

        if "discount_source" not in columns:
            conn.execute("""
                ALTER TABLE reservations
                ADD COLUMN discount_source TEXT
                NOT NULL DEFAULT 'None'
            """)

            # Preserve existing historical discounts

            conn.execute("""
                UPDATE reservations
                SET discount_source = CASE
                    WHEN discount_cents = 0 THEN 'None'
                    WHEN coupon_code IS NOT NULL THEN 'Coupon'
                    ELSE 'Welcome'
                END
            """)
   
        if "user_id" not in columns:
            conn.execute("ALTER TABLE reservations ADD COLUMN user_id INTEGER REFERENCES users(id)")
        conn.execute("CREATE INDEX IF NOT EXISTS reservations_user_idx ON reservations(user_id)")
        if "hold_expires_at" not in columns:
            conn.execute("ALTER TABLE reservations ADD COLUMN hold_expires_at TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS reservations_dates_idx ON reservations(car_id, status, pickup_date, return_date)")

        # Reservation cancellation history

        conn.execute("""
            CREATE TABLE IF NOT EXISTS cancellations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,

                reservation_id INTEGER NOT NULL UNIQUE,

                user_id INTEGER NOT NULL,

                membership_tier TEXT NOT NULL,

                amount_paid_cents INTEGER NOT NULL
                    CHECK(amount_paid_cents >= 0),

                cancellation_fee_cents INTEGER NOT NULL
                    CHECK(cancellation_fee_cents >= 0),

                refund_cents INTEGER NOT NULL
                    CHECK(refund_cents >= 0),

                cancelled_at TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (reservation_id)
                    REFERENCES reservations(id),

                FOREIGN KEY (user_id)
                    REFERENCES users(id)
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

        # Add the Toronto comparison fleet once, even for an existing demo database.
        conn.execute("CREATE TABLE IF NOT EXISTS fleet_seed_history (name TEXT PRIMARY KEY)")
        if conn.execute(
            "INSERT OR IGNORE INTO fleet_seed_history (name) VALUES (?)",
            ("toronto-comparison-fleet",),
        ).rowcount:
            # Names follow DiscoverCars listings. Rates are editable DriveFlow demo prices.
            comparison_cars = [
                ("Toyota", "Corolla", "Sedan", 5, 7900),
                ("Nissan", "Versa", "Sedan", 5, 6900),
                ("Kia", "Seltos", "SUV", 5, 8900),
                ("Nissan", "Rogue", "SUV", 5, 9900),
                ("Kia", "Carnival", "Minivan", 7, 12900),
            ]
            for make, model, category, seats, rate in comparison_cars:
                conn.execute("""
                    INSERT INTO cars (make, model, category, seats, daily_price_cents)
                    SELECT ?, ?, ?, ?, ?
                    WHERE NOT EXISTS (
                        SELECT 1 FROM cars
                        WHERE trim(make) = ? COLLATE NOCASE AND trim(model) = ? COLLATE NOCASE
                    )
                """, (make, model, category, seats, rate, make, model))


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
    user_id,
    pickup_date,
    return_date
):
    # Convert date strings into Python dates
    start = date.fromisoformat(pickup_date)
    end = date.fromisoformat(return_date)

    # Check rental dates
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

    pickup_date = start.isoformat()
    return_date = end.isoformat()

    conn = get_connection()

    try:
        # Reserve SQLite's write lock before checking
        conn.execute("BEGIN IMMEDIATE")
        expire_pending(conn)
        user = conn.execute("""
            SELECT name, email, role,
                   membership_tier,
                   membership_expiry
            FROM users
            WHERE id = ?
                AND role = 'customer'
                AND active = 1
        """, (user_id,)).fetchone()
        if user is None:
            raise ValueError("A customer account is required.")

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

        base_cents = (
            rental_days * car["daily_price_cents"]
        )

        # Import locally to avoid circular imports

        from loyalty import (
            MEMBERSHIP_PLANS,
            get_active_membership
        )

        membership_tier = get_active_membership(user)

        membership_percent = MEMBERSHIP_PLANS[
            membership_tier
        ]["discount"]

        wallet = coupon_wallet(conn, user_id)

        pricing = calculate_best_discount(
            base_cents,
            membership_percent,
            wallet,
            car["category"]
        )

        discount = pricing["discount_cents"]

        total_cents = base_cents - discount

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
                access_token,
                user_id,
                hold_expires_at,
                membership_tier,
                membership_discount_percent,
                discount_source,
                coupon_code
            )
            VALUES (
                ?, ?, ?, ?, ?, ?, ?,
                'Pending', ?, ?,
                datetime('now', '+30 minutes'),
                ?, ?, ?, ?
            )
        """, (
            car_id,
            user["name"],
            user["email"],
            pickup_date,
            return_date,
            total_cents,
            discount,
            token,
            user_id,
            membership_tier,
            membership_percent,
            pricing["discount_source"],
            pricing["coupon_code"]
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
        expire_pending(conn)
        return conn.execute("""
            SELECT
                reservations.*,
                cars.make,
                cars.model, cars.category, cars.seats
            FROM reservations
            JOIN cars
                ON reservations.car_id = cars.id
            WHERE reservations.access_token = ?
        """, (token,)).fetchone()


def get_all_reservations():
    with get_connection() as conn:
        expire_pending(conn)
        return conn.execute("""
            SELECT
                reservations.*,
                cars.make,
                cars.model, cars.category, cars.seats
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

def wallet_for(user_id):
    with get_connection() as conn:
        return coupon_wallet(conn, user_id)


def update_quote(
    conn,
    reservation,
    code,
    strict=False
):

    # Recover the original saved rental price

    base = (
        reservation["total_cents"]
        + reservation["discount_cents"]
    )

    wallet = coupon_wallet(
        conn,
        reservation["user_id"]
    )

    category = conn.execute("""
        SELECT category
        FROM cars
        WHERE id = ?
    """, (
        reservation["car_id"],
    )).fetchone()[0]

    offers = checkout_offers(wallet, category)

    if code and code not in offers and strict:

        raise ValueError(
            "That coupon is no longer available "
            "for this rental."
        )

    # Use the membership percentage saved at booking

    membership_percent = reservation[
        "membership_discount_percent"
    ]

    pricing = calculate_best_discount(
        base,
        membership_percent,
        wallet,
        category,
        code
    )

    discount = pricing["discount_cents"]

    total = base - discount

    conn.execute("""
        UPDATE reservations
        SET total_cents = ?,
            discount_cents = ?,
            coupon_code = ?,
            discount_source = ?
        WHERE id = ?
    """, (
        total,
        discount,
        pricing["coupon_code"],
        pricing["discount_source"],
        reservation["id"]
    ))

    return total


def apply_coupon(token, user_id, code):
    # Lock the pending booking while validating the coupon and updating the price.
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        expire_pending(conn)
        row = conn.execute("""
            SELECT * FROM reservations WHERE access_token = ? AND user_id = ? AND status = 'Pending'
        """, (token, user_id)).fetchone()
        if row is None:
            raise ValueError("This rental is no longer pending.")
        update_quote(conn, row, code, strict=True)


def simulate_payment(token, outcome, reviewed_total=None):
    if outcome not in ("Success", "Failed"):
        raise ValueError("Invalid simulation outcome.")

    conn = get_connection()

    try:
        # Lock writes during the status update.
        conn.execute("BEGIN IMMEDIATE")
        expire_pending(conn)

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
        # Recheck under the same write lock so a reward cannot be redeemed twice.
        amount_cents = update_quote(conn, reservation, reservation["coupon_code"])
        expected = str(reservation["total_cents"]) if reviewed_total is None else reviewed_total
        if expected != str(amount_cents):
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


def expire_pending(conn):
    """Expire new, timed-out holds; historical untimed records are preserved."""
    conn.execute("""
        UPDATE reservations SET status = 'Expired'
        WHERE status = 'Pending' AND hold_expires_at IS NOT NULL
        AND hold_expires_at <= CURRENT_TIMESTAMP
    """)


def release_pending(token, user_id):
    with get_connection() as conn:
        expire_pending(conn)
        result = conn.execute("""
            UPDATE reservations SET status = 'Cancelled'
            WHERE access_token = ? AND user_id = ? AND status = 'Pending'
        """, (token, user_id))
        return result.rowcount == 1


def get_catalogue_vehicles(start=None, end=None):
    """Review aggregates and conflict status, without exposing customer data."""
    with get_connection() as conn:
        expire_pending(conn)
        return conn.execute("""
            SELECT cars.*, COALESCE(rr.review_count, 0) AS review_count,
                   rr.rating_avg, EXISTS (
                       SELECT 1 FROM reservations r
                       WHERE r.car_id = cars.id AND r.status IN ('Pending', 'Confirmed')
                       AND r.pickup_date < ? AND r.return_date > ?
                   ) AS date_conflict
            FROM cars LEFT JOIN (
                SELECT car_id, COUNT(*) AS review_count, AVG(rating) AS rating_avg
                FROM reviews GROUP BY car_id
            ) rr ON rr.car_id = cars.id
            ORDER BY cars.id
        """, (end, start)).fetchall()


def list_staff_offers():
    with get_connection() as conn:
        return conn.execute("SELECT * FROM staff_offers ORDER BY id DESC").fetchall()


def create_staff_offer(name, percent):
    with get_connection() as conn:
        conn.execute("INSERT INTO staff_offers (name, percent) VALUES (?, ?)", (name, percent))


def set_staff_offer_active(offer_id, active):
    with get_connection() as conn:
        return conn.execute("UPDATE staff_offers SET active = ? WHERE id = ?", (active, offer_id)).rowcount == 1


def apply_rate_import(changes):
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        # If a rate changed since the preview, roll back the whole batch.
        for change in changes:
            updated = conn.execute("""
                UPDATE cars SET daily_price_cents = ?
                WHERE id = ? AND daily_price_cents = ?
            """, (change["new"], change["id"], change["old"]))
            if updated.rowcount != 1:
                raise ValueError("Vehicle rates changed after the preview. Preview the prices again.")

# ----------------------------------
# CUSTOMER SAVINGS DASHBOARD
# ----------------------------------

def get_customer_savings(user_id):

    with get_connection() as conn:

        result = conn.execute("""
            WITH paid_reservations AS (

                SELECT
                    r.id,
                    r.discount_cents,
                    r.discount_source,
                    DATE(
                        MIN(p.created_at),
                        'localtime'
                    ) AS payment_date

                FROM reservations r

                JOIN simulated_payments p
                    ON p.reservation_id = r.id

                WHERE r.user_id = ?
                    AND r.status = 'Confirmed'
                    AND p.outcome = 'Success'

                GROUP BY r.id

            )

            SELECT

                COALESCE(SUM(
                    CASE
                        WHEN strftime('%Y-%m', payment_date)
                            = strftime('%Y-%m', 'now', 'localtime')
                        THEN discount_cents
                        ELSE 0
                    END
                ), 0) AS monthly_savings,

                COALESCE(SUM(
                    CASE
                        WHEN strftime('%Y', payment_date)
                            = strftime('%Y', 'now', 'localtime')
                        THEN discount_cents
                        ELSE 0
                    END
                ), 0) AS yearly_savings,

                COALESCE(
                    SUM(discount_cents), 0
                ) AS lifetime_savings,

                COALESCE(SUM(
                    CASE
                        WHEN discount_source = 'Membership'
                        THEN discount_cents
                        ELSE 0
                    END
                ), 0) AS membership_savings,

                COALESCE(SUM(
                    CASE
                        WHEN discount_source IN ('Welcome', 'Coupon')
                        THEN discount_cents
                        ELSE 0
                    END
                ), 0) AS promotional_savings,

                COUNT(
                    CASE
                        WHEN discount_cents > 0
                        THEN 1
                    END
                ) AS discounted_rentals

            FROM paid_reservations

        """, (user_id,)).fetchone()

        return dict(result)


# ----------------------------------
# RESERVATION CANCELLATION CALCULATOR
# ----------------------------------

def calculate_cancellation(booking):

    from loyalty import MEMBERSHIP_PLANS

    if booking["status"] not in (
        "Pending", "Confirmed"
    ):

        raise ValueError(
            "This reservation cannot be cancelled."
        )

    now = datetime.now(RENTAL_TIMEZONE)

    pickup_datetime = datetime.combine(
        date.fromisoformat(booking["pickup_date"]),
        PICKUP_TIME,
        tzinfo=RENTAL_TIMEZONE
    )

    seconds_remaining = (
        pickup_datetime.timestamp()
        - now.timestamp()
    )

    hours_remaining = seconds_remaining / 3600

    if hours_remaining <= 0:

        raise ValueError(
            "The scheduled pickup time has passed."
        )

    # Existing pending reservations have a 30-minute hold

    if (
        booking["status"] == "Pending"
        and booking["hold_expires_at"]
    ):

        hold_expiry = datetime.fromisoformat(
            booking["hold_expires_at"] + "+00:00"
        )

        if hold_expiry.timestamp() <= now.timestamp():

            raise ValueError(
                "This reservation hold has expired."
            )

    # Retrieve membership recorded at booking

    tier = booking["membership_tier"]

    if tier not in MEMBERSHIP_PLANS:

        tier = "Standard"

    required_hours = MEMBERSHIP_PLANS[
        tier
    ]["cancellation_hours"]

    cancellation_deadline = None

    if required_hours is not None:

        cancellation_deadline = int(
            (
                pickup_datetime.timestamp()
                - required_hours * 3600
            ) * 1000
        )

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
        "required_hours": required_hours,
        "hours_remaining": hours_remaining,
        "amount_paid_cents": amount_paid,
        "cancellation_fee_cents": cancellation_fee,
        "refund_cents": refund,
        "cancellation_deadline": cancellation_deadline,
        "pickup_timestamp": int(
            pickup_datetime.timestamp() * 1000
        )
    }


# ----------------------------------
# PROCESS RESERVATION CANCELLATION
# ----------------------------------

def cancel_reservation(
    reservation_id,
    user_id,
    expected_fee,
    expected_refund
):

    conn = get_connection()

    try:

        conn.execute("BEGIN IMMEDIATE")

        expire_pending(conn)

        booking = conn.execute("""
            SELECT *
            FROM reservations
            WHERE id = ?
                AND user_id = ?
        """, (
            reservation_id,
            user_id
        )).fetchone()

        if booking is None:

            raise ValueError(
                "Reservation not found."
            )

        details = calculate_cancellation(booking)

        # Ensure the customer reviewed the current fee

        if (
            details["cancellation_fee_cents"]
                != expected_fee

            or details["refund_cents"]
                != expected_refund
        ):

            raise ValueError(
                "Your cancellation amount has changed. "
                "Please review the updated amount."
            )

        # Verify confirmed reservations have a payment

        if booking["status"] == "Confirmed":

            payment = conn.execute("""
                SELECT amount_cents
                FROM simulated_payments
                WHERE reservation_id = ?
                    AND outcome = 'Success'
                ORDER BY id DESC
                LIMIT 1
            """, (reservation_id,)).fetchone()

            if (
                payment is None
                or payment["amount_cents"]
                    != details["amount_paid_cents"]
            ):

                raise ValueError(
                    "The original payment could not be verified."
                )

        # Record cancellation and simulated refund

        conn.execute("""
            INSERT INTO cancellations (
                reservation_id,
                user_id,
                membership_tier,
                amount_paid_cents,
                cancellation_fee_cents,
                refund_cents
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            reservation_id,
            user_id,
            details["membership_tier"],
            details["amount_paid_cents"],
            details["cancellation_fee_cents"],
            details["refund_cents"]
        ))

        cursor = conn.execute("""
            UPDATE reservations
            SET status = 'Cancelled'
            WHERE id = ?
                AND user_id = ?
                AND status IN ('Pending', 'Confirmed')
        """, (
            reservation_id,
            user_id
        ))

        if cursor.rowcount != 1:

            raise ValueError(
                "This reservation could not be cancelled."
            )

        conn.commit()

        return details

    except Exception:

        conn.rollback()

        raise

    finally:

        conn.close()



# ----------------------------------
# RETRIEVE CANCELLATION DETAILS
# ----------------------------------

def get_cancellation(reservation_id):

    with get_connection() as conn:

        return conn.execute("""
            SELECT *
            FROM cancellations
            WHERE reservation_id = ?
        """, (reservation_id,)).fetchone()