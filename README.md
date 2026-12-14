# Mini-Aladdin

An India-focused (NSE/BSE) **educational** investment-management, portfolio-analytics and
risk platform: full-stack engineering, quantitative finance, machine learning and agentic AI
in one integrated prototype.

> ⚠️ Educational prototype. Not investment advice. It never executes trades. Market data from
> Yahoo Finance (`yfinance`) is unofficial and delayed/historical, and is labelled as such.
> Inspired by the *categories* of capability in institutional platforms. No proprietary code,
> branding or interfaces are used.

**Status:** all 11 milestones complete. See [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md).

## Stack

| Layer | Technology |
|---|---|
| Frontend | React 19, TypeScript, Vite, Tailwind CSS 4, React Router, TanStack Query, Axios |
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic |
| Database | PostgreSQL 17 (including full-text search), via Docker |
| Analytics and ML | pandas, NumPy, scikit-learn, XGBoost, SHAP, Clarabel, MLflow (Redis + Celery for background jobs) |
| AI assistant | LangGraph, Google Gemini (your own free key), MCP server |

| Document | Answers |
|---|---|
| [ARCHITECTURE](docs/ARCHITECTURE.md) | How is it built, and why this way? |
| [METHODOLOGY](docs/METHODOLOGY.md) | What does each number mean and assume? |
| [DEPLOYMENT](docs/DEPLOYMENT.md) | Production, backups, restoring, updates |
| [SECURITY](SECURITY.md) | What protects what, and the known limits |
| [DATABASE_SCHEMA](docs/DATABASE_SCHEMA.md) | What is stored where? |
| [Learning notes](docs/learning/) | The ideas behind it, one note per milestone, with questions |

## Prerequisites (Windows 11)

* Python 3.12 (`py -3.12 --version`)
* Node.js 20+ (`node --version`)
* Docker Desktop, running
* Git

## Quick start: local development

From the repository root in PowerShell:

```powershell
Copy-Item .env.example .env        # then edit POSTGRES_PASSWORD (and the two URLs) and JWT_SECRET_KEY
docker compose up -d db redis      # PostgreSQL on 127.0.0.1:5432 (+ mini_aladdin_test), Redis on :6379
```

