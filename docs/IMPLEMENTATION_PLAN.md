# Implementation Plan, Milestones and Checklist

Each milestone ends with: automated tests passing → a teaching note in `docs/learning/` → a pause
for review. Later milestones depend on earlier ones being **correct**, so AI features come last.

## Minimum viable end-to-end workflow (MVP)

The thinnest slice that proves the whole system is connected:

1. Register → log in (JWT).
2. Create portfolio "Core India" with benchmark NIFTY 50.
3. Search "Reliance" → `RELIANCE.NS` → sync 3 years of daily prices (or the labelled demo dataset).
4. Deposit ₹5,00,000 → buy 50 RELIANCE.NS @ market close on a past date (charges applied).
5. Holdings and cash update; valuation snapshot computed from stored prices.
6. Dashboard shows value, P&L, return and volatility vs NIFTY 50.
7. Historical VaR 95% / 1-day + CVaR; stress test "market −10%".
8. Volatility forecast + SHAP explanation; min-variance optimisation; assistant answers
   "What is my VaR?" from tool calls; PDF report downloads.

Milestones M1–M5 deliver steps 1–7; M6–M10 deliver step 8.

## Milestones and acceptance tests

| # | Milestone (phase) | Acceptance tests (automated unless noted) |
|---|---|---|
| M1 | Foundation (P1) | `/health/live` 200; `/health/ready` reports DB up; Alembic `upgrade head` creates all 13 tables; unique/FK/check constraints enforced; password hash ≠ password and verifies; frontend builds and shows backend status; `docker compose up` starts db + backend + frontend |
| M2 | Market data (P2) | Provider interface mocked; re-sync is idempotent (no duplicate rows); validation flags gaps, non-positive prices, high<low, abnormal jumps (>20% equity, >10% index, unless explained by a split/adjustment); provider outage → typed error, last good data kept; demo data flagged synthetic; freshness exposed by API |
| M3 | Portfolio + ledger + auth (P3, P14 core) | Register/login/JWT; user A gets 404 on user B's portfolio (every endpoint); deposit/buy/sell/dividend/split replay gives hand-computed holdings, average cost, realized/unrealized P&L; insufficient cash/holdings rejected; reversal restores state; ledger cash = Σ entries |
| M4 | Valuation + analytics (P4) | Deterministic datasets: returns, CAGR, volatility, Sharpe, Sortino, max drawdown, beta/alpha match hand calculations within 1e-9; TWR ignores deposits; MWRR solves NPV=0; insufficient history → error |
| M5 | Risk (P5) | Historical/parametric/MC VaR & CVaR on known distributions (normal: VaR95 ≈ 1.645σ); CVaR ≥ VaR; component contributions sum to total; stress scenarios apply shocks correctly |
| M6 | ML + MLflow (P6, P15) | Time-ordered splits; walk-forward folds never overlap the future; leakage test (shifted target); baseline comparison logged; models versioned in MLflow; predictions stored |
| M7 | Explainability (P7) | SHAP values + base value reconstruct the model output; local + global explanations via API |
| M8 | Optimisation (P8) | Weights sum to 1, bounds respected; min-var ≤ variance of any feasible test portfolio; infeasible constraints → clear error; singular covariance handled (shrinkage) |
| M9 | AI assistant, RAG, MCP (P9–P11) | Tools enforce ownership; agent answers only with tool-sourced numbers (verification node); prompt-injection document cannot trigger tools; RAG answers cite sources; MCP server lists typed tools |
| M10 | Frontend complete + reports (P12–P13) | All pages wired to APIs; form validation tests; PDF/CSV/Excel exports with methodology and timestamp; Playwright E2E of the MVP workflow |
| M11 | Hardening, CI/CD, deploy, docs (P14–P18) | Rate limiting, upload validation, backup script; GitHub Actions green (lint, types, tests, build); production compose; all docs written |

## Living checklist

- [x] Architecture, module boundaries, repository structure documented
- [x] Database schema designed
- [x] **M1 Foundation**
  - [x] Backend config / logging / errors / health
  - [x] ORM models for 13 entities + initial migration
  - [x] Backend tests
  - [x] Frontend scaffold (React/TS/Vite/Tailwind/Router/Query/Axios)
  - [x] Docker Compose (db, backend, frontend)
  - [x] Teaching note 01
- [x] **M2 Market data**
  - [x] Provider adapter (yfinance + labelled synthetic demo), typed errors, retry with back-off
  - [x] Validation engine (reject / warn / explain), benchmark trading calendar, freshness
  - [x] Idempotent upsert, sync-run history, audit log, reference instrument seed (59 + 4 benchmarks)
  - [x] Redis cache (version keys, graceful degradation), Celery worker + daily beat schedule
  - [x] API: search, register, prices, sync, data status, providers, benchmarks, jobs
  - [x] Market data page: search, price/volume chart, range & basis toggles, quality panel, sync
  - [x] Teaching note 02
