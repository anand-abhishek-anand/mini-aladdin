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
| M2 | Market data (P2) | Provider interface mocked; re-sync is idempotent (no duplicate rows); validation flags gaps, non-positive prices, high<low, >25% jumps; provider outage → typed error, last good data kept; demo data flagged synthetic; freshness exposed by API |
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
- [ ] **M1 Foundation** — in progress
  - [ ] Backend config / logging / errors / health
  - [ ] ORM models for 13 entities + initial migration
  - [ ] Backend tests
  - [ ] Frontend scaffold (React/TS/Vite/Tailwind/Router/Query/Axios)
  - [ ] Docker Compose (db, backend, frontend)
  - [ ] Teaching note 01
- [ ] M2 Market data
- [ ] M3 Portfolio, ledger, authentication
- [ ] M4 Valuation and analytics
- [ ] M5 Risk engine
- [ ] M6 ML pipeline + MLflow
- [ ] M7 Explainability
- [ ] M8 Optimisation
- [ ] M9 AI assistant, RAG, MCP
- [ ] M10 Frontend pages + reports
- [ ] M11 Security hardening, CI/CD, deployment, documentation
