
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

Each developer has their own local database.

## Project Structure

- app.py — Flask routes and application logic
- database.py — SQLite operations
- templates/ — HTML/Jinja pages
- static/css/ — Stylesheets
- static/js/ — JavaScript
- static/images/ — Vehicle images
- tests/ — Automated tests




## Try the welcome discount

Guests can browse the vehicle listings and see the introductory offer.
Create an account or sign in before booking. DriveFlow automatically takes
20% off the account's first three successfully paid rentals. While signed
in, the listings show how many discounted rentals you have left. After the
third payment, they show only regular prices.
There is no expiry date and no code. Pending bookings and failed payments do
not count. The fourth paid booking is full price.

The receipt and checkout show the rental subtotal, the savings, and the
amount due. If another payment uses the last discount while an older
checkout is still open, DriveFlow asks the customer to review the new total
before confirming payment.

Rental history is matched to the email on the signed-in account, including
older reservations under the same email. Email ownership is not verified
in this local prototype. Use fictional emails and demo passwords when testing.
To keep sign-in sessions across server restarts, set a private
`DRIVEFLOW_SECRET_KEY` environment variable.

## Personalized coupons

After the welcome discount ends, checkout shows the offers available for that
customer and vehicle:

- **Your usual ride (10%):** Book a category tied for your most rented,
  with at least two paid bookings in that category.
- **Frequent renter reward (15%):** Earn one coupon after every six paid rentals. Unused rewards carry over.
- **Welcome back (10%):** Return after at least 60 days without a successful payment.

Choose one offer under **Your coupons** and select **Update coupon**. Usual
ride and welcome back are each available once per booking email. Frequent
renter rewards can be earned repeatedly, and a reward booking counts toward
the next reward. Coupons are redeemed only on successful payment, with one
discount per rental. To demonstrate, pay for three rentals in the same category with
one test email, then start a fourth booking in that category. The usual ride
coupon will appear on the fourth checkout.
