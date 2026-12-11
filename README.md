
# DriveFlow — Car Rental System

CP317 Software Engineering Group Project  
Group 08 — Fall 2026

## Start here

- [Live DriveFlow site](https://driveflow-hosting-production.up.railway.app/)
- [User manual and grading scenarios](docs/user-manual.md)
- Final project source: `fida` branch. The separate submission database contains fictional accounts, reservations, a review, a pending delivery request, a service block, and a staff offer. Login details are supplied privately.

DriveFlow is a Flask and SQLite rental prototype for CP317 Group 08. Customers can search vehicles, use SmartMatch, book rentals, simulate checkout, and manage reservations, coupons, and memberships. Staff can manage inventory, rates, reservations, reviews, and fleet availability.

## Run locally

From the repository root on Windows PowerShell:

```powershell
cd DriveFlow
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app run
```

On macOS or Linux, use `python3 -m venv .venv` and replace the Windows interpreter path with `./.venv/bin/python`. Visit <http://127.0.0.1:5000/>.

For the submitted database, copy `driveflow-demo.sqlite` into the `DriveFlow` folder and set `$env:DRIVEFLOW_DATABASE_PATH = "$PWD/driveflow-demo.sqlite"` in PowerShell before starting Flask. On macOS or Linux, run `export DRIVEFLOW_DATABASE_PATH="$PWD/driveflow-demo.sqlite"`. Use the matching local credentials. To create a fresh sample instead, run `python seed_submission_demo.py driveflow-demo.sqlite` using the virtual environment interpreter and save the printed logins privately. The seeder requires a new file path. Without a custom database path the app creates a local `driveflow.db`; run `python -m flask --app app create-admin` with the virtual environment interpreter to create a local admin.

Run automated checks inside `DriveFlow/` with `python -m unittest discover -s tests -v` using the same interpreter. App routes are in `app.py`, account handling in `auth.py`, database operations in `database.py` and `operations.py`, and user interface files in `templates/` and `static/`.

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
have an administrator account. See the Railway section for hosted configuration.

New pending reservations hold the vehicle for 30 minutes and can be
released by their owner from checkout. Timed-out holds become Expired, not
deleted. Historical untimed pending records are retained. Existing bookings
retain their saved totals even if an administrator changes the daily rate.
The schema migration adds one nullable timestamp to the reservations table.

The images are generated illustrative prototype assets; they do not represent
verified physical inventory. Vehicles without a matching image have a neutral
placeholder. Ratings are calculated from database records and are not marked
as verified. Inter is distributed under SIL OFL 1.1; its license is included.
This prototype does not implement real payments,
multi-location rentals, verified review submissions or invitation-only access.
The development server is intended for local use.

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
not stack. Signed-in customers see automatic welcome or membership savings
in SmartMatch, the catalogue and vehicle details. Optional coupons are selected
at checkout.

Administrators can use **Management dashboard → Coupons** to publish a
named percentage discount or pause and resume an existing offer. Active
offers appear automatically in **My Coupons**. Each customer can use each
offer once after the welcome rental, and only a successful payment redeems it.

## Price tools

Under **Management dashboard → Pricing**, check Rent-Trip’s advertised daily rates by location.
Advertised rates are reference only; existing bookings keep their totals.

### Live Ontario search

Set `DRIVEFLOW_REEF_API_KEY` in the server environment using an authorized
ReefAPI account. Restart the app, sign in as an administrator and open
**Pricing → Search live rates**. Choose a pickup location, dates, and a
DriveFlow vehicle. Toronto is the default; Waterloo, Mississauga, Hamilton, London, and Ottawa
are also available.
Searches request 10 a.m. local pickup and return and CAD quotes for a Canadian
resident aged 35.
The page shows the offer count before filtering and puts exact matches first.
The market benchmark uses exact models when available. If none are found, it prefers
the same make in a comparable category, then comparable cars from other makes.
Listings marked “or similar” do not count as exact models. At each tier,
the observed daily benchmark is the median of the lowest qualifying total per
supplier, divided by rental days. Only benchmarks satisfying the release pricing safeguards below can be applied. Review the old and new rates, then select
**Apply suggested rate** to update the vehicle's catalogue price. The preview
expires after five minutes. Existing bookings keep their totals.


## Railway submission release

Configure the repository source branch in Railway and set Root Directory to
`/DriveFlow`. Attach a persistent volume at `/data` (or retain your existing
volume and database path), and set `DRIVEFLOW_DATABASE_PATH=/data/driveflow.db`.
Set a random, private `DRIVEFLOW_SECRET_KEY` of at least 32 characters and
`DRIVEFLOW_HOSTED=1`. Optional: authorized `DRIVEFLOW_REEF_API_KEY`.
Use one replica and this start command:

```sh
gunicorn --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 60 app:app
```

Set healthcheck path `/health`. Create admins in the running service using
`python -m flask --app app create-admin`. Do not commit the DB or secrets.
Use only fictional demo accounts and payments; not intended for real rentals.

Market safeguards: at least three distinct same-model or same-make/category
suppliers, minimum CA$25/day, no adjustment beyond 15% of current price.
Category-only and advertised comparisons are reference only. A labelled
simulation previews sample rates without applying them. Live applied rates
are logged with timestamp, old/new price and admin ID. Staff promotions are
limited to 50%; older higher offers are ineligible. Phone numbers are optional.


## Loyalty memberships

Standard is free. Silver, Gold and Platinum cost CA$19.99, CA$39.99 and
CA$69.99 respectively for 30 days of simulated membership, with 5%, 10%
and 15% rental discounts. No real charges or automatic renewals occur.
The first-rental welcome discount takes priority. Otherwise the membership
discount or a better selected eligible coupon applies, never both. Membership
pricing is saved when a reservation is created. Confirmed reservations can be
cancelled through pickup day before handover. Standard customer cancellations retain a simulated CA$30 fee, capped at the saved rental total. Silver, Gold and Platinum members qualify for free
cancellation with at least 120, 48 and 24 hours'
notice respectively.

Cancellation benefits are based on membership
at booking. Deadlines are calculated from 9 AM
Eastern Time on the scheduled pickup date.

Late cancellations incur a simulated CA$30 fee,
capped at the saved rental total.

Unpaid holds and staff cancellations have no fee.
### Rental operations (local preview)
- Admin: `/admin/overview`, `/admin/reservations`, `/admin/schedule`, `/admin/reviews`. Start a confirmed booking on its pickup day or later (before the scheduled return); record physical return, then complete. An overdue active rental blocks new reservations until returned. Service blocks are half-open date ranges and reject conflicting bookings.
- Customer: My reservations provides date-change previews (five-minute confirmation window, original base and proportional discount), delivery requests (simulated $25 after approval), verified editable reviews after completion, and reservation details (no receipt downloads). Date changes retain the same vehicle and are unavailable with pending/approved delivery. Existing payment records remain intact; changes are logged as simulated adjustments.
- Vehicle specifications are optional and staff-entered; no image assets were changed. The account page allows password changes; forgotten-password recovery requires a separately designed email verification workflow.
- Database additions are idempotent; back up the local SQLite file and any custom database before running the new build. Use only fictional addresses and simulated payments. No Railway settings were changed.

- Customer home: shows up to four active or recent reservations, prioritizing active/upcoming rentals and completed rentals awaiting reviews. Cancel pending holds or confirmed rentals through pickup day before handover; review completed rentals. All customer actions remain owner-scoped and CSRF-protected.

- Customer cancellation: the displayed fee must match the server-calculated fee at confirmation. The fee and simulated rental refund are recorded separately from the original payment and rental total; approved delivery fees are waived. No real funds are charged or refunded.
