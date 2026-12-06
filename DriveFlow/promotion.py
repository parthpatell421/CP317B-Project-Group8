"""Welcome discount and personalized coupon eligibility."""

from collections import Counter

WELCOME_RENTAL_LIMIT = 3
WELCOME_DISCOUNT_PERCENT = 20
LOYALTY_RENTALS_PER_REWARD = 6


def welcome_savings(subtotal_cents):
    # Work in whole cents and round the savings to the nearest cent.
    return (subtotal_cents * WELCOME_DISCOUNT_PERCENT + 50) // 100


def welcome_rentals_remaining(conn, customer_email):
    # Only successful payments confirm a rental; pending and failed attempts do not count.
    confirmed_count = conn.execute("""
        SELECT COUNT(*)
        FROM reservations
        WHERE LOWER(TRIM(customer_email)) = LOWER(TRIM(?))
          AND status = 'Confirmed'
    """, (customer_email,)).fetchone()[0]

    # Welcome discounts have a use limit, with no calendar expiry.
    return max(0, WELCOME_RENTAL_LIMIT - confirmed_count)


def welcome_discount(conn, customer_email, subtotal_cents):
    if not welcome_rentals_remaining(conn, customer_email):
        return 0
    return welcome_savings(subtotal_cents)


def customer_coupons(conn, customer_email, category):
    """Return unused offers this customer can apply to this vehicle."""
    # Match this account to its paid rental history, ignoring email case and spaces.
    history = conn.execute("""
        SELECT cars.category, reservations.coupon_code
        FROM reservations JOIN cars ON cars.id = reservations.car_id
        WHERE LOWER(TRIM(customer_email)) = LOWER(TRIM(?))
          AND reservations.status = 'Confirmed'
    """, (customer_email,)).fetchall()

    # Personalized coupons start after the three welcome rentals.
    if len(history) < WELCOME_RENTAL_LIMIT:
        return []

    # Only confirmed coupon bookings consume rewards. Failed payments keep the coupon.
    used = Counter(booking["coupon_code"] for booking in history)
    # Earn a reward at 6, 12, 18, ... paid rentals and subtract rewards already redeemed.
    # Unused rewards carry over, and discounted rentals also count toward the next reward.
    loyalty_available = len(history) // LOYALTY_RENTALS_PER_REWARD - used["LOYALTY15"]
    # A usual-ride category must have at least two bookings and tie for the highest count.
    category_counts = Counter(booking["category"] for booking in history)
    candidates = [
        ("FAVORITE10", "Your usual ride", 10,
         f"You've booked {category} at least twice and it's one of your most rented categories.",
         category_counts[category] >= 2 and category_counts[category] == max(category_counts.values())),
    ]
    # The usual-ride coupon can be redeemed once per account email.
    offers = [
        {"code": code, "name": name, "percent": percent, "reason": reason}
        for code, name, percent, reason, eligible in candidates
        if eligible and code not in used
    ]

    # Offer the recurring loyalty coupon only when an earned reward remains.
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
