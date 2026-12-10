# Sanctum: a personal strategic sanctuary (built on PFMS)

One calm, cinematic place for a first-year engineering student's money, study, tasks, focus, habits, goals and reflection.
The identity draws on the Mahabharata and Gita themes (Karma Yoga, Viveka, Samatvam, Indriya Nigraha, Abhyasa, Vairagya) as
practical reasoning: no religious pressure, no shame, no belief required. Visuals are original: midnight blue, indigo, antique gold,
ivory and peacock green, with feather, flute, mandala and palace-silhouette motifs.

| Module | Route | What it does |
|---|---|---|
| Sanctuary | `/` | Today's three, focus ring, safe-to-spend, insights, practices, upcoming deadlines |
| Karma | `/karma/` | Tasks weighted by how much they matter, weekly planner, focus timer (works offline) |
| Vidya | `/vidya/` | Courses, weighted assessments, needed-average maths, spaced recall (1/3/7/14/30/60 days) |
| Artha | `/artha/` | The original ledger, plus budget envelopes, pay-yourself-first plan, wealth projection, investing lessons |
| Abhyasa | `/abhyasa/` | Forgiving practices ("never miss twice"), urge log with ten-minute pause and trigger patterns |
| Sankalpa | `/sankalpa/` | Ambitions with milestones and measurable metrics, achievement screen |
| Smriti | `/smriti/` | Evening review (action, attachment, learning, tomorrow), mood and energy |
| Margdarshak | `/margdarshak/` | Rule-based mentor that reasons from your own records. No external AI; it says so on the page |
| Insight, Calendar, Notices | `/insight/` `/calendar/` `/notifications/` | Analytics as server-side SVG, timetable and deadlines, de-duplicated in-app notices |

**Design system:** `static/css/tokens.css` (colour, type, space, motion), `app.css` (components), `cinema.css` (atmosphere, onboarding, gate, loader).
Dark and light themes, `prefers-reduced-motion` and a profile switch both stop all motion. No external fonts, libraries or images.
**Offline:** a service worker caches the shell and visited pages (cleared on sign out); focus sessions queue on the device and sync later.
**Data:** `/settings/data/` exports everything as JSON, transactions as CSV, restores non-ledger data atomically, and erases it on request.
`python manage.py seed_demo && python manage.py seed_sanctum` fills a demo user. Run `pytest` for the full suite.

## VTOP: academic sync (`/vtop/`)

