
# DriveFlow — Car Rental System

CP317 Software Engineering Group Project  
Group 08 — Fall 2026

## About the Project

DriveFlow is a car rental website developed with Python,
Flask, SQLite, HTML, CSS, and JavaScript.

The application supports:
- Vehicle listings and category filtering
- Vehicle details and customer reviews
- Rental reservation requests
- Booking date validation
- Vehicle inventory management
- Staff reservation dashboard

This is a local academic prototype.

## Requirements

- Python 3.10 or newer (Personally I am using 3.15.2)
- Git
- VS Code (recommended)

## Installation

1. Clone the repository.
2. Open the DriveFlow folder in VS Code.
3. Create a virtual environment.
4. Activate the environment.
5. Install dependencies.
6. Run the Flask application.

## Database

SQLite is used for local development.

The database file is not uploaded to GitHub.
Running the application initializes the database and
creates the example vehicle records automatically.

Each developer has their own local database. The demo fleet includes models
listed by DiscoverCars in the Toronto area. These use editable sample rates,
and existing cars with the same make and model are kept. A provider listing
marked “or similar” still does not count as an exact model quote.

## Project Structure

- app.py — Flask routes and application logic
- database.py — SQLite operations
- templates/ — HTML/Jinja pages
- static/css/ — Stylesheets
- static/js/ — JavaScript
- static/images/ — Vehicle images
- tests/ — Automated tests




## SmartMatch (explainable recommendation engine)

Open **SmartMatch** from the home page or the navigation menu. Enter rental
dates, passenger count (including driver), total budget in CAD, vehicle
category preference, and optimization priority.

- Hard requirements: active vehicle, no overlapping Pending/Confirmed booking,
  enough seats, and total rental cost within budget.
- Soft preferences: score up to 100 points across price, category and seating.
  Balanced uses 45/35/20, Savings uses 70/20/10, More seating uses 25/20/55.
  Price points = floor(price weight × cheapest eligible total / vehicle total)
  (a free rental earns full price points). Category points are full if matched
  or Any is selected, otherwise zero. Seating points = floor(seating weight ×
  vehicle seats / largest eligible seat count).
- Scores are relative to eligible vehicles in the current search, not AI
  probabilities. Ties sort by total price, then ID.
- The top three results start in a simple view: green (top match), orange
  (second choice), red (third choice). These are relative ranking labels, not
  absolute quality or review scores. If fewer vehicles qualify, only the
  available ranks appear. Click a coloured badge to open the detailed scores
  for the same search, including price, category and seating components.
  Selected dates carry into the reservation form; the booking transaction
  rechecks availability and current rates. No reservation is created by searching.
- The rental lifecycle currently treats Pending and Confirmed as blockers.
  Pending expiry and cancellation workflows are planned separately.
- No new dependency, external service, or database schema change.

Run automated tests from the `DriveFlow/` application directory:

```bash
python -m unittest discover -s tests -v
```

## Redesigned prototype

The prototype includes a shared, responsive DriveFlow design system, offline
Inter variable typography, light/dark preferences, locally stored illustrative
vehicle images, homepage rental search, filterable list/grid catalogue,
database-calculated vehicle rating averages, authenticated vehicle details with
date preservation, consolidated demo checkout, customer reservations, SmartMatch,
and an administrator inventory/reservation dashboard.

From the repository root:

```bash
cd DriveFlow
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m flask --app app create-admin
python app.py
```

Open http://127.0.0.1:5000. Register a customer using the web interface. The
administrator command prompts for credentials and is optional if you already
have an administrator account. No production deployment is required.

New pending reservations hold the vehicle for 30 minutes and can be
released by their owner from checkout. Timed-out holds become Expired, not
deleted. Historical untimed pending records are retained. Existing bookings
retain their saved totals even if an administrator changes the daily rate.
The schema migration adds one nullable timestamp to the reservations table.

The images are generated illustrative prototype assets; they do not represent
verified physical inventory. Vehicles without a matching image have a neutral
placeholder. Ratings are calculated from database records and are not marked
as verified. Inter is distributed under SIL OFL 1.1; its license is included.
This first prototype does not implement real payments, live competitor APIs,
multi-location rentals, verified review submissions or invitation-only access.
The development server is for local demonstrations, not public hosting.

Test from the application directory:

```bash
python -m unittest discover -s tests -v
```

## Customer coupons

Open **My Coupons** in the customer account menu to see remaining welcome uses,
the eligible category for the one-time usual-ride coupon, and the count of
frequent-renter rewards. The 20% welcome discount applies to the first
paid rental. After that, choose an available coupon in checkout and click
**Update coupon**. Each six paid rentals earns another 15% reward. Coupons do
not stack, and SmartMatch and catalogue prices show base rates.

Administrators can use **Management dashboard → Coupons** to publish a
named percentage discount or pause and resume an existing offer. Active
offers appear automatically in **My Coupons**. Each customer can use each
offer once after the welcome rental, and only a successful payment redeems it.

## Price tools

Under **Management dashboard → Pricing**, check Rent-Trip’s advertised daily rates by location.
Review and select the rate changes to apply; existing bookings keep their totals.

### Live Ontario search

Set `DRIVEFLOW_REEF_API_KEY` in the server environment using an authorized
ReefAPI account. Restart the app, sign in as an administrator and open
**Pricing → Search live rates**. Choose a pickup location, dates, and a
DriveFlow vehicle. Toronto is the default city search; Toronto Pearson Airport
(YYZ), Waterloo, Mississauga, Hamilton, London, and Ottawa are also available.
Searches request 10 a.m. local pickup and return and CAD quotes for a Canadian
resident aged 35.
The page shows the offer count before filtering and puts exact matches first.
The suggestion uses exact models when available. If none are found, it uses
quotes in a comparable category, which can include other makes and models.
Listings marked “or similar” do not count as exact models. In either case,
the suggested daily rate is the median of the lowest qualifying total per
supplier, divided by rental days. Review the old and new rates, then select
**Apply suggested rate** to update the vehicle's catalogue price. The preview
expires after five minutes. Existing bookings keep their totals.
