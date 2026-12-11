"""Read published CAD daily rates from an explicitly configured source."""
import os
import re
from pricing_policy import safe_market_rate
from html.parser import HTMLParser
from urllib.request import HTTPRedirectHandler, Request, build_opener

# Supported city searches for Ontario competitor quotes.
DEFAULT_LIVE_LOCATION = "toronto"
LIVE_LOCATIONS = {
    "toronto": "Toronto",
    "waterloo": "Waterloo",
    "mississauga": "Mississauga",
    "hamilton": "Hamilton",
    "london": "London",
    "ottawa": "Ottawa",
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def live_market_report(pickup, returned, category, car, location=DEFAULT_LIVE_LOCATION):
    """Search a supported Ontario market without changing our rates."""
    from datetime import date
    from decimal import Decimal
    import json
    from urllib.request import Request

    if location not in LIVE_LOCATIONS:
        raise ValueError("Choose a valid competitor search location.")
    query = f"{LIVE_LOCATIONS[location]}, Ontario, Canada"

    if not re.fullmatch(r"[\w /-]{1,40}", category):
        raise ValueError("Enter a vehicle category such as SUV.")
    try:
        start, end = date.fromisoformat(pickup), date.fromisoformat(returned)
    except ValueError:
        raise ValueError("Choose valid pickup and return dates.") from None
    if start < date.today() or not 1 <= (end - start).days <= 30:
        raise ValueError("Choose a future rental of 1 to 30 days.")
    key = os.getenv("DRIVEFLOW_REEF_API_KEY", "").strip()
    if not key:
        raise ValueError("Live search is not configured. Set DRIVEFLOW_REEF_API_KEY on the server.")
    # Request all offers so provider labels do not filter out comparable cars.
    request = Request(
        "https://api.reefapi.com/discovercars/v1/cars/search",
        data=json.dumps({
            "query": query, "prefer_airport": False,
            "pickup_date": start.isoformat(), "dropoff_date": end.isoformat(),
            "pickup_time": "10:00", "dropoff_time": "10:00",
            "currency": "CAD", "residence_country": "CA", "driver_age": 35,
        }).encode(),
        headers={"x-api-key": key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=20) as response:
            raw = response.read(8_000_001)
        if len(raw) > 8_000_000:
            raise ValueError("The provider response was too large. Try a different location or different dates.")
        payload = json.loads(raw, parse_float=Decimal)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ValueError("Live search failed. Check the provider key or try again later.") from None
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or not isinstance(data.get("offers"), list):
        raise ValueError("The provider did not return a usable offer list.")

    return compare_live_vehicle(data["offers"], car, start, end, location)


def vehicle_words(value):
    return re.findall(r"[^\W_]+", value.casefold())


def median_cents(values):
    values = sorted(values)
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid] + 1) // 2


def comparable_category(category, provider_category):
    local, remote = set(vehicle_words(category)), set(vehicle_words(provider_category))
    groups = {
        "suv": {"suv", "crossover"},
        "minivan": {"minivan", "mpv", "people carrier"},
        "sedan": {"sedan", "saloon"},
    }
    for family, labels in groups.items():
        if family in local:
            direct = any(set(label.split()) <= remote for label in labels)
            if direct:
                return True
            if family == "sedan":
                # Size-only labels are rough comparisons; honor an explicit body type.
                sizes = {"economy", "compact", "intermediate", "midsize", "standard", "fullsize"}
                return " ".join(vehicle_words(provider_category)) in sizes | {"mid size", "full size"}
            return False
    return bool(local) and local <= remote