Backend (terminal 1):

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
alembic upgrade head
python -m app.cli seed-reference   # 59 NSE/BSE instruments + 4 benchmark indices (safe to re-run)
uvicorn app.main:app --reload
```

Frontend (terminal 2):

```powershell
cd frontend
npm install
npm run dev
```

| URL | What |
|---|---|
| http://localhost:5173 | Web app (Vite dev server; proxies `/api` to the backend) |
| http://127.0.0.1:8000/docs | Swagger UI (interactive API docs) |
| http://127.0.0.1:8000/api/v1/health/ready | Readiness (DB + migration revision) |

## Accounts and portfolios (Milestone 3)

Open the web app, **Create an account**, then create a portfolio and record a deposit followed by
trades. Everything except the health check needs a signed-in user.

* Holdings, cash and P&L are **replayed from the transaction ledger** (weighted-average cost).
  Entries are never edited or deleted: use **Reverse** to cancel one.
* Market value uses the latest stored close. Sync the instrument under *Market data* first;
  without a price the app shows "—" rather than guessing.
* "Sync all" (queued) needs the ADMIN role. Promote your account once from `backend/`:

```powershell
python -m app.cli set-role you@example.com ADMIN
```

In Docker: `docker compose exec backend python -m app.cli set-role you@example.com ADMIN`.

Swagger: call `POST /api/v1/auth/login`, copy `access_token`, click **Authorize**, paste it.
Portfolio endpoints: `GET/POST /api/v1/portfolios`, `GET /api/v1/portfolios/{id}/summary`,
`GET/POST /api/v1/portfolios/{id}/transactions`,
`POST /api/v1/portfolios/{id}/transactions/{txn_id}/reverse`, `GET /api/v1/portfolios/{id}/reconcile`.

## Performance and analytics (Milestone 4)

On a portfolio page, open **Performance & analytics**. The ledger is replayed one trading day at
a time (NIFTY 50 trading days) and marked at the stored closes, giving a daily value series.
From it the page shows:

* **Returns**: time-weighted (TWR, removes deposits/withdrawals), money-weighted (XIRR), CAGR
  (only for windows of a year or more), monthly and yearly returns vs the benchmark.
* **Risk**: volatility, downside deviation, Sharpe, Sortino, Calmar, maximum and average
  drawdown, rolling volatility and Sharpe (63 days).
* **Versus the benchmark**: beta, alpha, Jensen's alpha, tracking error, information and Treynor
  ratios.
* **Portfolio analysis**: per-holding contribution, asset class / sector / holding allocation,
  correlation matrix of current holdings.

A statistic that needs more history than exists shows "—" and the reason; it is never estimated.
Sync the benchmark and every holding under *Market data* first. Assumptions are settings
(`RISK_FREE_RATE_ANNUAL=0.065`, `TRADING_DAYS_PER_YEAR=252`, `ANALYTICS_MIN_OBSERVATIONS=20`, see
`.env.example`); the risk-free rate can also be changed per request on the page.

Endpoints: `GET /api/v1/portfolios/{id}/analytics/performance?start=&end=&risk_free_rate=`,
`GET /api/v1/portfolios/{id}/analytics/correlation`, `POST /api/v1/portfolios/{id}/analytics/snapshots`
(rebuilds the stored daily valuation; the worker also does this for every portfolio after the
nightly price sync).

## Risk and stress tests (Milestone 5)

On a portfolio page, open **Risk & stress tests**. Choose a horizon (1–20 trading days), how much
history to use, and the Monte Carlo distribution, then run:

* **VaR and CVaR** at 90/95/99% from three models side by side: historical simulation,
  parametric (normal) and Monte Carlo (normal or fat-tailed Student-t; the seed is stored, so a
  run can be reproduced). Each comes with its model, data window, assumptions and limitations,
  and a plain-language sentence. VaR is a threshold, not the maximum loss.
* **Where the risk comes from**: each holding's share of portfolio volatility (Euler
  decomposition, shares sum to 100%), component and standalone VaR, beta, diversification ratio,
  concentration (HHI, effective holdings, sector weights) and downside statistics.
* **Stress tests**: market falls (beta-scaled), sector and single-stock shocks, illustrative rate
  scenarios, the worst historical window, volatility ×2, correlations → 1, and custom scenarios.

Every holding needs at least `RISK_MIN_OBSERVATIONS=60` daily returns in the lookback (default
`RISK_LOOKBACK_DAYS=365`); otherwise the run is refused and the short holdings are named. Every
run is stored and can be downloaded as CSV or JSON.

Endpoints (all under `/api/v1/portfolios/{id}/risk`): `POST /var`, `GET /var/latest`,
`GET /scenarios`, `POST /stress`, `GET /runs`, `GET /runs/{run_id}`,
`GET /runs/{run_id}/export?format=csv|json`. See `docs/learning/05-risk.md`.

## Predictions: machine learning (Milestone 6)

Open **Predictions**. Two models are trained on the stored Yahoo prices of the 50 NSE stocks:

* **Volatility over the next 20 trading days**, against two naive baselines (last month's
  volatility and EWMA).
* **Will the stock beat NIFTY 50 over the next 5 trading days?**, against the base rate (always
  ≈ 50%).

Every candidate (naive baselines, a regularised linear model, XGBoost) is scored walk-forward:
trained on the past, tested on the following quarter, with a purge gap so no label overlaps the
test block. A model is **deployed only if it beats its best baseline** on that unseen data, both on
average and in more than half of the test quarters;
otherwise the page says so and shows no forecast. Features use only final end-of-day prices (a
mid-session bar stored before 18:00 IST is ignored). Stocks without a forecast are listed with
the reason.

MLflow tracks every run and versions every model (registry alias `champion` = deployed):

```powershell
docker compose up -d mlflow        # UI at http://localhost:5000 (~400 MB)
```

Train from the page (ADMIN; runs in the Celery worker) or from `backend/`:

```powershell
$env:MLFLOW_TRACKING_URI = 'http://127.0.0.1:5000'   # or add it to .env (see .env.example)
python -m app.cli train-models                       # both tasks, 2-3 minutes
python -m app.cli predict                            # refresh forecasts from the deployed models
```

The worker refreshes forecasts after the nightly price sync. Settings: `ML_MIN_TRAIN_DAYS=504`
(first training window), `ML_TEST_DAYS=63` (test quarter), `ML_RANDOM_SEED=42`.

Endpoints: `GET /api/v1/ml/tasks`, `GET /api/v1/ml/models?task=`, `GET /api/v1/ml/models/{id}`,
`GET /api/v1/ml/predictions/{volatility|outperform}?symbols=`, `POST /api/v1/ml/train` (admin,
returns a job id; poll `GET /api/v1/market-data/jobs/{task_id}`). See `docs/learning/06-ml.md`.

## Why a forecast says what it says (Milestone 7)

On the Predictions page, **Why?** next to a stock splits its forecast into the effect of each family
of inputs (the effects multiply from the model's average to exactly the forecast). **What the model
relies on** compares what the model uses (SHAP) with what improves forecasts on unseen quarters
(permutation importance). A model that failed the deploy rule gets only the overall view.

Models trained before Milestone 7 have no explanations: retrain once (Predictions page as an admin,
or `python -m app.cli train-models`). API: `GET /api/v1/ml/models/{id}/explanation` and
`GET /api/v1/ml/explanations/{task}/{symbol}`. See `docs/learning/07-explainability.md`.

## Other ways to weight the same money (Milestone 8)

A portfolio's **Optimise** page compares today's weights with equal weight, minimum variance, risk
parity and maximum Sharpe, over your holdings plus any NSE stocks you add. Limits: most and least per
stock, most per sector, turnover. Impossible limits are refused with the reason.

Estimates are shrunk (James-Stein returns, Ledoit-Wolf covariance) and shown with their errors. A
walk-forward test re-optimises every quarter using only earlier prices, charges trading costs
(default 0.15% per rupee traded) and shows what each method **promised** next to what it
**delivered**. Nothing is ever traded.

API (owner only): `POST /api/v1/portfolios/{id}/optimization`, `GET .../optimization/universe`,
`/latest`, `/runs`, `/runs/{run_group}`. See `docs/learning/08-optimisation.md`.

## AI assistant (Milestone 9)

Ask about your portfolios or the course notes on the **AI Assistant** page. The AI chooses which of
the app's calculations to run and explains the results. Every number in its answer must appear in
those results, or its wording is replaced by the app's own. It cannot record or change transactions.

**Set up** (optional; everything else works without it):

1. Create a free key at https://aistudio.google.com/apikey.
2. Put it in `.env`: `GEMINI_API_KEY=...` (never commit this file).
3. `docker compose up -d backend`

**What is sent to Google:** your question, the figures needed to answer it, portfolio names, and
matching passages from your documents. Your account name and email are removed first. On the free tier
Google may use this text to improve its products, and people may read it, so do not upload
confidential files.

**Documents:** the teaching notes are searchable by everyone; PDF, text and Markdown files you upload
(5 MB each) only by you. Search matches words, not meanings. After editing `docs/learning`, restart the
backend or run `python -m app.cli load-notes`.

**Other AI apps (MCP):** create a token under *Connect other AI apps* and copy the configuration shown
there, over HTTP (`/api/v1/mcp`) or as a local program (`python -m app.ai.mcp.server`). To reach the
HTTP endpoint under another host name, add it to `MCP_ALLOWED_HOSTS`.

See `docs/learning/09-ai-assistant.md`.

## Dashboard, reports and account (Milestone 10)

The **Dashboard** is the first page after sign-in: combined value, cash and profit, then a card per
portfolio with its return against the benchmark and its last VaR. If a holding has no price there is no
combined value, and the page says which portfolio is the cause.

**Report** (on each portfolio) downloads one report in three formats: PDF to read, Excel with a sheet
per table, or a zip of CSV files. Holdings and performance are current; VaR, stress and optimisation
are your latest saved runs, each with its date and settings, and marked if your transactions changed
since. Every format states its time, price source, method and limitations. **Download CSV** above the
transactions gives the full ledger.

**Settings**: name, password, light or dark theme, and signing out of every browser.

Endpoints: `GET /api/v1/dashboard`, and under `/api/v1/portfolios/{id}`: `GET /report?format=pdf|xlsx|csv`,
`GET /report/contents`, `GET /transactions/export`; `PATCH /api/v1/auth/me`, `POST /api/v1/auth/password`,
`POST /api/v1/auth/logout-all`. See `docs/learning/10-reports-and-the-finished-app.md`.

## Market data (Milestone 2)

Prices are **end-of-day** from Yahoo Finance via `yfinance` (unofficial, delayed, not licensed for
redistribution). A **synthetic** `demo` source works offline and is always labelled as such.

```powershell
cd backend
python -m app.cli sync ^NSEI                       # NIFTY 50 first: it defines the trading calendar
python -m app.cli sync RELIANCE.NS                 # 5 years of daily bars, validated
python -m app.cli sync RELIANCE.NS --provider demo # synthetic data, stored separately
python -m app.cli sync-all                         # every active instrument (takes a few minutes)
```

Background jobs (queue a sync of everything, plus the daily 18:30 IST schedule) need Redis and a
Celery worker. Easiest is Docker: `docker compose up -d redis worker`. On the Windows host:
`celery -A app.tasks.celery_app worker -B --pool=solo --loglevel=INFO`.

Main endpoints (see `/docs` for all): `GET /api/v1/instruments?q=bank`,
`GET /api/v1/instruments/{symbol}/prices`, `POST /api/v1/instruments/{symbol}/sync`,
`GET /api/v1/instruments/{symbol}/data-status`, `POST /api/v1/market-data/sync-all`,
`GET /api/v1/market-data/jobs/{task_id}`. Symbols with `^` or `&` must be URL-encoded
(`%5ENSEI`, `M%26M.NS`).

## Everything in Docker

```powershell
docker compose up -d --build       # db, redis, backend (migrations + seed), worker (Celery + beat), frontend (nginx)
```

Open http://localhost:3000. Stop with `docker compose down` (add `-v` to also delete the
database volume).

A backup of the database is made every day in `mini-aladdin-backups` in your home folder. For the
production setup (HTTPS, own secrets, locked-down containers) and for restoring, see
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Limits

To keep one person from using up what everyone shares, the app limits sign-in attempts, new accounts,
calculations, uploads, price updates and questions to the assistant (30 a day per person, 150 in total;
`ASSISTANT_DAILY_QUESTIONS_PER_USER` and `_TOTAL` change that). The error says how long to wait. All
rules are in `backend/app/core/ratelimit.py`; `RATE_LIMITS_ENABLED=false` switches them off.

## Tests and quality checks

GitHub runs all of these on every push (`.github/workflows/ci.yml`), plus a production installation with
a restored backup and a search for secrets in every commit.

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pytest --cov=app                   # needs the db container running (uses mini_aladdin_test)
ruff check . ; ruff format --check . ; mypy app
```

