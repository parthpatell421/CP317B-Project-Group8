
from datetime import date
import secrets
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "driveflow.db"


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

        total_cents = (
            rental_days * car["daily_price_cents"]
        )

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
                access_token
            )
            VALUES (?, ?, ?, ?, ?, ?, 'Pending', ?)
        """, (
            car_id,
            customer_name,
            customer_email,
            pickup_date,
            return_date,
            total_cents,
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

