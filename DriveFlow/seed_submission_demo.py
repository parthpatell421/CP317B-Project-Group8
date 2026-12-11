"""Create a fresh SQLite database with fictional grading scenarios."""
import argparse
from datetime import date, timedelta
import os
from pathlib import Path
import secrets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Path to a new SQLite file")
    args = parser.parse_args()
    target = args.database.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        target.touch(exist_ok=False)
    except FileExistsError:
        parser.error(f"Choose a new database path. File already exists: {target}")

    os.environ["DRIVEFLOW_DATABASE_PATH"] = str(target)
    from app import app
    from auth import create_user, find_user
    import database as db
    import operations

    accounts = [
        ("Demo Admin", "admin", "admin"),
        ("New Customer", "new-customer", "customer"),
        ("Upcoming Rental", "upcoming", "customer"),
        ("Rental History", "history", "customer"),
        ("Delivery Request", "delivery", "customer"),
    ]
    credentials = []
    today = date.today()
    with app.app_context():
        for name, alias, role in accounts:
            email = f"{alias}@driveflow.example"
            password = secrets.token_urlsafe(18)
            create_user(name, email, password, role=role)
            credentials.append((name, email, password))
        ids = {alias: find_user(f"{alias}@driveflow.example")["id"]
               for _, alias, _ in accounts}
        cars = [car["id"] for car in db.get_all_cars() if car["available"]]

        def booking(car, alias, start, end):
            booking_id, token = db.create_reservation(
                car, ids[alias],
                (today + timedelta(days=start)).isoformat(),
                (today + timedelta(days=end)).isoformat(),
            )
            db.simulate_payment(token, "Success")
            return booking_id

        booking(cars[0], "upcoming", 7, 9)
        completed = booking(cars[1], "history", 0, 2)
        for action in ("pickup", "return", "complete"):
            operations.staff_action(completed, ids["admin"], action)
        operations.review(completed, ids["history"], 5, "Fictional demo review.")
        delivery = booking(cars[2], "delivery", 10, 12)
        operations.request_delivery(delivery, ids["delivery"], "100 Example Avenue, Toronto")
        operations.add_block(
            cars[3], ids["admin"],
            (today + timedelta(days=14)).isoformat(),
            (today + timedelta(days=16)).isoformat(),
            "Maintenance", "Fictional service block",
        )
        db.create_staff_offer("Demo Weekend Offer", 10)
        with db.get_connection() as conn:
            assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert not conn.execute("PRAGMA foreign_key_check").fetchall()

    print("DriveFlow — private credentials for the accompanying local demo database only")
    for name, email, password in credentials:
        print(f"{name}\nEmail: {email}\nPassword: {password}\n")


if __name__ == "__main__":
    main()
