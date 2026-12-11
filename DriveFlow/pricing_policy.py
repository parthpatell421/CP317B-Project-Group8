"""Conservative, independent pricing limits for the demonstration release."""
MAX_OFFER_PERCENT = 50
MIN_DAILY_CENTS = 2500
MAX_CHANGE_PERCENT = 15
MIN_SUPPLIERS = 3

def validate_rate_change(old, new):
    if not isinstance(old, int) or not isinstance(new, int) or old <= 0 or new < MIN_DAILY_CENTS:
        raise ValueError("Market adjustment requires a positive current rate and at least CA$25/day.")
    if abs(new - old) * 100 > old * MAX_CHANGE_PERCENT:
        raise ValueError("Market adjustment exceeds the 15% limit. Review the base rate manually.")

def safe_market_rate(old, market, count, tier):
    if market is None:
        return None, "No usable CAD market benchmark."
    if tier not in ("Exact model", "Same make and category"):
        return None, "Category-only comparisons are reference only; vehicle segments may differ."
    if count < MIN_SUPPLIERS:
        return None, "At least three distinct comparable suppliers are required."
    try:
        validate_rate_change(old, market)
    except ValueError as error:
        return None, str(error)
    return market, None
