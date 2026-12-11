
import re
from datetime import date, timedelta

from flask import Blueprint, g, render_template, request
from promotion import automatic_discount
from loyalty import get_active_membership, MEMBERSHIP_PLANS

import database

smartmatch = Blueprint("smartmatch", __name__)
CATEGORIES = ("Any", "Sedan", "SUV", "Minivan")
# Weights: price, preferred category, available seating.
PRIORITIES = {
    "balanced": (45, 35, 20),
    "savings": (70, 20, 10),
    "space": (25, 20, 55),
}


def validate_search(values):
    try:
        start = date.fromisoformat(values["pickup_date"])
        end = date.fromisoformat(values["return_date"])
        passengers = int(values["passengers"])
    except (ValueError, TypeError):
        raise ValueError("Enter valid dates and a passenger count.") from None
    days = (end - start).days
    if start < date.today() or not 1 <= days <= 365:
        raise ValueError("Choose a future or current pickup and a rental of 1–365 days.")
    if not 1 <= passengers <= 30:
        raise ValueError("Passenger count must be between 1 and 30.")
    budget_text = values["budget"].strip()
    if not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", budget_text):
        raise ValueError("Enter a total CAD budget with up to two decimal places.")
    dollars, _, cents = budget_text.partition(".")
    budget = int(dollars) * 100 + int(cents.ljust(2, "0"))
    if not 1 <= budget <= 100_000_000:
        raise ValueError("Budget must be between $0.01 and $1,000,000.")
    if values["category"] not in CATEGORIES or values["priority"] not in PRIORITIES:
        raise ValueError("Select a valid category and priority.")
    return start, end, days, passengers, budget


def rank_vehicles(vehicles, days, passengers, budget, category, priority, wallet=None, membership_percent=0):
    rejected = {"unavailable": 0, "capacity": 0, "budget": 0}
    matches = []
    for car in vehicles:
        base = days * car["daily_price_cents"]
        discount = automatic_discount(base, wallet, membership_percent)
        total = base - discount
        if not car["available"] or car["date_conflict"]:
            rejected["unavailable"] += 1
        elif car["seats"] < passengers:
            rejected["capacity"] += 1
        elif total > budget:
            rejected["budget"] += 1
        else:
            matches.append({"car": car, "total": total, "base": base, "discount": discount, "remaining": budget - total})
    if not matches:
        return matches, rejected

    price_weight, category_weight, room_weight = PRIORITIES[priority]
    cheapest = min(m["total"] for m in matches)
    roomiest = max(m["car"]["seats"] for m in matches)
    for match in matches:
        car = match["car"]
        price = match["total"]
        # Relative to the cheapest eligible car, a free rental earns full points.
        price_points = price_weight if price == 0 else price_weight * cheapest // price
        category_points = category_weight if category in ("Any", car["category"]) else 0
        room_points = room_weight * car["seats"] // roomiest
        match.update(
            score=price_points + category_points + room_points,
            price_points=price_points, category_points=category_points,
            room_points=room_points, category_match=category in ("Any", car["category"]),
        )
    matches.sort(key=lambda m: (-m["score"], m["total"], m["car"]["id"]))
    return matches, rejected


@smartmatch.get("/smartmatch")
def search():
    tomorrow = date.today() + timedelta(days=1)
    defaults = {
        "pickup_date": tomorrow.isoformat(),
        "return_date": (tomorrow + timedelta(days=2)).isoformat(),
        "passengers": "2", "budget": "1500",
        "category": "Any", "priority": "balanced",
    }
    values = {key: request.args.get(key, default) for key, default in defaults.items()}
    context = dict(values=values, categories=CATEGORIES, priorities=PRIORITIES,
                   today=date.today().isoformat(),
                   detailed=request.args.get("view") == "details")
    if not request.args or request.args.get("prefill") == "1":
        return render_template("smartmatch.html", **context)
    try:
        start, end, days, passengers, budget = validate_search(values)
    except ValueError as error:
        return render_template("smartmatch.html", error=str(error), **context), 400

    vehicles = database.get_catalogue_vehicles(start.isoformat(), end.isoformat())
    user = g.get("user")
    wallet = database.wallet_for(user["id"]) if user and user["role"] == "customer" else None
    matches, rejected = rank_vehicles(
        vehicles, days, passengers, budget, values["category"], values["priority"], wallet,
        MEMBERSHIP_PLANS[get_active_membership(user)]["discount"]
    )
    return render_template("smartmatch.html", **context, searched=True, days=days,
                           matches=matches, rejected=rejected, screened=len(vehicles),
                           start=start.isoformat(), end=end.isoformat())
