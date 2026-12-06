# Inventory Management System

A Django web app for a small shop: products, stock in/out with full history,
sales with printable invoices (PDF with ₹ and Indian-language support),
and Admin/Staff roles.

## Features

- **Products**: add, edit, delete (protected when history exists), search
- **Stock**: Stock In / Stock Out with a complete, filterable transaction history
- **Sales**: multi-product sales, discount and tax, auto invoice numbers,
  stock checked and reduced safely, cancel (Admin only) with stock returned
- **Invoices**: printable page and PDF download (Unicode font, ₹, Hindi, Tamil, ...)
- **Users and roles**: Admin and Staff, login required everywhere,
  login attempt limits, production security settings

## Run it locally (Windows)

```powershell
python -m venv venv
venv\Scripts\pip install -r requirements.txt
Copy-Item .env.example .env      # then edit .env: set DJANGO_DEBUG=True for local use
venv\Scripts\python manage.py migrate
venv\Scripts\python manage.py createsuperuser
venv\Scripts\python manage.py runserver
```

Open http://127.0.0.1:8000 and log in.

## Useful commands

| Command | What it does |
|---|---|
| `python manage.py test` | Run all tests |
| `python manage.py stock_history_report` | Compare stock with its history (read-only) |
| `python manage.py seed_demo_data` | Add demo data to a **copy** of the database (needs `DJANGO_DB_PATH`) |

Demo data example:

```powershell
Copy-Item db.sqlite3 db_demo.sqlite3
$env:DJANGO_DB_PATH = "db_demo.sqlite3"
venv\Scripts\python manage.py seed_demo_data
venv\Scripts\python manage.py runserver
```

## Production

All secrets and server settings come from environment variables;
see `.env.example`. Never commit `.env`, databases or backups.