```powershell
cd frontend
npm test ; npm run lint ; npm run typecheck ; npm run build
npm run e2e                        # the whole app in a real browser (about 3 minutes)
```

`npm run e2e` needs the db container, the backend `.venv`, and an installed Chromium
(`%LOCALAPPDATA%\Chromium`, or set `CHROMIUM_PATH` to `chrome.exe`). It uses its own database
(`mini_aladdin_e2e`, rebuilt on every start), demo prices and a stand-in for Gemini, so it never touches
your data or your Gemini quota.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Backend or Alembic hangs for a long time, then errors | Use `127.0.0.1`, not `localhost`, in `DATABASE_URL`. On Windows `localhost` may resolve to IPv6 `::1`, where Docker is not listening |
| `password authentication failed` | The `.env` password differs from the one the DB volume was created with. Fix `.env`, or reset with `docker compose down -v` (deletes local data) |
| `TEST_DATABASE_URL is not set` | Copy the variable from `.env.example` into `.env` |
| `Activate.ps1 cannot be loaded` | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `RATE_LIMITED` (429) | Too many requests in a short time. The message says how long to wait |
| `ports are not available ... 5000 ... forbidden by its access permissions` | Windows reserved the port for itself (`netsh interface ipv4 show excludedportrange protocol=tcp` lists them; they change after a restart). Set `MLFLOW_PORT=15000` in `.env`, and the same port in `MLFLOW_TRACKING_URI` |
| Port 5432 already in use | Set `POSTGRES_PORT=5433` and update both URLs in `.env` |
| `error during connect` / `docker` commands hang | Docker Desktop is not running (it does not always start after a reboot). Start it and wait for "Engine running" |
| Sync fails with `RATE_LIMITED` or `PROVIDER_UNAVAILABLE` | Yahoo is throttling or down. Existing data is kept; retry later, or use `--provider demo` (labelled synthetic) |
| Signed out after every page reload | The refresh cookie is not reaching `/api/v1/auth`. Open the app through the Vite dev server (5173) or nginx (3000), not a different origin, so the cookie is same-site |
| `ADMIN_REQUIRED` (403) on "sync all" | Promote your account: `python -m app.cli set-role you@example.com ADMIN`. It applies to the next request (the role is read from the database each time) |
| `QUEUE_UNAVAILABLE` (503) on "sync all" | `REDIS_URL` is empty or Redis isn't running: `docker compose up -d redis` |
| Instrument shows *Delayed* right after a sync | Normal before ~18:00 IST, or when Yahoo published an incomplete last bar (rejected by validation, re-fetched next sync) |
| `MLFLOW_UNAVAILABLE` when training | Start it (`docker compose up -d mlflow`) and set `MLFLOW_TRACKING_URI` (host: `http://127.0.0.1:5000`; containers already use `http://mlflow:5000`) |
| Docker Desktop stops responding after starting MLflow | Docker's VM is small (~3 GB). Rebuild the image (`docker compose up -d --build mlflow`): it starts one web worker with MLflow's job system off (~400 MB) |
| Assistant: "Google" limit or overload message | The free tier allows a limited number of requests per minute and day, and one question uses three or more. Wait, or set another `GEMINI_MODEL` |
| MCP answers 401 / 421 | 401: the token is wrong, expired or revoked. 421: the host name is not in `MCP_ALLOWED_HOSTS` |
| Predictions page: "No forecast for N stocks" | Those stocks miss a price inside the last year (often the latest day). The next sync re-fetches the last 7 days; then `python -m app.cli predict` |

## License

[MIT](LICENSE). The DejaVu fonts in `backend/app/reports/fonts` have their own licence beside them. Market
data is not part of this repository and not covered by the licence.
