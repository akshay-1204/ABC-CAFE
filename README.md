# Chill Chapter Cafe

A single FastAPI service serves the cafe POS, admin workspace and optional QR guest ordering. It uses SQLAlchemy 2.x, psycopg and Neon PostgreSQL. No customer accounts, OTP or passwords are created.

## Local setup

Use Python 3.12 and create a virtual environment.

    python -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install -r requirements.txt

Keep your existing .env. For a new installation, copy .env.example to .env and enter your Neon DATABASE_URL and a strong SESSION_SECRET. Do not commit secrets. Set PUBLIC_BASE_URL to the laptop LAN origin for phone testing or the public HTTPS origin for Render. For QR generation, set it to a reachable LAN or public origin, not localhost or 127.0.0.1. For this laptop, the local non-secret setting is PUBLIC_BASE_URL=http://192.168.1.41:8000. Update it if the LAN IP changes. Keep SESSION_SECRET stable because it signs sessions and QR links.

    uvicorn app.main:app --host 0.0.0.0 --port 8000

### Local mobile QR troubleshooting

1. Join the same trusted Wi-Fi on the laptop and phone (not an isolated guest Wi-Fi). In PowerShell, run `ipconfig` and check the Wi-Fi IPv4 address. This laptop currently uses 192.168.1.41.
2. From D:\Chill_Chapter_Cafe, activate .venv and start with `uvicorn app.main:app --host 0.0.0.0 --port 8000`. Do not use the default loopback-only binding for phone testing.
3. Confirm .env contains `PUBLIC_BASE_URL=http://192.168.1.41:8000`. If Wi-Fi IP changes, update only that setting, restart Uvicorn and regenerate QR codes. Keep SESSION_SECRET unchanged.
4. In Windows Security > Firewall & network protection > Allow an app through firewall, allow Python/Uvicorn on Private networks only. Do not disable the firewall. Check `netstat -ano | findstr :8000` for an active 0.0.0.0:8000 listener.
5. On the phone, open http://192.168.1.41:8000/health first, then the complete signed QR URL copied from Tables > QR code. The root and order page require no admin login. If the health URL fails, check server startup, IP, firewall and router client/AP isolation. Disable mobile data or VPN temporarily if it interferes with LAN routing.
6. Scan the QR using the phone camera; verify menu loads, and use the browser network view if available to check /api/guest/menu with the signed query. A modified table ID or token must return 403.

The local browser can also open http://127.0.0.1:8000/, but QR links always use the configured reachable origin, include table_id and a signed token, and open /order directly. The public root / is separate from /admin. Don't use a production database for test orders; see isolated verification below.

## Database and safety

DATABASE_URL is mandatory and must be PostgreSQL using psycopg. There is no automatic SQLite fallback. The TESTING=true switch permits an explicitly supplied SQLite URL for isolated automated tests only. Never set TESTING on Render.

Startup verifies the database is neondb, uses public schema, creates missing tables and adds missing order columns idempotently. It does not drop tables or delete records. Existing admin accounts are preserved. A setup marker prevents a second admin. The first admin is created at /admin. Back up Neon before deploying schema changes. Existing timestamp columns without a timezone are interpreted as UTC.

## Client workflow

- Open Admin, sign in and use Billing to select a table or Parcel, add items, enter a name and leave payment Unpaid until an actual Online or Offline payment is received. Phone and kitchen notes are optional.
- Save sends the bill to Kitchen. Print Bill opens the browser print dialog with a 76 mm receipt. Reprint from Dashboard or Reports.
- Manage categories, menu availability, prices and images in Menu. Manage tables and print or download QR codes in Tables.
- Guests scan a table QR and order without registration. Payment starts Pending. Kitchen staff update preparation status and record Online or Offline separately.
- Reports supports daily, weekly, monthly and custom ranges. CSV includes non-voided bill and payment details only.
- To correct a duplicate, choose Void Bill in Billing, Kitchen or Reports (also available from bill details/reprint). Review the bill ID, customer, table, total and payment; enter a short reason (default Duplicate bill) and confirm. A void preserves the original order, UUID, display number, items and amount. Pending payment becomes Cancelled; paid orders retain the original Online/Offline method for audit. Voiding does **not** issue a refund; handle any real-world refund separately. Voided bills cannot be paid or returned to Kitchen. Archived bills remain read-only.
- The Voided Bills page records reason, admin username, original status/payment/amount and India-time timestamp. Legacy cancellations without an audit record are shown with unavailable metadata, not invented values. Cancelled count and amount are separate metrics for the original bill creation date; they never count toward revenue, payment totals, sales counts or CSV.
- Startup creates the new `order_voids` table with a unique primary key referencing each order, using the existing transactional `create_all` mechanism (no Alembic, no drop or deletion, no backfill of fabricated void metadata). No existing order columns need to change.
- In Archive, download the full monthly CSV, verify the saved file, then confirm archive. Archived records remain available in reports and are excluded from active dashboard totals. Non-cancelled unpaid orders must be settled before archiving.

