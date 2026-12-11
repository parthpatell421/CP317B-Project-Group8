## 5. User Documentation

**DriveFlow — CP317 Group 08**

Open the [DriveFlow website](https://driveflow-hosting-production.up.railway.app/) or run the supplied source and demo database using the repository README. The submitted SQLite database comes with separate local test credentials. Use the credentials supplied privately for whichever environment you are testing.

**Customer**

1. Choose **Sign in** and either register a customer account or use a supplied customer login.
2. Open **Cars**, choose future pickup and return dates, then filter by category, seats, price, or rating. **SmartMatch** can rank options using the rental dates, passengers, and budget.
3. Open a vehicle, review the price, and reserve it. On the checkout page, review the discount and total, then use the simulated payment controls. Use fictional details.
4. Open **My reservations** to view bookings and use the available date-change, cancellation, or delivery controls. Completed rentals can be reviewed. Use **My coupons** and **Loyalty** to view discounts and try membership checkout.

**Administrator**

1. Sign in with the supplied administrator account and open the management dashboard.
2. Use **Overview**, **Reservations**, **Schedule**, and **Reviews** to inspect activity, process eligible rentals and delivery requests, and check service blocks.
3. Use the vehicle inventory to manage cars and rates. Open **Coupons** for staff offers or **Pricing** for market comparisons. Use the built-in pricing simulation if no ReefAPI key is configured.

**Suggested local demo accounts**

| Account | What to try |
| --- | --- |
| New Customer | Search, reserve a car, review the welcome discount, and simulate checkout |
| Upcoming Rental | View the confirmed booking, preview a date change, and review cancellation terms |
| Rental History | View a completed booking and its review |
| Delivery Request | View a confirmed booking with a pending delivery request |
| Demo Admin | Review the sample reservations, delivery request, service block, and coupon offer |

All payments and refunds are simulated. Some rental actions depend on the booking status or dates. The sample dates are relative to when the database was generated, so regenerate the sample if the dates have passed.