- [x] **M3 Portfolio, ledger, authentication**
  - [x] Register / login, Argon2id, JWT access token (15 min) + rotating httpOnly refresh cookie
  - [x] Refresh-token reuse detection, logout, ADMIN role (`set-role` CLI), audit of auth events
  - [x] Every market and portfolio endpoint requires sign-in; other users' portfolios → 404
  - [x] Pure ledger engine: average cost, realized/unrealized P&L, dividends (TDS), splits
  - [x] Whole-ledger validation on every write (back-dated entries, reversals); row lock per portfolio
  - [x] Reversals (never delete), itemised cash ledger, holdings projection, reconcile endpoint
  - [x] Trade-price typo warning against the stored close
  - [x] Web app: sign-in/register, portfolio list, portfolio page (summary, holdings, ledger, form)
  - [x] Teaching note 03
  - [ ] Deferred: automatic Indian charges calculator (brokerage, STT, stamp duty, GST); fees are entered per trade for now
- [x] **M4 Valuation and analytics**
  - [x] Daily valuation engine: ledger replay per trading day, stale-price limit, never-guessed gaps, split-consistent units
  - [x] TWR (end-of-day flows; start-of-day on the first day and for flows larger than the portfolio), MWRR (XIRR by bisection)
  - [x] Simple/log/cumulative/monthly/annual returns, CAGR (≥ 1 year only), volatility, downside deviation
  - [x] Sharpe, Sortino, Calmar, max/average drawdown, beta, alpha, Jensen's alpha, tracking error, information and Treynor ratios
  - [x] Rolling volatility and Sharpe, correlation and covariance matrices, contribution by holding, allocation
  - [x] Configurable risk-free rate and annualisation; every unavailable metric returns its reason
  - [x] Valuation snapshots (projection) rebuilt on demand and nightly after the price sync
  - [x] Performance page: metric tiles, growth vs benchmark, value vs contributions, drawdown, rolling risk, tables, correlation heatmap
  - [x] Teaching note 04
  - [ ] Deferred: Brinson-style attribution (needs benchmark constituent weights), total-return benchmark indices, corporate actions beyond splits (demergers)
- [x] **M5 Risk engine**
  - [x] Historical, parametric (normal) and Monte Carlo (normal / Student-t, stored seed) VaR and CVaR at 90/95/99%, 1–20-day horizons
  - [x] Holdings lacking history refuse the run and are named (never silently dropped); complete rows only
  - [x] Euler risk decomposition (component and marginal contributions, component VaR), diversification ratio, average correlation
  - [x] Concentration (HHI, effective holdings, top-1/top-5, sector weights and flags), downside semi-deviation, worst day/window
  - [x] Stress library: market −10/−20% (beta-scaled), IT and financials −15%, largest holding −25%, rates ±100 bp (illustrative), worst historical window, volatility ×2, correlations → 1; custom scenarios (market/sector/stock)
  - [x] Every run stored in `risk_analysis_results` with model, parameters, data window, assumptions and limitations; audit log; CSV/JSON export
  - [x] Risk page: settings, VaR/CVaR table, outcome histogram with VaR/CVaR markers, model cards, decomposition, stress tests, run history
  - [x] Teaching note 05
  - [ ] Deferred: VaR backtesting (Kupiec), GARCH volatility, Cornish-Fisher VaR (EWMA volatility: done in M6 as a baseline)
- [x] **M6 ML pipeline + MLflow**
  - [x] Two tasks on a pooled universe (50 NSE stocks; BSE duplicates excluded and named): 5-day outperformance of NIFTY 50 (classification) and 20-day volatility (regression on log vol)
  - [x] 20 backward-looking features; truncation/scramble test proves no look-ahead; only final bars used (mid-session bars before 18:00 IST ignored)
  - [x] Walk-forward expanding-window folds with an h-day purge (tested); naive baselines (base rate; persistence, EWMA) scored on the same folds; leakage test (shifted target as a feature → AUC > 0.95)
  - [x] Candidates: logistic / ridge regression and XGBoost; deploy only if a learned model beats the best baseline on mean out-of-sample loss AND in more than half of the folds (lowest-mean passing model chosen); else TRAINED and no forecast shown
  - [x] MLflow server in Docker (own database, artifacts volume, job execution off): nested runs with per-fold metrics, artifacts, registered versions, `champion` alias; skops (not pickle) for scikit-learn models
  - [x] `ml_predictions` table; nightly forecast refresh after the price sync (loads the champion from the registry); stocks without forecasts listed with reasons
  - [x] API (`/ml/tasks`, `/ml/models`, `/ml/predictions/{task}`, admin `/ml/train` via Celery), CLI (`train-models`, `predict`), Predictions page (validation chart and table, forecasts, version history, admin training)
  - [x] Teaching note 06
  - [ ] Deferred: scoring stored forecasts against realised outcomes, nested walk-forward hyperparameter tuning, GARCH, volatility forecast inside VaR, sector/fundamental features
  - [ ] Found: a market-data sync during trading hours stores a mid-session bar as the day's close (fixed for ML by the final-bar cutoff; Milestone 2 sync itself unchanged)
