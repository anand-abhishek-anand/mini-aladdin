# Database Schema

PostgreSQL 17, managed by SQLAlchemy 2.0 models in `backend/app/models/` and versioned by Alembic
migrations in `backend/migrations/versions/`. **Never change the schema by hand:** change a model,
generate a migration, review it, then apply it.

## Entity-relationship diagram

```mermaid
erDiagram
    users ||--o{ portfolios : owns
    users ||--o{ audit_logs : "performed"
    portfolios ||--o{ transactions : "ledger"
    portfolios ||--o{ cash_ledger_entries : "cash"
    portfolios ||--o{ holdings : "projection"
    portfolios ||--o{ portfolio_snapshots : "valuation"
    portfolios ||--o{ risk_analysis_results : ""
    portfolios ||--o{ optimization_results : ""
    portfolios }o--o| benchmarks : "compared to"
    instruments ||--o{ daily_prices : "OHLCV"
    instruments ||--o{ transactions : ""
    instruments ||--o{ holdings : ""
    instruments ||--o| benchmarks : "is index of"
    ml_models ||--o{ ml_predictions : "forecasts"
    users ||--o{ documents : "uploads"
    documents ||--o{ document_chunks : "passages"
    users ||--o{ conversations : ""
    conversations ||--o{ chat_messages : ""
    users ||--o{ api_tokens : "MCP"
    instruments ||--o{ ml_predictions : ""
    transactions ||--o{ cash_ledger_entries : "creates"
    transactions |o--o| transactions : "reverses"

    users { uuid id PK
            string email UK
            string password_hash
            string full_name
            string role
            bool is_active
            timestamptz last_login_at }
    portfolios { uuid id PK
            uuid owner_id FK
            string name
            string base_currency
            int benchmark_id FK
            string status
            date inception_date
            timestamptz archived_at }
    instruments { int id PK
            string symbol UK
            string exchange
            string name
            string isin
            string instrument_type
            string sector
            string currency
            timestamptz last_synced_at }
    daily_prices { bigint id PK
            int instrument_id FK
            date trade_date
            numeric open_high_low_close
            numeric adj_close
            bigint volume
            string source
            bool is_synthetic }
    benchmarks { int id PK
            string code UK
            string name
            int instrument_id FK }
    transactions { uuid id PK
            uuid portfolio_id FK
            int instrument_id FK
            string txn_type
            date trade_date
            numeric quantity
            numeric price
            numeric fees
            numeric taxes
            numeric net_cash_amount
            string status
            uuid reverses_transaction_id FK }
    cash_ledger_entries { bigint id PK
            uuid portfolio_id FK
            uuid transaction_id FK
            date entry_date
            string entry_type
            numeric amount }
    holdings { bigint id PK
            uuid portfolio_id FK
            int instrument_id FK
            numeric quantity
            numeric average_cost
            numeric realized_pnl }
    portfolio_snapshots { bigint id PK
            uuid portfolio_id FK
            date snapshot_date
            numeric market_value
            numeric cash_balance
            numeric total_value
            numeric net_external_flow }
    risk_analysis_results { uuid id PK
            uuid portfolio_id FK
            string analysis_type
            numeric confidence_level
            int horizon_days
            jsonb result }
    optimization_results { uuid id PK
            uuid portfolio_id FK
            uuid run_group
            string method
            jsonb weights
            jsonb report }
    ml_predictions { bigint id PK
            uuid model_id FK
            int instrument_id FK
            date as_of_date
            float prediction
            jsonb explanation }
    ml_models { uuid id PK
            string name
            int version
            string task
            string mlflow_run_id
            string status }
    audit_logs { bigint id PK
            uuid user_id FK
            string action
            string entity_type
            string entity_id
            jsonb details }
```

## Design decisions

### Primary keys
* **UUID** for user-owned resources (`users`, `portfolios`, `transactions`, results, models).
  UUIDs are not guessable, so `/portfolios/1`, `/portfolios/2` enumeration is impossible. They are
  **not** a substitute for authorization, though: every query is still filtered by owner.
* **Integer / BIGINT identity** for reference and high-volume data (`instruments`, `daily_prices`,
  `audit_logs`). These are smaller, faster to index, and not secret.

### Numeric precision

| Kind | SQL type | Example |
|---|---|---|
| Price | `NUMERIC(18,4)` | 2,945.6500 |
| Quantity | `NUMERIC(20,6)` | 12.500000 (fractional units after splits / MF units) |
| Money amount | `NUMERIC(20,4)` | 1,25,000.0000 INR |
| Average cost | `NUMERIC(20,6)` | weighted average needs extra digits |
| Ratios / rates | `NUMERIC(10,6)` | confidence 0.950000 |