The website **never contacts VTOP and never receives a VTOP password, cookie or session.** VTOP serves Google's
reCAPTCHA to data-centre IPs (such as Vercel's), which cannot be solved or relayed off VTOP's own page, so a
server-side username-and-password login is impossible *and* would send your password to the backend — exactly what
this integration is built not to do. Data is brought in by paste/upload, or by a companion you run on your own device.

**Paste or upload (the main way, works on any device).** On *VTOP → Import now*:
1. Open VTOP in another tab and sign in there as usual.
2. Open the page you want: Time Table, Attendance, Marks, Exam Schedule or Grades.
3. Select the table and copy it — or save the page (⋮ → Share / Save page) and upload the `.html` or a CSV.
4. Paste or upload into Sanctum, review the preview, confirm. Repeat per page; Sanctum recognises which is which.

**Username-and-password sync — on your own device only.** A VITals-style login is possible only when it runs from
*your* device (a residential IP), where VTOP shows the old picture CAPTCHA instead of reCAPTCHA. Your password and the
VTOP session stay on your machine and never reach Sanctum's cloud.

| Method | Where | How it works |
|---|---|---|
| `vtop_pull` | Your device with Python (incl. Termux) | `python manage.py vtop_pull --user <you>` — signs in from your device, reads the VTOP username with `input` and the password with `getpass` (never written down), shows the picture CAPTCHA for you to type, fetches each page you permit, applies to the same database as the site (set `DATABASE_URL`), then logs out. Add `--apply-safe` to apply non-conflicting rows immediately; otherwise everything is staged for review. Stops with guidance if VTOP shows reCAPTCHA. **Saved login (VITals strategy):** add `--save` once to store your VTOP login on *your* device only, encrypted with AES-256-GCM under a passphrase (PBKDF2, 200k iters, `~/.sanctum/vtop-credentials.enc`, mode 0600); later runs ask only for the passphrase and the CAPTCHA. `--forget` wipes it. Credentials never reach any server. |
| `vtop_connect` | Computer with Chromium | Opens VTOP in a visible window; you log in yourself, then it reads each page you open. |
| Capture bookmark | Any desktop browser | A bookmarklet reads the tables on the VTOP page you are viewing and hands them to Sanctum through your own browser. |

VIT publishes no API, so the login form and data pages are found by their shape, and the data-page addresses are
defaults (`sanctum/vtop/portal.py`, overridable with `PFMS_VTOP_PAGES` as JSON). **Not tested against the live
portal** — it could not be reached from where this was built; `vtop_pull` and the parser are tested only against a
mock VTOP fixture (`tests/test_vtop_portal.py`). If a step does not match, `vtop_pull` prints a structure-only
diagnostic (addresses, field names, table headings — never your data) so the parser can be fixed.

**Pipeline:** tables → header recognition (attendance, marks, exams, assignments, courses, timetable grid, grades, calendar,
announcements) → validation (attended ≤ total, scored ≤ max, plausible dates) → only recognised columns are kept, and the raw input
is discarded → a preview showing new, changed, unchanged and **conflicts** with your own entries (choose *Use VTOP* or *Keep mine*)
→ apply. Records carry provenance (`vtop` or `you`), and calculations are marked `estimate`. Imports are rate-limited
(40 per 10 minutes), duplicate rows are dropped, and re-importing the same page changes nothing.

**What it feeds:** classes in the calendar and on the Sanctuary, exams and deadlines as assessments, optional tasks for
assignments, attendance history, workload, revision-session suggestions, GPA from published grades, mentor answers about attendance.
**Attendance projections** ("can miss N" or "attend the next N") only appear once you confirm the minimum in Permissions, because the
rule and its exemptions come from the academic regulations, not from the portal. **Disconnect** keeps or erases VTOP-sourced records;
your own entries are never touched.

---

# PFMS: Personal Finance Management System (the finance core)

A free, local-first money tracker for a hostel student. It is built with Python, Django and PostgreSQL.

It is a phone-first website that runs on your own computer, and you open it from your phone.
It covers the schema, money type and maths (Stage 1), plus the ledger and these screens:

| Page | What it does |
|---|---|
| Home | Safe to spend today, this month's savings rate, emergency months covered, net IOUs, net worth, a big **+ Add a spend** button |
| Add a spend | Type the amount, then tap a category: one tap posts it. Cash/UPI/Bank chips, one-tap repeats of your frequent spends, Undo right after |
| Money in | Records an inflow and moves your savings share to Savings first (pay yourself first) |
| History | Every transaction. Edit a simple spend (the before/after goes in the edit history) or void anything (nothing is ever deleted) |
| Friends | Split a bill equally, see who owes whom, copy a plain-text reminder, record a payback |
| Habits | Each habit or subscription as a monthly cost and what it would grow to in 5, 10 and 20 years, in nominal terms and in today's money. Also a purchase checker |
| Accounts | Balances, net worth, ledger check, move money, add an account |
| Settings | Savings share, expected return, inflation, reserve months, the opportunity-cost threshold, theme (light/dark/follow phone) |

Any spend at or above your threshold (₹500 by default) shows what that money would grow to if invested.

## File tree

```
pfms/
├── manage.py
├── requirements.txt
├── pytest.ini
├── pyproject.toml           # dependencies and the Vercel build step
├── vercel.json              # runs in Mumbai (bom1)
├── .vercelignore
├── .env.example
├── config/
│   ├── settings.py          # PostgreSQL (or DATABASE_URL), Argon2, HTTPS settings on Vercel
│   ├── dburl.py             # reads Neon's DATABASE_URL without an extra package
│   ├── urls.py              # /admin only, for now
│   └── wsgi.py
├── core/
│   ├── money.py             # Decimal context (ROUND_HALF_UP), paise <-> rupees, ₹ formatting
│   ├── finance.py           # FV, real value, EMI/amortisation, XIRR, DCF, reserve, habits
│   ├── fields.py            # MoneyField (BIGINT paise), RateField (NUMERIC(14,10))
│   ├── models.py            # all tables
│   ├── ledger.py            # the only code that writes transactions; balances; void and edit with audit
│   ├── dashboard.py         # numbers for the home and habits screens
│   ├── provision.py         # default accounts, categories and rules for a new user
│   ├── forms.py, views.py   # the screens
│   ├── context.py           # theme for every page
│   ├── templatetags/pfms.py # ₹ formatting (half-up, Indian grouping)
│   ├── starting_numbers.py  # your numbers: seed data and test fixtures
│   ├── admin.py
│   ├── migrations/
│   │   ├── 0001_initial.py
│   │   └── 0002_ledger_balance_trigger.py   # double-entry enforced by PostgreSQL
│   └── management/commands/seed_demo.py
├── templates/               # base, login, and one template per screen
├── static/
│   ├── css/app.css          # phone-first, dark mode, no external fonts or libraries
│   └── img/                 # put akilamana_watermark.jpg here (see below)
└── tests/
    ├── test_starting_numbers.py   # the values from spec section 3
    ├── test_money.py
    ├── test_finance.py
    ├── test_schema.py             # PostgreSQL constraints, trigger, seed
    ├── test_ledger.py             # posting, pay-yourself-first, void, edit audit, home numbers
    └── test_views.py              # every page, quick add, splits, settings, user isolation
```

## Run it locally

You need Python 3.11 or newer and PostgreSQL 14 or newer. Both are free.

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
cp .env.example .env                 # then edit PFMS_SECRET_KEY and the DB password
set -a; . ./.env; set +a             # Windows PowerShell: set each variable with $env:NAME="value"

# 4. Tables, demo data, tests
python manage.py migrate
python manage.py seed_demo           # prints a one-time password for user "demo"
pytest                               # 119 tests

# 5. Open the website
python manage.py runserver           # http://127.0.0.1:8000  (sign in as demo)
```

For your own data, create a login with `python manage.py createsuperuser`. Your accounts and categories are set up the first time you open the site.
The admin back office is at `/admin/`.

## Use it on your phone

1. Connect your phone and laptop to the same Wi-Fi. Some hostel or college networks block devices from reaching each other. If yours does, turn on your phone's hotspot and connect the laptop to it.
2. Find the laptop's address: `ipconfig` on Windows, or `ip addr` / `ifconfig` on Linux and Mac. It looks like `192.168.1.23`.
3. Add that address to `PFMS_ALLOWED_HOSTS` in `.env`, for example `localhost,127.0.0.1,192.168.1.23`.
4. Start the site so the network can reach it:
   ```bash
   PFMS_DEBUG=0 python manage.py runserver 0.0.0.0:8000 --insecure
   ```
   With `PFMS_DEBUG=0`, error pages don't show internals. `--insecure` lets runserver serve the CSS when debug is off.
5. On the phone, open `http://192.168.1.23:8000` and use "Add to Home screen" so it opens like an app.

The connection inside your Wi-Fi is plain HTTP, so use it only on networks you trust.
Your data stays in PostgreSQL on your laptop and goes to no one else.

## Put it on Vercel (with your real data)

The project is ready for Vercel. Vercel detects Django on its own.
During each build it runs `collectstatic` and then `python manage.py vercel_build`, which applies migrations to your database. Functions run in Mumbai (`vercel.json`).

You need a laptop for the first steps.

1. **Put the code on GitHub.** Create a **private** repository named `pfms` and upload everything in this folder except `.env`.
   On github.com you can drag the files into "uploading an existing file".
2. **Import it into Vercel.** Go to Vercel → Add New → Project → Import `pfms`. The framework shows as Django.
3. **Add your secret key** before the first deploy. Under Environment Variables, add `PFMS_SECRET_KEY` with a long random value. You can make one with
   `python -c "import secrets; print(secrets.token_urlsafe(50))"`. Mark it Sensitive. Then click **Deploy**.
   The first build will say "No DATABASE_URL yet". That is expected.
   If you deploy without the key, the build still passes, but every page says "PFMS is deployed but not configured yet" until you add the key and redeploy.
4. **Add the database.** In the project, go to Storage → Create Database → **Neon** (free plan). Choose an Asia region (Singapore or Mumbai) and connect it to the `pfms` project for Production and Preview.
   This sets `DATABASE_URL` for you.
5. **Redeploy** from Deployments → ⋯ → Redeploy. The build log should end with "Database is up to date."
6. **Create your account right away.** Open `https://<your-project>.vercel.app/signup/` (or tap **Begin** at the end of the welcome
   screens) and choose a username and a strong password (10+ characters). The first account on an install also administers it, so do this straight after the deploy.
   **Sign-up for others:** by default anyone with the link can create their own account, and each account's data is completely separate.
   Set `PFMS_SIGNUP=closed` to stop new accounts, or `PFMS_SIGNUP_CODE=<something>` to require an invite code.
   At most `PFMS_SIGNUP_PER_HOUR` accounts (30 by default) can be created per hour across the site.
   **Forgot your username or password?** There is no email, so recovery is unlocked from Vercel: add `PFMS_RECOVERY_CODE`
   (a secret phrase of 16+ characters), redeploy, open `/recover/`, enter the phrase, pick your username and set a new password.
   Then delete the variable and redeploy so the page locks again. On a laptop, `python manage.py changepassword <username>` also works.
7. On your phone, open the site and use "Add to Home screen".

Every later push to the GitHub repo redeploys automatically and runs any new migrations.

**What changes when hosted:** your data lives in Neon's PostgreSQL, reached by Vercel over TLS, instead of on your laptop.
Passwords are stored only as Argon2 hashes, cookies are HTTPS-only, and every page needs you to be signed in.
The double-entry trigger works the same on Neon. There is no limit on login attempts yet, so use a long password.

## Watermark

Every page shows the akilamana logo, faint and centred behind the content, if this file exists:
`static/img/akilamana_watermark.jpg`. Copy `AKILAMANA_watermark_45deg_white.jpg` there under that name.
In dark mode the logo is inverted so it stays faint. Until the file is added, nothing shows.

Use `python manage.py seed_demo --reset` to rebuild the demo user. You can choose its password with `--password`.

## Design decisions

**Money.** Money is stored as `BIGINT` paise. The column is named `<field>_paise`, for example `transaction_lines.amount_paise`, so raw SQL is never ambiguous. In Python, money is a `Decimal` of rupees.
`MoneyField` refuses floats. It also refuses values with sub-paisa precision when saving, so nothing is rounded silently. Code has to call `round_money()` (half-up) at posting time.
All maths runs in one context: 40 significant digits, `ROUND_HALF_UP`, and traps on invalid operations, division by zero and overflow.

**Rates.** Rates are stored as fractions in `NUMERIC(14,10)`, so 10% is stored as `0.1000000000`. Annual rates are effective rates. The monthly rate is always `(1+R)^(1/12) − 1`.

**Double entry.** Each transaction has two or more lines. A debit is positive and a credit is negative.
A PostgreSQL **deferred constraint trigger** checks every transaction at commit: its lines must sum to 0 paise, and every account must belong to the transaction's owner.
No code path can commit an unbalanced ledger, including the admin and raw SQL. Inside one `atomic()` block, lines can be written in any order.
For this reason the project is PostgreSQL-only. SQLite is not supported.

**Rounding.** Every function in `finance.py` returns full precision. Values are rounded only for display, or when they are posted. One exception is `amortization_schedule`: its rows are real payments, so they are rounded to paise, and the last payment absorbs the leftover so the balance ends at exactly 0.00.

**XIRR.** XIRR tries Newton's method first, then bisection. If neither finds an answer, it raises `XirrError` instead of returning a guess.

**Passwords.** Passwords are hashed with Argon2, using the `argon2-cffi` package. PBKDF2 is listed second only so that Django can read and upgrade old hashes.

**Rows that record history are protected.** Accounts and categories that a transaction uses cannot be deleted while it exists (`RESTRICT`). The audit log keeps the transaction id even if the transaction row is later removed.

## Your starting numbers (tests reproduce all of them)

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

**About the habit number.** 60791.92 is correct only if the unrounded monthly figure, 304.1666…, is compounded. If the displayed 304.17 is compounded instead, the result is 60792.59.
The test `test_habit_needs_full_precision_not_rounded_monthly` records this, which is why intermediate steps keep full precision.

## Dependencies (all free, open source)

| Package | Why |
|---|---|
| Django | the web framework you chose |
| psycopg | the PostgreSQL driver |
| argon2-cffi | Argon2 password hashing, as the spec requires |
| pytest, pytest-django | the tests |

No paid APIs are used. Later stages will need encrypted export and backup. I will ask before adding a library for that, for example `cryptography`.

## How "safe to spend today" is worked out

(cash + bank + UPI at the start of today − savings not yet moved − planned bills) ÷ days until your next expected money.
The savings share is moved out as soon as money arrives, so "savings not yet moved" is ₹0. Planned bills are ₹0 until budgets arrive in Stage 3.
The big number is what's left today: the daily amount minus what you have already spent today. It goes negative when you overspend, and the app says so plainly.

## Demo data

`seed_demo` builds last month from your starting numbers: ₹1,500.00 in, ₹150.00 saved first, ₹1,200.00 spent, a savings rate of 20%. This month has another ₹1,500.00 in, a few days of canteen and snacks, and a ₹600 pizza bill split three ways.
Savings come to ₹500.00, which covers 0.4167 months of spending against a target of ₹3,600.00. The tests check all of this.

## Still to come

- **Stage 3:** monthly and semester budgets with rollover, planned bills feeding safe-to-spend, the emergency reserve plan.
- **Stage 4:** borrowing guard and payoff order, SIP log with XIRR and projections, goals.
- **Stage 5:** net-worth snapshots with a chart, the monthly letter, the DCF learning corner, bank CSV import, encrypted export and backup.