- [x] **M7 Explainability**
  - [x] Exact SHAP values (TreeSHAP for XGBoost, closed form for linear models); base + contributions checked against the model output every time, refused if they miss
  - [x] Effects shown as exact multipliers on the volatility (or odds); 20 inputs grouped into 5 families of near-copies
  - [x] Overall view: mean |SHAP| over the last year ("used") next to permutation importance on unseen test quarters ("helps"), per input and per family
  - [x] Explanation stored with each forecast (`ml_predictions.explanation`) and each model version; nightly refresh included
  - [x] Failed models: overall view only, marked as failed; no per-stock explanation
  - [x] API (`/ml/models/{id}/explanation`, `/ml/explanations/{task}/{symbol}`), Predictions page ("Why?" per stock, "What the model relies on")
  - [x] Teaching note 07
  - [ ] Deferred: choosing inputs from importance (needs nested walk-forward), SHAP interaction values
- [x] **M8 Optimisation**
  - [x] Equal weight, minimum variance, risk parity, maximum Sharpe and the efficient frontier; convex solver (Clarabel) checked against closed forms, random allowed portfolios and SLSQP
  - [x] Holdings plus picked NSE stocks; long-only, fully invested; stock cap and minimum, sector cap, turnover limit; impossible limits explained
  - [x] Shrunk inputs: Ledoit-Wolf covariance, James-Stein (Jorion) returns, shown with their standard errors
  - [x] Quarterly walk-forward test after trading costs against today's weights and NIFTY 50; promised vs delivered
  - [x] Stored runs (one row per method, shared `run_group`), API, Optimise page
  - [x] Teaching note 08
  - [ ] Deferred: standard errors for the *difference* between two strategies in the app, Black-Litterman views, capital-gains tax, whole-share rounding
- [x] **M9 AI assistant, RAG, MCP**
  - [x] Eight typed tools over the existing services (look up and calculate; nothing changes the ledger), run as the signed-in user
  - [x] LangGraph workflow: plan ⇄ tools → write → number check → one rewrite → the tools' own sentences
  - [x] Prompt-injection wall: the model that can call tools never sees document text; the model that sees it has no tools; answers shown as plain text
  - [x] Documents: teaching notes for everyone, private PDF/text/Markdown uploads; PostgreSQL full-text search weighted by word rarity; answers cite passages
  - [x] Google Gemini over REST with the user's own key; off without one; account name and email masked in everything sent
  - [x] MCP server over stdio and HTTP with expiring, revocable, MCP-only tokens; checked with the official client
  - [x] AI Assistant page (ask, documents, connect other apps), conversations stored with their tool results and sources
  - [x] Teaching note 09
  - [x] Tried with the live model (about 25 questions); default is `gemini-3.5-flash-lite` because `gemini-3.8-flash` allowed only 20 free requests a day
  - [ ] Deferred: meaning-based search (embeddings), streaming answers, a question set that measures answer quality
- [x] **M10 Frontend complete + reports**
  - [x] One report in PDF, Excel and CSV from a single content model; time, price source, method, limitations and synthetic-data warnings in each; saved runs dated and marked when the ledger changed later
  - [x] Full ledger as CSV; formula injection and PDF markup neutralised; downloads audited
  - [x] Dashboard: combined value, then a card per portfolio; no total when a price is missing
  - [x] Account settings: name, password (ends other sessions), sign out everywhere
  - [x] Dark theme through CSS variables, with chart colours checked for colour blindness; phone layout for every page
  - [x] Form validation tests; Playwright test of the whole workflow on its own database, with no page wider than 375 px in either theme
  - [x] Teaching note 10
  - [ ] Deferred: ML training in the browser test, other browsers, scheduled or emailed reports
- [x] **M11 Hardening, CI/CD, deployment, documentation**
  - [x] Open sign-up reviewed endpoint by endpoint; shared instrument list is ADMIN-only
  - [x] Limits per address, account and site (Redis, in memory if it fails), also for MCP; real visitor address behind the proxies
  - [x] PDFs read in a separate process with time, memory, page and text limits and no secrets
  - [x] Content-Security-Policy (also enforced in the browser tests), no API description in production
  - [x] Production compose: HTTPS through Caddy, read-only containers without capabilities, unprivileged database user, closed inner network
  - [x] Daily backups (7 days, 4 weeks) with a restore that was tried: lost rows, damaged file, database in use, development to production
  - [x] GitHub Actions: backend, frontend, browser, production installation, secrets and known weaknesses; Dependabot
  - [x] First green run on GitHub (14 Dec 2026), after it found a missing package and three pages too wide for phones with wide fonts
  - [x] DEPLOYMENT, SECURITY, METHODOLOGY, LICENSE, teaching note 11
  - [ ] Deferred: email confirmation, password reset, two-factor sign-in, licensed market data, encrypted or off-site backups