Python receives these as `decimal.Decimal`. Floating point is used **only** inside analytics
engines, where statistical error dwarfs rounding error.

### Enumerations
Stored as `VARCHAR` + `CHECK` constraint (SQLAlchemy `Enum(native_enum=False)`) rather than native
PostgreSQL `ENUM` types. Adding a value to a native enum needs special migration handling;
a check constraint is easy to alter.

### Timestamps
All `timestamptz` (UTC). Market dates (`trade_date`, `snapshot_date`) are plain `DATE`, because a
trading day is a calendar concept in the exchange's timezone (IST), not an instant.

## Tables

### `users`
| Column | Type | Constraints |
|---|---|---|
| id | uuid | PK |
| email | varchar(320) | unique (stored lower-case) |
| password_hash | varchar(255) | Argon2id hash — never the password |
| full_name | varchar(200) | |
| role | varchar(20) | `USER` \| `ADMIN` |
| is_active | bool | default true |
| last_login_at | timestamptz | nullable |
| created_at / updated_at | timestamptz | server default `now()` |

### `instruments`
`symbol` is the provider symbol (`RELIANCE.NS`, `500325.BO`, `^NSEI`). `exchange`: `NSE` \| `BSE` \|
`INDEX`. `instrument_type`: `EQUITY` \| `ETF` \| `INDEX` \| `MUTUAL_FUND` \| `CASH`. Indexes: unique
`symbol`, b-tree on `name`, `sector`. `last_synced_at` / `data_provider` support freshness display.

### `daily_prices`
One row per instrument × trading day × source. Unique `(instrument_id, trade_date, source)`, so
re-syncing **upserts** instead of duplicating, and real and synthetic series can never mix silently.
`is_synthetic=true` marks demo data. `close` is the traded close; `adj_close` is adjusted for
splits/dividends, and analytics use it for returns. Check constraints: `high >= low`, prices > 0,
`volume >= 0`.

### `benchmarks`
Maps a friendly code (`NIFTY50`, `NIFTY100`, `SENSEX`) to an `INDEX` instrument, so benchmark prices
live in `daily_prices` like everything else (no duplicate storage).

### `portfolios`
Owned by one user; unique `(owner_id, name)`. `status`: `ACTIVE` \| `ARCHIVED`. Archiving is a soft
state, never a delete, because the ledger must survive.

### `transactions` — the ledger (source of truth)
`txn_type`: `BUY`, `SELL`, `DEPOSIT`, `WITHDRAWAL`, `DIVIDEND`, `SPLIT_ADJUSTMENT`.
* `instrument_id` is required for BUY/SELL/DIVIDEND/SPLIT_ADJUSTMENT and null for cash-only types
  (CHECK constraint).
* `quantity > 0`, `price >= 0`, `fees >= 0`, `taxes >= 0`.
* `split_ratio` (e.g. 2.0 for 1:2 split) is used only by SPLIT_ADJUSTMENT.
* `net_cash_amount` is the **signed** cash impact (BUY: −(qty×price + fees + taxes)).
* `status`: `ACTIVE` \| `REVERSED`. A correction creates a new row with `reverses_transaction_id`
  pointing at the original; rows are never updated in place (except the `status` flag) or deleted.
* `sequence` (identity, unique) is the global insertion order. Replay sorts by
  `(trade_date, sequence)`, so same-day entries apply in the order they were recorded.
* Index `(portfolio_id, trade_date)` for ledger replay.

### `cash_ledger_entries`
Itemised cash movements generated from transactions (`DEPOSIT`, `WITHDRAWAL`, `TRADE_PRINCIPAL`,
`FEE`, `TAX`, `DIVIDEND`, `REVERSAL`). Cash balance = `SUM(amount)`. Deliberately **no running
balance column**: that would be a second source of truth that could disagree with the sum.

### `holdings` (projection)
Current position per `(portfolio_id, instrument_id)` (unique), rebuilt from the ledger by the
portfolio engine: quantity, weighted average cost, total cost, realized P&L.

### `portfolio_snapshots`
End-of-day valuation, unique `(portfolio_id, snapshot_date)`. `net_external_flow` (deposits −
withdrawals that day) is stored because time-weighted return must remove the effect of investor
cash flows. `is_complete=false` when a price was missing that day (`details.missing` lists the
symbols; values then include only the priced holdings). Milestone 4: a **projection** rebuilt
whole from ledger + prices (`POST .../analytics/snapshots`, and nightly after the price sync).
Analytics read the ledger and prices directly, so a stale snapshot can never skew a metric.

