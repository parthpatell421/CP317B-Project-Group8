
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

### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

### Windows (PowerShell)

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open the local address printed by Flask,
usually http://127.0.0.1:5000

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

## Development Notes

- Do not commit passwords, API keys, or real customer data.
- Use fictional information when testing.
- Create a separate branch for each feature.
- Test changes before requesting a merge.
- The admin dashboard is not yet secured for public deployment.


