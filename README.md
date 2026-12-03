# CPT Canteen Pre-Order & Queue Management (Flask + PostgreSQL / SQLite)

## Layout
```
├── app.py            routes, auth, validation, order/status logic, QR generation
├── db.py             PostgreSQL (DATABASE_URL) + local SQLite fallback, seed data
├── schema.sql        canteen_settings, users, menu_items, time_slots, orders, order_items
├── requirements.txt  Flask, qrcode[pil], psycopg2-binary, gunicorn
├── templates/        base, login, register, student, history, kitchen, desk, admin, error
└── static/{css,js}/  styles.css, common.js, student.js, history.js, kitchen.js, desk.js, admin.js
```

## Run Locally (SQLite fallback)
```bash
python -m venv .venv
.venv\Scripts\activate           # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
flask --app app init-db          # creates/resets canteen.db with schema & seed data
python app.py                    # http://127.0.0.1:5000
```
`python app.py` initializes `canteen.db` automatically if it does not exist.

## Production (PostgreSQL + Render)
Set `DATABASE_URL` (e.g. `postgresql://user:pass@host:5432/dbname` — `postgres://` is auto-normalized) and `SECRET_KEY` in your environment:
```bash
gunicorn app:app
```
On first startup, `db.ensure_schema()` automatically creates the PostgreSQL tables and seeds staff, menu items, and today's slots if empty. QR codes are generated dynamically in memory (`BytesIO`), so they never break across server restarts.

## Accounts
Students create their own accounts on `/register` (starting with ₹0 campus wallet, no auto-login).

| Role | Login | Starter password |
|---|---|---|
| Kitchen (10) | `kitchen1` – `kitchen10` | `kitchen123` |
| Collecting Desk (20) | `desk1` – `desk20` | `desk123` |
| Admin (1) | `admin` | `admin123` |

## Schedule & Rules
- **Order window:** `9:00 AM – 12:00 PM` only
- **Kitchen opens:** `10:30 AM` (prepares orders in slot order)
- **Distribution & pickup:** `12:20 PM – 1:00 PM` (10-minute slots, `0/15` capacity each, auto-closed when time expires, fresh `0/15` slots created each new day)
- **Collecting desks:** Each order is assigned a desk (`Desk 1` – `Desk 20`), shown to the student when the order is ready.
- **Campus wallet:** All student accounts start at `₹0`; only the Admin can add wallet balance or block/unblock student accounts.
- **Account settings:** Any signed-in user can change their password from the **Settings** button in the top bar.