def compare_live_vehicle(offers, car, start, end, location=DEFAULT_LIVE_LOCATION):
    """Group CAD quotes by match quality and retain the raw offer count."""
    from decimal import Decimal, InvalidOperation

    days = (end - start).days
    make = vehicle_words(car["make"])
    model = make + vehicle_words(car["model"])
    same_make, exact, alternatives = {}, {}, {}
    if make:
        for offer in offers:
            if not isinstance(offer, dict):
                continue
            supplier, price, vehicle = (offer.get(field) for field in ("supplier", "price", "vehicle"))
            if not all(isinstance(item, dict) for item in (supplier, price, vehicle)):
                continue
            name, supplier_name = vehicle.get("name"), supplier.get("name")
            if not isinstance(name, str) or not isinstance(supplier_name, str) or not supplier_name.strip():
                continue
            words = vehicle_words(name)
            if not words or price.get("currency") != "CAD":
                continue
            try:
                amount = Decimal(str(price.get("amount")))
                if not amount.is_finite() or not 0 < amount <= 1_000_000:
                    continue
                cents = int((amount * 100).quantize(Decimal("1")))
            except InvalidOperation:
                continue
            if not cents:
                continue
            supplier_name = supplier_name.strip()
            key = supplier_name.casefold()
            # “Or similar” results are shown, but never used for an exact-model suggestion.
            is_exact = words == model and not vehicle.get("or_similar") and not offer.get("or_similar")
            quote = (supplier_name, name, cents, is_exact)
            provider_category = str(vehicle.get("category") or "")
            if is_exact:
                group = exact
            elif not comparable_category(car["category"], provider_category):
                continue
            elif words[:len(make)] == make:
                group = same_make
            else:
                previous = alternatives.get(key)
                if previous is None or cents < previous[2]:
                    alternatives[key] = (supplier_name, name, cents, provider_category)
                continue
            if key not in group or cents < group[key][2]:
                group[key] = quote
    # Prefer closer matches before taking the median of one quote per supplier.
    if exact:
        pricing_quotes = exact
        pricing_tier = "Exact model"
    elif same_make:
        pricing_quotes = same_make
        pricing_tier = "Same make and category"
    else:
        pricing_quotes = alternatives
        pricing_tier = "Comparable category (no exact model found)"
    suggestion = (
        (median_cents([q[2] for q in pricing_quotes.values()]) + days // 2) // days
        if pricing_quotes else None
    )
    suggested, reason = safe_market_rate(car["daily_price_cents"], suggestion, len(pricing_quotes), pricing_tier)
    return {"location": f"{LIVE_LOCATIONS[location]}, Ontario", "pickup": start.isoformat(),
            "return": end.isoformat(), "category": car["category"], "days": days,
            "vehicle": f"{car['make']} {car['model']}", "base_total": car["daily_price_cents"] * days,
            "quotes": sorted({**same_make, **exact}.values(), key=lambda quote: (not quote[3], quote[2])),
            "offer_count": len(offers),
            "alternatives": sorted(alternatives.values(), key=lambda quote: quote[2])[:10] if not exact else [],
            "market_daily": suggestion, "suggested_daily": suggested, "safety_reason": reason, "exact_count": len(exact),
            "pricing_count": len(pricing_quotes), "pricing_tier": pricing_tier}


class QuotePageText(HTMLParser):
    """Extract readable text, skipping scripts and non-visible HTML sections."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template", "head", "noscript"}:
            self.hidden.append(tag)
        if tag in {"br", "p", "div", "td", "li", "section"} and not self.hidden:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()
        if tag in {"p", "div", "td", "li", "section"} and not self.hidden:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


RENT_TRIP_ROOT = "https://rent-trip.com/canada/toronto/"
RENT_TRIP_LOCATIONS = {
    "": "Toronto",
    "mississauga": "Mississauga",
    "vaughan": "Vaughan",
    "union-station": "Toronto Union Station",
    "hamilton-airport": "Hamilton Airport",
}


def rent_trip_url(location):
    if location not in RENT_TRIP_LOCATIONS:
        raise ValueError("Choose a listed Rent-Trip location.")
    return RENT_TRIP_ROOT + (location + "/" if location else "")


def parse_rent_trip_rates(html):
    """Read CAD daily prices following a vehicle-and-category heading."""
    cleaned = re.sub(r"<(script|style|template|noscript)\b[^>]*>.*?</\1\s*>", "",
                     html, flags=re.I | re.S)
    headings = list(re.finditer(r"<h3\b[^>]*>(.*?)</h3\s*>", cleaned, re.I | re.S))
    listings = {}
    for index, heading in enumerate(headings):
        title_parser = QuotePageText()
        title_parser.feed(heading[1])
        title = " ".join("".join(title_parser.parts).split())
        name, separator, category = title.rpartition(",")
        if not separator or not name.strip() or not category.strip():
            continue
        # Only read prices within this listing, so a nearby car cannot supply the rate.
        end = headings[index + 1].start() if index + 1 < len(headings) else len(cleaned)
        details = QuotePageText()
        details.feed(cleaned[heading.end():end])
        visible = " ".join("".join(details.parts).split())
        matched = re.findall(r"C\$\s*(\d{1,5})(?:\.(\d{2}))?\s*(?:per day|/\s*day)\b",
                             visible, flags=re.I)
        totals = {int(dollars) * 100 + int(cents or "0") for dollars, cents in matched}
        if len(totals) == 1 and (cents := totals.pop()) > 0:
            listings[(name.strip(), category.strip())] = cents
    return sorted(((name, category, cents) for (name, category), cents in listings.items()),
                  key=lambda listing: (listing[2], listing[0]))


def check_rent_trip_rates(location="mississauga"):
    from urllib.error import HTTPError

    request = Request(rent_trip_url(location), headers={"User-Agent": "DriveFlowPriceReference/1.0"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            raw = response.read(4_000_001)
    except HTTPError as error:
        if error.code == 403:
            raise ValueError("Rent-Trip refused the direct request (HTTP 403). No prices were imported.") from None
        raise ValueError(f"Rent-Trip returned HTTP {error.code}. No prices were imported.") from None
    except OSError:
        raise ValueError("Could not reach Rent-Trip. No prices were imported.") from None
    if len(raw) > 4_000_000:
        raise ValueError("The Rent-Trip page was too large to read.")
    return parse_rent_trip_rates(raw.decode("utf-8", errors="replace"))


def suggest_rent_trip_rates(cars, listings):
    """Prefer an exact vehicle match; otherwise use the same-category median."""
    def normalized(value):
        return " ".join(re.findall(r"\w+", value.casefold()))

    suggestions = []
    for car in cars:
        if not car["available"]:
            continue
        vehicle = normalized(f"{car['make']} {car['model']}")
        category = normalized(car["category"])
        peers = [(name, cents) for name, group, cents in listings
                 if {"minivans": "minivan"}.get(normalized(group), normalized(group)) == category]
        exact = [cents for name, cents in peers if normalized(name) == vehicle]
        # Prefer a model match; otherwise use the median across the category.
        rates = sorted(exact or [cents for _, cents in peers])
        if not rates:
            continue
        mid = len(rates) // 2
        suggested = (rates[mid - 1] + rates[mid] + 1) // 2 if len(rates) % 2 == 0 else rates[mid]
        if suggested != car["daily_price_cents"]:
            suggestions.append({
                "id": car["id"], "old": car["daily_price_cents"], "new": suggested,
                "vehicle": car, "match": "Same make and model" if exact else "Same category",
                "count": len(rates),
            })
    return suggestions
