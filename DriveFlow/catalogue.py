"""Shared date, fleet search and presentation helpers."""
from datetime import date
from decimal import Decimal, InvalidOperation

CATEGORIES = ("All", "Sedan", "SUV", "Minivan")
SORTS = ("price", "price-desc", "rating")
VIEWS = ("grid", "list")


def rental_dates(pickup, returned):
    if not pickup and not returned:
        return None, None, None
    try:
        start, end = date.fromisoformat(pickup), date.fromisoformat(returned)
    except (ValueError, TypeError):
        raise ValueError("Choose both valid pickup and return dates.") from None
    days = (end - start).days
    if start < date.today() or not 1 <= days <= 365:
        raise ValueError("Choose dates starting today or later, with a rental of 1–365 days.")
    return start.isoformat(), end.isoformat(), days


def catalogue_options(args):
    values = {
        "pickup_date": args.get("pickup_date", ""), "return_date": args.get("return_date", ""),
        "category": args.get("category", "All"), "passengers": args.get("passengers", ""),
        "max_rate": args.get("max_rate", ""), "min_rating": args.get("min_rating", ""),
        "sort": args.get("sort", "price"), "view": args.get("view", ""),
    }
    start, end, days = rental_dates(values["pickup_date"], values["return_date"])
    if values["category"] not in CATEGORIES or values["sort"] not in SORTS:
        raise ValueError("Choose a supported category and sort order.")
    values["view"] = values["view"] if values["view"] in VIEWS else ("list" if days else "grid")
    try:
        passengers = int(values["passengers"]) if values["passengers"] else 0
        max_rate = Decimal(values["max_rate"]) if values["max_rate"] else None
        min_rating = Decimal(values["min_rating"]) if values["min_rating"] else None
        if not 0 <= passengers <= 30:
            raise ValueError
        if max_rate is not None and (
            not max_rate.is_finite() or not 0 <= max_rate <= 1_000_000
            or max_rate.as_tuple().exponent < -2
        ):
            raise ValueError
        if min_rating is not None and min_rating not in (Decimal("4"), Decimal("4.5")):
            raise ValueError
    except (ValueError, InvalidOperation):
        raise ValueError("Check your passenger, price or review filters.") from None
    return values, start, end, days, passengers, (
        int(max_rate * 100) if max_rate is not None else None
    ), min_rating


def filter_vehicles(vehicles, category, passengers, max_cents, min_rating, sort, days):
    result = [
        car for car in vehicles
        if (category == "All" or car["category"] == category)
        and car["seats"] >= passengers
        and (max_cents is None or car["daily_price_cents"] <= max_cents)
        and (min_rating is None or (car["review_count"] and car["rating_avg"] >= float(min_rating)))
        and (not days or (car["available"] and not car["date_conflict"]))
    ]
    if sort == "rating":
        result.sort(key=lambda c: (not c["review_count"], -(c["rating_avg"] or 0),
                                  -c["review_count"], c["daily_price_cents"], c["id"]))
    elif sort == "price-desc":
        result.sort(key=lambda c: (-c["daily_price_cents"], c["id"]))
    else:
        result.sort(key=lambda c: (c["daily_price_cents"], c["id"]))
    return result


def vehicle_image(car):
    """Only present known illustrative photos; never mislabel another model."""
    key = (car["make"].strip().lower(), car["model"].strip().lower())
    return {
        ("honda", "accord"): "honda-accord.jpg",
        ("mercedes-benz", "gle"): "mercedes-gle.jpg",
        ("audi", "a5"): "audi-a5.jpg", ("toyota", "corolla"): "toyota-corolla.jpg",("nissan", "versa"): "nissan-versa.jpg",
        ("porsche", "cayenne"): "porsche-cayenne.jpg",("kia", "seltos"): "kia-seltos.jpg",
        ("nissan", "rogue"): "nissan-rogue.jpg",("kia", "carnival"): "kia-carnival.jpg",
    }.get(key)
