# Sanctum

**A personal strategic sanctuary for a first-year engineering student**: money, study, tasks, focus, habits, goals and reflection in one calm, phone-first web app. Built with Python, Django and PostgreSQL on top of **PFMS**, a local-first personal finance core with a double-entry ledger.

The identity draws on themes from the Mahabharata and the Gita (Karma Yoga, Viveka, Samatvam, Indriya Nigraha, Abhyasa, Vairagya) as practical reasoning: no religious pressure, no shame and no belief required. All visuals are original: midnight blue, indigo, antique gold, ivory and peacock green, with feather, flute, mandala and palace-silhouette motifs.

## Contents

- [Modules](#modules)
- [Getting started](#getting-started)
- [Deploying to Vercel](#deploying-to-vercel)
- [VTOP academic sync](#vtop-academic-sync)
- [Architecture and design decisions](#architecture-and-design-decisions)
- [Testing and verified figures](#testing-and-verified-figures)
- [Project structure](#project-structure)
- [Roadmap](#roadmap)

## Modules

| Module | Route | Purpose |
|---|---|---|
| Sanctuary | `/` | Today's three priorities, focus ring, safe-to-spend, insights, practices and upcoming deadlines |
| Karma | `/karma/` | Tasks weighted by importance, a weekly planner and an offline-capable focus timer |
| Vidya | `/vidya/` | Courses, weighted assessments, "needed average" maths and spaced recall (1/3/7/14/30/60 days) |
| Artha | `/artha/` | The PFMS ledger, plus budget envelopes, a pay-yourself-first plan, wealth projection and investing lessons |
| Abhyasa | `/abhyasa/` | Forgiving practices ("never miss twice") and an urge log with a ten-minute pause and trigger patterns |
| Sankalpa | `/sankalpa/` | Ambitions with milestones, measurable metrics and an achievement screen |
| Smriti | `/smriti/` | Evening review (action, attachment, learning, tomorrow), mood and energy |
| Margdarshak | `/margdarshak/` | A rule-based mentor that reasons from your own records. It uses no external AI, and says so on the page |
| Insight, Calendar, Notices | `/insight/`, `/calendar/`, `/notifications/` | Server-rendered SVG analytics, timetable and deadlines, and de-duplicated in-app notices |
| VTOP sync | `/vtop/` | Import timetable, attendance, marks, exams and grades from VIT's VTOP portal (see below) |

### Finance core (PFMS)

| Screen | Route | Purpose |
|---|---|---|
| Home | `/artha/` | Safe to spend today, this month's savings rate, emergency months covered, net IOUs and net worth |
| Add a spend | `/add/` | Type an amount and tap a category to post it in one tap; Cash/UPI/Bank chips, one-tap repeats and immediate Undo |
| Money in | `/money-in/` | Records income and moves your savings share to Savings first (pay yourself first) |
| History | `/transactions/` | Every transaction. Simple spends can be edited (with an audit trail) and anything can be voided; nothing is ever deleted |
| Friends | `/friends/` | Split bills equally, see who owes whom, copy a plain-text reminder and record paybacks |
| Habits | `/habits/` | Each habit or subscription as a monthly cost and its 5-, 10- and 20-year opportunity cost, nominal and in today's money; includes a purchase checker |
| Accounts | `/accounts/` | Balances, net worth, a ledger check, transfers and new accounts |
| Settings | `/settings/` | Savings share, expected return, inflation, reserve months, opportunity-cost threshold (₹500 by default) and theme |

### Platform features

- **Design system:** `static/css/tokens.css` (colour, type, space, motion), `app.css` (components) and `cinema.css` (atmosphere, onboarding, gate, loader). Light and dark themes; both `prefers-reduced-motion` and a profile switch stop all motion. No external fonts, libraries or images.
- **Offline support:** a service worker caches the app shell and visited pages (cleared on sign-out); focus sessions queue on the device and sync later.
- **Your data:** `/settings/data/` exports everything as JSON and transactions as CSV, restores non-ledger data atomically, and erases data on request.

## Getting started

### Requirements

- Python 3.11 or newer
- PostgreSQL 14 or newer (SQLite is not supported; see [Double entry](#architecture-and-design-decisions))

### Local setup

```bash
# 1. Database (once)
sudo -u postgres psql -c "CREATE USER pfms WITH PASSWORD 'pfms' CREATEDB;"
sudo -u postgres createdb -O pfms pfms
#    On Windows, run the same SQL in pgAdmin or psql as the postgres user.

# 2. Python environment
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 3. Configuration
cp .env.example .env                 # then set PFMS_SECRET_KEY and the database password
set -a; . ./.env; set +a             # PowerShell: set each variable with $env:NAME="value"

# 4. Schema, demo data and tests
python manage.py migrate
python manage.py seed_demo           # prints a one-time password for the user "demo"
python manage.py seed_sanctum        # fills the Sanctum modules for the demo user
pytest

# 5. Run
python manage.py runserver           # http://127.0.0.1:8000
```

Create your own login with `python manage.py createsuperuser`; default accounts and categories are provisioned the first time you open the site. The admin back office is at `/admin/`. Use `python manage.py seed_demo --reset` to rebuild the demo user, optionally with `--password`.

### Configuration

| Variable | Purpose |
|---|---|
| `PFMS_SECRET_KEY` | Django secret key (required) |
| `PFMS_DEBUG` | `1` for development, `0` to hide error details |
| `PFMS_ALLOWED_HOSTS` | Comma-separated host names |
| `PFMS_DB_NAME`, `PFMS_DB_USER`, `PFMS_DB_PASSWORD`, `PFMS_DB_HOST`, `PFMS_DB_PORT` | Local PostgreSQL connection |
| `DATABASE_URL` (or `POSTGRES_URL`) | Takes precedence over the `PFMS_DB_*` settings; set automatically by Neon on Vercel |
| `PFMS_SIGNUP` | `closed` to stop new sign-ups |
| `PFMS_SIGNUP_CODE` | Require an invite code to sign up |
| `PFMS_SIGNUP_PER_HOUR` | Site-wide sign-up limit per hour (default 30) |
| `PFMS_RECOVERY_CODE` | Temporarily unlocks `/recover/` for password recovery (16+ characters) |
| `PFMS_VTOP_PAGES` | JSON override for VTOP data-page addresses |

### Using it from your phone on a local network

1. Connect the phone and laptop to the same Wi-Fi. If the network isolates devices (common on hostel and campus networks), use the phone's hotspot instead.
2. Find the laptop's address (`ipconfig` on Windows, `ip addr` or `ifconfig` on Linux and macOS), for example `192.168.1.23`.
3. Add it to `PFMS_ALLOWED_HOSTS`, for example `localhost,127.0.0.1,192.168.1.23`.
4. Start the server on the network:
   ```bash
   PFMS_DEBUG=0 python manage.py runserver 0.0.0.0:8000 --insecure
   ```
   `PFMS_DEBUG=0` hides internals on error pages; `--insecure` lets `runserver` serve static files with debug off.
5. Open `http://192.168.1.23:8000` on the phone and choose **Add to Home screen**.

The local connection is plain HTTP, so use it only on networks you trust. Your data stays in PostgreSQL on your laptop.

## Deploying to Vercel

Vercel detects Django automatically. Each build runs `collectstatic` and then `python manage.py vercel_build`, which applies migrations. Functions run in Mumbai (`bom1`, set in `vercel.json`).

1. **Push the code to a private GitHub repository**, excluding `.env`.
2. **Import it into Vercel:** *Add New → Project*, then select the repository. The framework is detected as Django.
3. **Add `PFMS_SECRET_KEY`** under *Environment Variables* before the first deploy, marked *Sensitive*. Generate one with:
   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(50))"
   ```
   The first build reports "No DATABASE_URL yet"; this is expected. Without the key the build still passes, but every page shows "PFMS is deployed but not configured yet".
4. **Add a database:** *Storage → Create Database → Neon* (free plan), choose an Asia region (Singapore or Mumbai) and connect it to Production and Preview. This sets `DATABASE_URL`.
5. **Redeploy** (*Deployments → ⋯ → Redeploy*). The build log should end with "Database is up to date."
6. **Create your account immediately** at `https://<your-project>.vercel.app/signup/`. The first account on an installation also administers it. Use a strong password (10+ characters).
7. On your phone, open the site and choose **Add to Home screen**.

Every later push redeploys automatically and runs any new migrations.

**Sign-ups.** By default anyone with the link can create an account, and each account's data is fully isolated. Restrict this with `PFMS_SIGNUP`, `PFMS_SIGNUP_CODE` and `PFMS_SIGNUP_PER_HOUR`.

**Account recovery.** There is no email. To recover a username or password, set `PFMS_RECOVERY_CODE`, redeploy, open `/recover/`, enter the phrase, pick your username and set a new password; then delete the variable and redeploy to lock the page again. With shell access, `python manage.py changepassword <username>` also works.

**Hosted security.** Data lives in Neon PostgreSQL, reached over TLS. Passwords are stored only as Argon2 hashes, cookies are HTTPS-only and every page requires sign-in. The double-entry trigger works the same on Neon. There is currently no limit on login attempts, so use a long password.

## VTOP academic sync

The website **never contacts VTOP and never receives a VTOP password, cookie or session.** VTOP serves Google reCAPTCHA to data-centre IP addresses (such as Vercel's), which cannot be solved or relayed outside VTOP's own page. A server-side login is therefore impossible, and it would also send your password to the backend, which this integration is designed never to do. Data comes in by paste or upload, or through a companion tool you run on your own device.

### Paste or upload (recommended, works on any device)

On *VTOP → Import now*:

1. Sign in to VTOP in another tab as usual.
2. Open the page you need: Time Table, Attendance, Marks, Exam Schedule or Grades.
3. Select and copy the table, or save the page (*⋮ → Share / Save page*) and upload the `.html` file or a CSV.
4. Paste or upload it into Sanctum, review the preview and confirm. Sanctum recognises which page it is.

### Signing in from your own device

On a residential IP address VTOP shows its older picture CAPTCHA instead of reCAPTCHA, so a login can work when it runs from **your** device. Your password and VTOP session never leave your machine.

| Method | Runs on | How it works |
|---|---|---|
| `vtop_pull` | Any device with Python (including Termux) | `python manage.py vtop_pull --user <you>` signs in from your device. It reads the username with `input` and the password with `getpass` (never stored), shows the picture CAPTCHA for you to type, fetches each page you allow, applies the data to the same database as the site (set `DATABASE_URL`) and logs out. `--apply-safe` applies non-conflicting rows immediately; otherwise everything is staged for review. It stops with guidance if VTOP shows reCAPTCHA. |
| `vtop_connect` | A computer with Chromium | Opens VTOP in a visible window; you log in yourself, and it reads each page you open. |
| Capture bookmarklet | Any desktop browser | Reads the tables on the VTOP page you are viewing and passes them to Sanctum through your own browser. |

**Saved login (optional).** `vtop_pull --save` stores your VTOP login **on your device only**, encrypted with AES-256-GCM under a passphrase (PBKDF2, 200,000 iterations) in `~/.sanctum/vtop-credentials.enc` with file mode `0600`. Later runs ask only for the passphrase and the CAPTCHA. `--forget` deletes it. Credentials never reach any server.

### Import pipeline

1. **Recognise** each table by its headers: attendance, marks, exams, assignments, courses, timetable grid, grades, calendar and announcements.
2. **Validate** values (attended ≤ total, scored ≤ maximum, plausible dates). Only recognised columns are kept; the raw input is discarded.
3. **Preview** new, changed, unchanged and **conflicting** rows; for each conflict with your own entries choose *Use VTOP* or *Keep mine*.
4. **Apply.** Records carry their provenance (`vtop` or `you`), and derived figures are marked as estimates. Imports are rate-limited (40 per 10 minutes), duplicates are dropped, and re-importing the same page changes nothing.

Imported data feeds the calendar and the Sanctuary (classes), assessments (exams and deadlines), optional tasks for assignments, attendance history, workload, revision suggestions, GPA from published grades, and the mentor's attendance answers. **Attendance projections** ("you can miss N" or "attend the next N") appear only after you confirm the minimum attendance rule under Permissions, because the rule and its exemptions come from the academic regulations, not the portal. **Disconnect** keeps or erases VTOP-sourced records; your own entries are never touched.

### Limitations

VIT publishes no API, so the login form and data pages are located by their structure, and the data-page addresses are defaults in `sanctum/vtop/portal.py` (overridable with `PFMS_VTOP_PAGES`). **The integration has not been tested against the live portal**, which could not be reached from the build environment; `vtop_pull` and the parser are tested against a mock VTOP fixture (`tests/test_vtop_portal.py`). If a step does not match, `vtop_pull` prints a structure-only diagnostic (addresses, field names and table headings, never your data) so the parser can be corrected.

## Architecture and design decisions

**Money.** Money is stored as `BIGINT` paise in columns named `<field>_paise` (for example `transaction_lines.amount_paise`), so raw SQL is never ambiguous. In Python, money is a `Decimal` of rupees. `MoneyField` rejects floats and rejects sub-paisa precision on save, so nothing is rounded silently; code must call `round_money()` (half-up) at posting time. All arithmetic runs in one context: 40 significant digits, `ROUND_HALF_UP`, with traps on invalid operations, division by zero and overflow.

**Rates.** Rates are stored as fractions in `NUMERIC(14,10)` (10% is `0.1000000000`). Annual rates are effective rates, and the monthly rate is always `(1+R)^(1/12) − 1`.

**Double entry.** Every transaction has two or more lines; debits are positive and credits negative. A PostgreSQL **deferred constraint trigger** checks every transaction at commit: its lines must sum to zero paise, and every account must belong to the transaction's owner. No code path, including the admin and raw SQL, can commit an unbalanced ledger, while lines inside one `atomic()` block may be written in any order. This is why the project is PostgreSQL-only.

**Rounding.** Every function in `core/finance.py` returns full precision; values are rounded only for display or when posted. The exception is `amortization_schedule`, whose rows are real payments: they are rounded to paise, and the final payment absorbs the remainder so the balance ends at exactly 0.00.

**XIRR.** Newton's method is tried first, then bisection. If neither converges, `XirrError` is raised rather than returning a guess.

**Passwords.** Hashed with Argon2 via `argon2-cffi`. PBKDF2 is listed second only so Django can read and upgrade older hashes.

**Protected history.** Accounts and categories used by a transaction cannot be deleted while it exists (`RESTRICT`), and the audit log keeps the transaction ID even if a transaction row is later removed.

**Safe to spend today** = (cash + bank + UPI at the start of today − savings not yet moved − planned bills) ÷ days until the next expected income. Because the savings share is moved as soon as income arrives, "savings not yet moved" is normally ₹0. The headline figure is that daily amount minus what you have already spent today; it goes negative when you overspend, and the app says so plainly.

### Dependencies

All free and open source; no paid APIs.

| Package | Purpose |
|---|---|
| Django | Web framework |
| psycopg | PostgreSQL driver |
| argon2-cffi | Argon2 password hashing |
| cryptography | AES-256-GCM encryption for the on-device VTOP credential vault |
| requests | HTTP client for the on-device VTOP sync |
| pytest, pytest-django | Test suite |

## Testing and verified figures

```bash
pytest
```

The suite covers the money type and financial maths, the PostgreSQL schema, constraints and trigger, the ledger, every page (including user isolation), the Sanctum modules and the VTOP parser and portal flow against a mock fixture.

The tests reproduce the specification's starting numbers exactly:

| Check | Value |
|---|---|
| Monthly surplus | 300.00 |
| Savings rate | 20.0000% |
| Monthly rate r | 0.0079741404 |
| FV after 10 years (500 now + 300/month) | 61256.03 |
| …in today's money | 34205.05 |
| Emergency reserve covers | 0.4167 months |
| 3-month reserve target | 3600.00 |
| Exact doubling time | 7.2725 years |
| ₹10/day habit → per month | 304.17 |
| …invested for 10 years | 60791.92 |

60791.92 is correct only when the unrounded monthly figure (304.1666…) is compounded; compounding the displayed 304.17 gives 60792.59. The test `test_habit_needs_full_precision_not_rounded_monthly` records this, which is why intermediate steps keep full precision.

**Demo data.** `seed_demo` builds last month from these numbers (₹1,500.00 in, ₹150.00 saved first, ₹1,200.00 spent, a 20% savings rate) and this month with another ₹1,500.00 in, a few days of canteen and snack spending, and a ₹600 pizza bill split three ways. Savings total ₹500.00, covering 0.4167 months of spending against a ₹3,600.00 target.

## Project structure

```text
manage.py
requirements.txt, pyproject.toml   dependencies and the Vercel build step
vercel.json                        region (bom1) and build settings
.env.example                       local configuration template
config/
  settings.py                      PostgreSQL or DATABASE_URL, Argon2, HTTPS settings on Vercel
  dburl.py                         parses DATABASE_URL without an extra package
  urls.py                          all routes
core/                              PFMS finance core
  money.py                         Decimal context, paise <-> rupees, ₹ formatting
  finance.py                       FV, real value, EMI/amortisation, XIRR, DCF, reserve, habits
  fields.py                        MoneyField (BIGINT paise), RateField (NUMERIC(14,10))
  ledger.py                        the only code that writes transactions; balances, void and audited edit
  dashboard.py                     home and habits figures
  provision.py                     default accounts, categories and rules for new users
  models.py, forms.py, views.py
  migrations/0002_ledger_balance_trigger.py   double entry enforced by PostgreSQL
  management/commands/             seed_demo, vercel_build
sanctum/                           Sanctum modules
  views.py, forms.py, engine.py    modules, mentor rules and insights
  finance_extra.py, charts.py      budgets, wealth projection, SVG charts
  grades.py, backup.py
  vtop/                            VTOP import: parser, portal client, credential vault, views
  management/commands/             seed_sanctum, vtop_pull, vtop_connect
templates/                         page templates
static/                            CSS design system, service worker assets, images
tests/                             pytest suite
```

### Optional watermark

If `static/img/akilamana_watermark.jpg` exists, every page shows the akilamana logo faintly behind the content (inverted in dark mode). Copy `AKILAMANA_watermark_45deg_white.jpg` to that path to enable it.

## Roadmap

From the original PFMS staged plan, the items below do not yet have screens. Several already have database tables.

- Semester budgets with rollover, and an emergency-reserve plan
- A borrowing guard with payoff order
- A SIP log with XIRR and projections
- Net-worth snapshots with a chart, and a monthly letter
- Bank CSV import
- Encrypted export and backup
- Rate limiting on login attempts
