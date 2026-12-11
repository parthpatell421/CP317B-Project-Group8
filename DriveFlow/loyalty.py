"""DriveFlow loyalty memberships and benefits."""

from datetime import date

from flask import Blueprint, g, render_template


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