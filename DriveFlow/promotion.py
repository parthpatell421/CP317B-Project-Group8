"""Welcome discount and personalized coupon eligibility."""

from collections import Counter

WELCOME_RENTAL_LIMIT = 3
WELCOME_DISCOUNT_PERCENT = 20
LOYALTY_RENTALS_PER_REWARD = 6


def welcome_savings(subtotal_cents):
    return (subtotal_cents * WELCOME_DISCOUNT_PERCENT + 50) // 100


def welcome_rentals_remaining(conn, customer_email):
    confirmed_count = conn.execute("""
        SELECT COUNT(*)
        FROM reservations
        WHERE LOWER(TRIM(customer_email)) = LOWER(TRIM(?))
          AND status = 'Confirmed'
    """, (customer_email,)).fetchone()[0]

    return max(0, WELCOME_RENTAL_LIMIT - confirmed_count)


def welcome_discount(conn, customer_email, subtotal_cents):
    if not welcome_rentals_remaining(conn, customer_email):
        return 0
    return welcome_savings(subtotal_cents)


def customer_coupons(conn, customer_email, category):
    """Return unused offers this customer can apply to this vehicle."""
    history = conn.execute("""
        SELECT cars.category, reservations.coupon_code,
               EXISTS (
                   SELECT 1 FROM simulated_payments AS payment
                   WHERE payment.reservation_id = reservations.id
                     AND payment.outcome = 'Success'
               ) AS has_payment,
               EXISTS (
                   SELECT 1 FROM simulated_payments AS payment
                   WHERE payment.reservation_id = reservations.id
                     AND payment.outcome = 'Success'
                     AND payment.created_at > datetime('now', '-60 days')
               ) AS recent_payment
        FROM reservations JOIN cars ON cars.id = reservations.car_id
        WHERE LOWER(TRIM(customer_email)) = LOWER(TRIM(?))
          AND reservations.status = 'Confirmed'
    """, (customer_email,)).fetchall()

    if len(history) < WELCOME_RENTAL_LIMIT:
        return []

    used = Counter(booking["coupon_code"] for booking in history)
    loyalty_available = len(history) // LOYALTY_RENTALS_PER_REWARD - used["LOYALTY15"]
    category_counts = Counter(booking["category"] for booking in history)
    candidates = [
        ("FAVORITE10", "Your usual ride", 10,
         f"You've booked {category} at least twice and it's one of your most rented categories.",
         category_counts[category] >= 2 and category_counts[category] == max(category_counts.values())),
        ("WELCOME_BACK10", "Welcome back", 10,
         "Enjoy a discount on your next trip after 60 days away.",
         any(b["has_payment"] for b in history) and not any(b["recent_payment"] for b in history)),
    ]
    offers = [
        {"code": code, "name": name, "percent": percent, "reason": reason}
        for code, name, percent, reason, eligible in candidates
        if eligible and code not in used
    ]

    if loyalty_available > 0:
        noun = "reward" if loyalty_available == 1 else "rewards"
        offers.append({
            "code": "LOYALTY15",
            "name": "Frequent renter reward",
            "percent": 15,
            "reason": f"Earn one reward every {LOYALTY_RENTALS_PER_REWARD} paid rentals. "
                      f"You have {loyalty_available} {noun} available.",
        })
    return offers
