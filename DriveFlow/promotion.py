"""Rental offers based on confirmed bookings for the signed-in account."""
from collections import Counter


def savings(cents, percent):
    return (cents * percent + 50) // 100


def coupon_wallet(conn, user_id):
    # Pending, expired and failed rentals do not earn or redeem a coupon.
    history = conn.execute("""
        SELECT cars.category, reservations.coupon_code
        FROM reservations JOIN cars ON cars.id = reservations.car_id
        WHERE user_id = ? AND status = 'Confirmed'
    """, (user_id,)).fetchall()
    paid = len(history)
    used = Counter(row["coupon_code"] for row in history)
    categories = Counter(row["category"] for row in history)
    peak = max(categories.values(), default=0)
    # Show active staff offers that this customer has not previously redeemed.
    staff_offers = []
    for row in conn.execute("SELECT id, name, percent FROM staff_offers WHERE active = 1 ORDER BY id DESC"):
        code = f"STAFF_{row['id']}"
        if not used[code]:
            staff_offers.append({"code": code, "name": row["name"], "percent": row["percent"]})
    return {
        "staff_offers": staff_offers,
        "welcome": max(0, 1 - paid),
        "usual": sorted(
            category for category, count in categories.items()
            if count == peak and count >= 2 and paid >= 3 and not used["FAVORITE10"]
        ),
        "loyalty": max(0, paid // 6 - used["LOYALTY15"]),
        "next_reward": 6 - paid % 6,
    }


def checkout_offers(wallet, category):
    # The automatic welcome discount takes priority and cannot stack with coupons.
    if wallet["welcome"]:
        return {}
    offers = {}
    if category in wallet["usual"]:
        offers["FAVORITE10"] = ("Your usual ride", 10)
    if wallet["loyalty"]:
        offers["LOYALTY15"] = ("Frequent renter", 15)
    for offer in wallet["staff_offers"]:
        offers[offer["code"]] = (offer["name"], offer["percent"])
    return offers