## Render

Create one Python Web Service from the repository. Build command

    pip install -r requirements.txt

Start command

    uvicorn app.main:app --host 0.0.0.0 --port $PORT

Set DATABASE_URL to the Neon connection string with SSL, SESSION_SECRET to the existing strong secret, and PUBLIC_BASE_URL to the actual deployed Render HTTPS origin (not the local LAN value). When RENDER=true, RENDER_EXTERNAL_URL is accepted as the fallback if an explicit valid HTTPS origin is absent. Production never generates a QR using HTTP or private/loopback IPs. Set UPLOAD_DIR to a directory on a persistent disk if using uploaded menu images. Render service files are otherwise ephemeral. **Render Health Check Path: /health.** A healthy GET returns HTTP 200 with {"status":"ok","database":"ok"} after a lightweight SELECT 1; a database failure returns HTTP 503 with a generic status only. There is no application background polling. Render supplies PORT. Never set TESTING=true in production.

### Owner notifications (Render Dashboard, not application code)

Open workspace Integrations > Notifications, choose Email and enable failure notifications (failed deploy, unhealthy service, and supported usage warnings such as persistent disk usage above 80%). Review Billing/Usage settings for applicable plan-limit warnings. Enable All notifications and connect Slack for service recovery: Render's documented service recovery event is currently Slack-only, not email. The owner should verify the configured recipients and available events before launch. See https://render.com/docs/notifications and https://render.com/docs/health-checks.

Use the actual HTTPS Render service origin for PUBLIC_BASE_URL (for example https://<actual-render-service>.onrender.com); regenerate table QRs after deployment. Do not retain the local LAN URL on Render.

## Verification

This project transfer deliberately excludes the source test suite and source verification reports. Use the existing D: tests if present, and run fresh checks against an isolated database. Do not use the configured Neon database for smoke tests: startup may create tables and backfill legacy order IDs.

For an isolated local run in a separate PowerShell process, explicitly override DATABASE_URL, TESTING, SESSION_SECRET and UPLOAD_DIR with disposable local values. This leaves the production .env unchanged:

    $env:TESTING = 'true'
    $env:DATABASE_URL = 'sqlite:///./tmp_verify.sqlite3'
    $env:SESSION_SECRET = 'temporary-local-verification-only'
    $env:UPLOAD_DIR = 'tmp_uploads'
    $env:PUBLIC_BASE_URL = 'http://192.168.1.41:8000'
    python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

Run the original D-project regression checks (no source tests transferred):

    python -B tests/verify_project.py
    node tests/verify_frontend.js
    python -B tests/verify_void_health.py

To test the actual LAN interface on port 8000 (stop any other server first), add --lan to verify_void_health.py. This is a laptop-side HTTP test, not a physical phone scan.

For production-like concurrency verification, the optional PostgreSQL mode initializes a **new local cluster**; it never uses the configured Neon connection:

    python -B tests/verify_project.py --postgres-bin "C:\Program Files\PostgreSQL\18\bin"
    python -B tests/verify_void_health.py --postgres-bin "C:\Program Files\PostgreSQL\18\bin"

Use a real LAN or public origin when testing a phone scan. Restart with the original environment after verification only when approved to perform the database migration.

## Git

Do not commit `.env`, credentials, local databases, virtual environments or private uploads. Git initialization and the first commit require owner review and approval.
