# OrderSaathi

Order book for Indian small businesses — tailors, boutiques, printing shops,
repair shops and custom-product sellers. Track customers, orders with
measurements/specifications, advance and balance payments, and delivery
dates from a phone, instead of a notebook and scattered WhatsApp chats.

Built by [Anwar Ali](https://github.com/The-Anwar-Official) ·
[LinkedIn](https://www.linkedin.com/in/anwar-ali-dev/)

## Features

- Business account with secure login (PBKDF2 password hashing, httpOnly
  session cookie, CSRF protection, login rate limiting)
- **Tenant isolation:** every query is scoped to the logged-in business on
  the server; one shop can never see another shop's records (tested)
- Customers: add/edit/archive, search by name or phone, duplicate-phone warning
- Orders: human order numbers (`OS-0001`), measurements/specifications,
  quantity and price, delivery date, status flow
  `New → In Progress → Ready → Delivered` (or `Cancelled`), search, filters,
  sorting, pagination, overdue list
- Payments as separate records: advance and later payments, refunds as
  negative entries, balance always calculated with `Decimal` (no float
  errors), overpayment blocked, idempotency key prevents double-submit
- Dashboard from real data: active/ready/overdue orders, balance to collect,
  upcoming deliveries
- WhatsApp: generates a customer summary and a `wa.me` link; the owner
  reviews it and presses send — nothing is sent automatically
- Mobile-first interface, no build chain, works on low-end phones; lists
  become cards on small screens
- English / हिन्दी / Roman language switch at the top, Login/Register at the
  top right, show/hide password and confirm-password on register
- A popup on every save ("✓ Done / ✕ Not done — reason") in the chosen
  language; errors are plain sentences, never raw error codes
- Dashboard money in short form (₹1.2K, ₹1.5L, ₹2.3Cr) with the exact amount
  on hover and in every table/bill; dates follow India time (IST) even
  though the server clock is UTC; double-clicks cannot create duplicates

## Tech stack

| Layer | Choice | Why |
|---|---|---|
| Backend | Python, FastAPI, Pydantic | Fast to build, validated inputs, OpenAPI docs at `/docs` |
| Database | SQLAlchemy 2.x, SQLite by default, PostgreSQL via `DATABASE_URL` | Zero setup locally, production-ready path |
| Migrations | Alembic | Versioned schema changes |
| Frontend | HTML/CSS/JS served by FastAPI | No React build chain; one deployable, fast on cheap phones |
| Tests | pytest + FastAPI TestClient | Auth, isolation, payments, dashboard |

## Quick start (Unix / macOS)

```bash
git clone https://github.com/The-Anwar-Official/ordersaathi.git
cd ordersaathi
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

Open http://localhost:8000 and create your shop account.

Optional demo data (labelled demo customers, never load in production):

```bash
python scripts/seed_demo.py   # demo@ordersaathi.local / demo12345
```

## Quick start (Windows PowerShell)

```powershell
git clone https://github.com/The-Anwar-Official/ordersaathi.git
cd ordersaathi
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

## Tests

```bash
python -m pytest tests -q
```

Covers registration/login/logout, protected routes, customer CRUD and
duplicate warning, order creation and balances, status transitions, payment
overpayment/refunds/idempotency, cancelled-order rules, search/filter/
pagination/overdue, cross-business isolation, dashboard calculations,
WhatsApp message generation, validation and CSRF.

## Docker

```bash
docker compose up --build
```

Starts the app on http://localhost:8000 with PostgreSQL. Set
`POSTGRES_PASSWORD` in your environment first; do not use the local default
in production.

## Configuration

Copy `.env.example` to `.env` (never commit `.env`):

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./ordersaathi.db` | PostgreSQL URL in production |
| `COOKIE_SECURE` | `false` | Set `true` behind HTTPS |
| `CORS_ORIGINS` | empty | Comma-separated allowed origins (same-origin by default) |
| `ORDERSAATHI_CREATE_TABLES` | `true` | Set `false` when using Alembic migrations |

## Database migrations

```bash
alembic upgrade head
```

For production set `ORDERSAATHI_CREATE_TABLES=false` and run migrations on
deploy instead of auto-creating tables.

## Deployment guide

1. Provision PostgreSQL (any provider) and set `DATABASE_URL`.
2. Set `COOKIE_SECURE=true` and serve behind HTTPS (reverse proxy or PaaS).
3. Run `alembic upgrade head`, then start:
   `uvicorn app.main:app --host 0.0.0.0 --port 8000`
   (or use the included `Dockerfile` / `docker-compose.yml`).
4. Verify `GET /api/health` returns `{"status":"ok"}`.
5. Back up the database on a schedule (e.g. `pg_dump` daily) and test a
   restore before onboarding real shops.

## Deploy on Vercel (free)

OrderSaathi runs on Vercel's free Hobby plan as a Python serverless
function (`api/index.py` + `vercel.json` are already in the repo).

1. In Vercel, **Add New → Project** and import this GitHub repository.
   Framework preset: **Other**. Leave the build command empty.
2. Before deploying, add these **Environment Variables** in the Vercel
   dashboard (Project → Settings → Environment Variables). Secrets go
   there only — never in code or GitHub:
   - `DATABASE_URL` — free PostgreSQL connection string (e.g. Neon or
     Supabase free tier; use the pooled string if offered).
   - `COOKIE_SECURE=1` — cookies only over HTTPS.
3. Click **Deploy**, then open the live URL and check
   `GET /api/health` returns `{"status":"ok",...}`.
4. Register your shop account on the live URL.

> ⚠️ **Data-reset warning:** if `DATABASE_URL` is not set, the app
> falls back to SQLite in Vercel's `/tmp`, which is **ephemeral** —
> all data (accounts, customers, orders, payments) **resets on cold
> starts and redeploys**. That fallback is only for a first look.
> For real use, always set `DATABASE_URL` to a free Postgres.

## API

Interactive docs at `/docs` when running. Main endpoints:

| Endpoint | Purpose |
|---|---|
| `POST /api/auth/register` · `login` · `logout`, `GET /api/auth/me` | Accounts |
| `PUT /api/business` | Shop profile |
| `GET/POST /api/customers`, `GET/PUT/DELETE /api/customers/{id}` | Customers (delete archives) |
| `GET/POST /api/orders`, `GET/PATCH/DELETE /api/orders/{id}` | Orders (delete archives) |
| `GET/POST /api/orders/{id}/payments` | Payment history and recording |
| `GET /api/dashboard` | Counts, outstanding balance, upcoming deliveries |
| `GET /api/orders/{id}/whatsapp` | Customer summary + `wa.me` link |
| `GET /api/health` | Health check |

Errors use one format: `{"error": {"code": 422, "message": "..."}}`.
Money values are returned as strings (e.g. `"600.00"`) to avoid float errors.

## Project structure

```
ordersaathi/
├── app/
│   ├── main.py       # API routes, tenant scoping, dashboard, WhatsApp
│   ├── models.py     # SQLAlchemy models
│   ├── schemas.py    # Pydantic validation, status transitions
│   ├── security.py   # PBKDF2 hashing, session tokens
│   └── db.py         # Engine/session from DATABASE_URL
├── web/index.html    # Mobile-first frontend (Almanac order-book design)
├── alembic/          # Migrations
├── scripts/seed_demo.py
├── tests/            # pytest suite
├── Dockerfile, docker-compose.yml
└── requirements.txt / requirements-dev.txt
```

## Design notes

The interface follows an order-book register style (Hallmark "Almanac"
theme + Impeccable craft rules): slate paper, blue-black ink, ruled tables,
mono tabular figures for money, one deep-magenta accent, square corners, no
gradients, no glass effects, no emoji icons — so it reads like a printed
ledger a shop owner already trusts, not a generic AI dashboard.

## Security notes and honest limitations

- Passwords: PBKDF2-HMAC-SHA256, 600k iterations, per-user salt. Sessions:
  random token in an httpOnly cookie, only its SHA-256 hash stored in DB.
  CSRF double-submit check on mutations, security headers, 256 KB request
  limit, login rate limit (10 attempts / 5 minutes per IP+email).
- Payments are **recorded**, not collected — there is no payment gateway,
  and the app never claims a payment was verified.
- WhatsApp messages are prepared for manual sending; there is no WhatsApp
  Business API integration and no delivery confirmation.
- One login per business in the MVP (no staff roles yet). No password-reset
  email flow yet. Rate limiting is in-memory (single instance).
- This has not had an independent security audit. Before charging shops,
  get a review, add HTTPS, backups, and a password-reset flow.

## Roadmap

Staff accounts with roles · automatic reminders · CSV export · printable
receipts · order templates per business type · subscription plans ·
Hindi interface · WhatsApp Business API (optional, paid).

## License

MIT © Anwar Ali