### `risk_analysis_results`, `optimization_results`
Immutable records of each run: method, parameters, data window, result, assumptions and limitations
(JSONB). This makes every number on a report reproducible.

Milestone 5: a VaR run writes four `risk_analysis_results` rows sharing `parameters.run_group`:
`HISTORICAL_VAR`, `PARAMETRIC_VAR`, `MONTE_CARLO_VAR` (each with its estimates at every confidence
level; `confidence_level` is NULL when several were requested) and `RISK_DECOMPOSITION`, whose
`result` holds the full report as returned by the API (`GET .../risk/var/latest` reads it back).
A stress run writes one `STRESS_TEST` row. `parameters.headline` is the one-line summary shown in
the run history; Monte Carlo seeds are stored in `parameters.seed`.

Milestone 8: an optimisation run writes one `optimization_results` row per method that has an answer,
sharing `run_group`, with its limits (`constraints`), `inputs`, `weights` and estimates. The
`EQUAL_WEIGHT` row always exists and also stores the whole API response in `report` (NULL on the
others).

### `ml_models` (used from Milestone 6)
One row per trained model version: unique `(name, version)` (`volatility_20d`,
`outperform_nifty_5d`), `task`, `algorithm` (the chosen candidate), `mlflow_run_id`,
`model_uri` (`models:/<name>/<version>` in the MLflow registry), `features` (ordered list the
model expects), `hyperparameters`, training window (`train_start`, `train_end`, `test_end` = end
of the last walk-forward test block), `status` (`TRAINED` → `DEPLOYED` → `RETIRED`;
`VALIDATED` is unused) and `deployed_at`. `metrics` (JSONB) holds the whole validation record:
`primary_metric`, `chosen`, `best_baseline`, `beats_baseline`, every candidate's mean and per-fold
scores, the fold dates, the validation settings, the data used (`source`, `stocks`, `excluded`,
`last_price_date`) and `latest_forecast` (date, count, and each stock without a forecast with the
reason). At most one row per name is `DEPLOYED`.

### `ml_predictions` (Milestone 6)
One forecast per `(model_id, instrument_id, as_of_date)` (unique): `horizon_days`, `prediction`
(probability or annualised volatility) and `details` (e.g. the stock's current volatility next to
its forecast) and `explanation` (Milestone 7, JSONB: base, output, and every feature's value, SHAP
value and percentile; NULL only for forecasts stored before it). Only `DEPLOYED` models write rows; re-running a day replaces that day's rows.
Model files themselves live in MLflow (its own `mlflow` database plus the `mlflow_artifacts`
volume), not in this database.
### `refresh_tokens` (Milestone 3)
One row per issued refresh token: `user_id`, `family_id` (one login session), `token_hash`
(SHA-256, unique; the raw token is never stored), `expires_at`, `revoked_at`, `replaced_by_id`
(rotation chain), `user_agent`, `ip_address`. Presenting a revoked token revokes its whole family
(reuse detection).

### `documents`, `document_chunks` (Milestone 9)
A searchable file: `owner_id` (**NULL = teaching note, visible to everyone**), `title`, `filename`,
`sha256` (unique per owner; NULL owners count as equal), `pages`, `chunk_count`. The file itself is not
kept, only its passages: `position`, `page`, `heading`, `text` and `search`, a generated `tsvector`
(heading weighted above text) with a GIN index.

### `conversations`, `chat_messages` (Milestone 9)
`chat_messages.role` is `USER` or `ASSISTANT`. An answer's `details` holds its tool calls with their
results, the passages it cites and the outcome of the number check. It is `JSON`, not `JSONB`, because
JSONB reorders keys and the results are shown in the order written. Deleting a portfolio keeps the
conversation (`portfolio_id` becomes NULL).

### `api_tokens` (Milestone 9)
For MCP only: `name`, `prefix` (first 10 characters, to recognise it), `token_hash` (SHA-256, unique;
the token is never stored), `expires_at`, `revoked_at`, `last_used_at`.

### `audit_logs`
Append-only: who (`user_id`), what (`action`, `entity_type`, `entity_id`), details (JSONB),
`request_id`, `ip_address`, when. Indexed by `(entity_type, entity_id)` and `(user_id, created_at)`.

### Added in later phases
`data_sync_runs` (Milestone 2), `refresh_tokens` (Milestone 3) and `ml_predictions` (Milestone 6) are now in place.
Still to come: `charge_schedules` (brokerage/STT/GST/stamp duty with effective dates; deferred
from Milestone 3, where fees and taxes are entered per trade).
