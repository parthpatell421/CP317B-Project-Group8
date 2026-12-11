"""DriveFlow loyalty memberships and benefits."""
import secrets

from datetime import date, timedelta

from flask import (
    Blueprint,
    g,
    render_template,
    request,
    redirect,
    url_for,
    session,
    abort
)

import database


loyalty = Blueprint("loyalty", __name__)


# ----------------------------------
# MEMBERSHIP CONFIGURATION
# ----------------------------------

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


# ----------------------------------
# ACTIVE MEMBERSHIP
# ----------------------------------

def get_active_membership(user):

    if user is None:
        return "Standard"

    if user["role"] != "customer":
        return "Standard"

    tier = user["membership_tier"]

    expiry = user["membership_expiry"]

    if tier not in MEMBERSHIP_PLANS:
        return "Standard"

    if tier == "Standard" or not expiry:
        return "Standard"

    try:

        expiry_date = date.fromisoformat(expiry)

    except (ValueError, TypeError):

        return "Standard"

    if expiry_date <= date.today():
        return "Standard"

    return tier


# ----------------------------------
# MEMBERSHIP CONTEXT
# ----------------------------------

@loyalty.app_context_processor
def membership_context():

    tier = get_active_membership(g.get("user"))

    return {
        "membership_plans": MEMBERSHIP_PLANS,
        "active_membership": tier,
        "membership_discount":
            MEMBERSHIP_PLANS[tier]["discount"]
    }


# ----------------------------------
# LOYALTY PAGE
# ----------------------------------

@loyalty.get("/loyalty")
def plans():

    return render_template("loyalty.html")


# ----------------------------------
# SIMULATED MEMBERSHIP PAYMENT
# ----------------------------------

def simulate_membership_payment(
    user_id,
    tier,
    outcome,
    payment_token
):

    if tier not in MEMBERSHIP_PLANS or tier == "Standard":
        raise ValueError("Invalid membership plan.")

    if outcome not in ("Success", "Failed"):
        raise ValueError("Invalid payment outcome.")

    conn = database.get_connection()

    try:

        conn.execute("BEGIN IMMEDIATE")

        # Retrieve the authenticated customer

        user = conn.execute("""
            SELECT * FROM users
            WHERE id = ?
                AND role = 'customer'
                AND active = 1
        """, (user_id,)).fetchone()

        if user is None:
            raise ValueError("Customer account not found.")

        # Prevent duplicate payment processing

        existing_payment = conn.execute("""
            SELECT id, user_id, membership_tier
            FROM membership_payments
            WHERE payment_token = ?
        """, (payment_token,)).fetchone()

        if existing_payment:

            if (
                existing_payment["user_id"] != user_id
                or existing_payment["membership_tier"] != tier
            ):
                raise ValueError("Invalid payment token.")

            conn.commit()

            return existing_payment["id"]

        previous_tier = get_active_membership(user)

        if previous_tier == tier:

            raise ValueError(
                "You already have this membership."
            )

        amount_cents = MEMBERSHIP_PLANS[tier]["price_cents"]

        expiry = None

        if outcome == "Success":

            expiry = (
                date.today() + timedelta(days=30)
            ).isoformat()

        # Record the payment

        cursor = conn.execute("""
            INSERT INTO membership_payments (
                user_id,
                previous_tier,
                membership_tier,
                amount_cents,
                payment_token,
                outcome,
                membership_expiry
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            user_id,
            previous_tier,
            tier,
            amount_cents,
            payment_token,
            outcome,
            expiry
        ))

        payment_id = cursor.lastrowid

        # Activate only after successful payment

        if outcome == "Success":

            conn.execute("""
                UPDATE users
                SET membership_tier = ?,
                    membership_expiry = ?
                WHERE id = ?
            """, (
                tier,
                expiry,
                user_id
            ))

        conn.commit()

        return payment_id

    except Exception:

        conn.rollback()

        raise

    finally:

        conn.close()

# ----------------------------------
# MEMBERSHIP CHECKOUT PAGE
# ----------------------------------

@loyalty.get("/membership-checkout/<tier>")
def checkout(tier):

    if tier not in MEMBERSHIP_PLANS or tier == "Standard":
        abort(404)

    current_tier = get_active_membership(g.user)

    if current_tier == tier:

        return redirect(url_for("loyalty.plans"))

    payment_token = secrets.token_urlsafe(32)

    session["membership_checkout"] = {
        "user_id": g.user["id"],
        "tier": tier,
        "token": payment_token
    }

    return render_template(
        "membership_checkout.html",
        tier=tier,
        plan=MEMBERSHIP_PLANS[tier],
        current_tier=current_tier,
        payment_token=payment_token
    )


# ----------------------------------
# SUBMIT MEMBERSHIP PAYMENT
# ----------------------------------

@loyalty.post("/membership-checkout/<tier>/submit")
def submit_payment(tier):

    checkout_data = session.get(
        "membership_checkout", {}
    )

    submitted_token = request.form.get(
        "payment_token", ""
    )

    expected_token = checkout_data.get("token", "")

    if (
        checkout_data.get("user_id") != g.user["id"]
        or checkout_data.get("tier") != tier
        or not expected_token
        or not secrets.compare_digest(
            expected_token,
            submitted_token
        )
    ):

        abort(
            400,
            "Invalid membership checkout. Please try again."
        )

    outcome = request.form.get("outcome", "")

    try:

        payment_id = simulate_membership_payment(
            g.user["id"],
            tier,
            outcome,
            submitted_token
        )

    except ValueError as error:

        abort(400, str(error))

    session.pop("membership_checkout", None)

    return redirect(
        url_for(
            "loyalty.payment_result",
            payment_id=payment_id
        )
    )


# ----------------------------------
# MEMBERSHIP PAYMENT RESULT
# ----------------------------------

@loyalty.get("/membership-payment-result/<int:payment_id>")
def payment_result(payment_id):

    conn = database.get_connection()

    try:

        payment = conn.execute("""
            SELECT *
            FROM membership_payments
            WHERE id = ?
                AND user_id = ?
        """, (
            payment_id,
            g.user["id"]
        )).fetchone()

    finally:

        conn.close()

    if payment is None:
        abort(404)

    return render_template(
        "membership_payment_result.html",
        payment=payment
    )


# ----------------------------------
# CANCEL MEMBERSHIP
# ----------------------------------

@loyalty.post("/membership/cancel")
def cancel_membership():

    conn = database.get_connection()

    try:

        conn.execute("BEGIN IMMEDIATE")

        conn.execute("""
            UPDATE users
            SET membership_tier = 'Standard',
                membership_expiry = NULL
            WHERE id = ?
                AND role = 'customer'
                AND active = 1
        """, (g.user["id"],))

        conn.commit()

    except Exception:

        conn.rollback()

        raise

    finally:

        conn.close()

    session.pop("membership_checkout", None)

    return redirect(url_for("loyalty.plans"))