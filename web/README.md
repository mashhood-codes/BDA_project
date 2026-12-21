# RetailLens

Authenticated retail analytics and inventory management UI for the BDA project.

## Quick start

From the repository root:

```sh
docker compose up --build
```

Open http://localhost:8000, sign up and explore the UCI benchmark, or import a shop sales CSV. SQLite and the locally generated session secret are persisted on the named Docker volume. `docker compose down` preserves data; `docker compose down -v` deletes it. The Compose port is bound to localhost intentionally. For public serving, configure HTTPS and a production reverse proxy; do not expose plain HTTP with login cookies.

Without Docker, Python 3.12 is recommended:

```sh
cd web
python -m venv .venv
# Activate the virtual environment for your shell
pip install -r requirements.txt
python app.py
```

## User workflow

- Signup/login/logout, isolated user accounts, and a shop name setting.
- Overview and date-range controls; monthly revenue, invoice counts, and sales per invoice.
- SKU/name search, ranking by quantity or revenue, and downloadable CSV.
- Inventory register: set current quantities and reorder thresholds. Add/edit/delete items; identify low-stock SKUs. Historical units sold are not physical inventory.
- Customer purchase frequency, measured K-Means segments and logistic regression validation in benchmark mode.
- Cross-selling: benchmark FP-Growth rule filters for segment, confidence, lift, minimum pair count, and SKU/name.
- EDA: trends, frequency distributions, product value/volume scatter, available country/weekday breakdowns, and cleaning audit.
- Own-shop CSV import: positive GBP sales, optional anonymized customer IDs and country; 100,000 rows and 10 MB local limit. Replacing or deleting the upload affects only that account. Retained data is aggregates, not raw invoices. Own-shop mode also computes descriptive customer recency/frequency groups and bounded basket co-occurrence rules; these are not the benchmark MLlib/FP-Growth models.

## Architecture

```mermaid
flowchart LR
    UCI[UCI data] --> HDFS[HDFS raw / curated]
    HDFS --> Spark[Spark RDD / DataFrame / SQL]
    Spark --> Hive[Hive SQL]
    Spark --> ML[MLlib / FP-Growth]
    Spark --> Mongo[MongoDB reporting]
    Hive --> E[Measured exports]
    ML --> E
    Mongo --> E
    E --> Bundle[web/demo via sync_demo.py]
    Bundle --> App[Flask app]
    Shop[Shop owner: CSV / stock counts] --> App
    App --> DB[(Private accounts / aggregates / inventory)]
    App --> UI[Authenticated pages]
```

The benchmark is **not** live Spark inference. The UI loads the committed measured JSON + parsed Hive output snapshots; the distributed job is still run separately using the original repository instructions. A small shop import uses bounded local descriptive analysis, not distributed Spark execution. Benchmark models are not automatically retrained for new stores; no individual customer predictions are fabricated.

After a fresh validated Spark/Hive run, refresh the web bundle from repository root:

```sh
python web/sync_demo.py artifacts
```

The committed bundle was generated from `docs/results`. Rebuild/redeploy after refreshing. The original `dashboard/` and numbered pipeline remain unchanged.

## Deployment

For Vercel, select the **web** root directory, Flask framework, and default install/build settings rather than the previous static dashboard settings. The `app.py` is the Python entrypoint. Configure a durable PostgreSQL `DATABASE_URL` and random `SECRET_KEY` in the provider environment, and enable HTTPS. PostgreSQL is initialized with the application tables on startup. Do not use SQLite in serverless hosting: its filesystem is ephemeral. The public home page offers sign-in and registration. Without a database, both account screens explain that private accounts are unavailable; visitors can deliberately open published historical analytics via the home page or account screens. Private routes and mutations remain blocked, and no fake or ephemeral accounts are created. Set `DATABASE_URL` (or `POSTGRES_URL`) and `SECRET_KEY` and redeploy to enable private shop workspaces. A database configured without a signing secret still returns a setup error. Hosted upload limits may be below Docker's 10 MB limit; for larger imports use Docker or a future object-storage ingest flow.

The included Docker service packages the **web application** only; it does not automatically provision the separate Hadoop/Hive/Spark lab cluster. Existing lab setup is documented in the root README. SQLite Docker deployment is for a single instance; use PostgreSQL for multiple instances.

## Testing

```sh
cd web
python -m unittest discover -s tests -v
```

Tests cover registration, login, CSRF, source switching, filtering, CSV upload, exports and tenant inventory isolation.

## Scope and production hardening

Passwords are salted and hashed with Werkzeug, CSRF tokens protect state-changing forms, and queries are parameterized and scoped to authenticated users. HTTPS cookies are enabled on Vercel or with `COOKIE_SECURE=1`. Before a public commercial rollout, add email verification/password reset, managed login rate limits, monitoring, backups and retention controls, database migrations, and a load-tested asynchronous distributed ingest path. This is a functioning project-level application, not a certified production service.
