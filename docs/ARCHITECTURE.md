# Mini-Aladdin — Architecture

> Educational prototype. Not investment advice. Does not execute trades. Market data from
> Yahoo Finance (via `yfinance`) is **unofficial, delayed/historical** and is always labelled as such.

## 1. High-level architecture

Mini-Aladdin is a **modular monolith**: one FastAPI backend process (plus a background worker
that runs the *same* code) with strictly separated internal modules, one PostgreSQL database,
and one React single-page app.

Why not microservices? Microservices add network calls, distributed transactions, separate
deployments and service discovery. Those costs only pay off when separate teams need to deploy
independently or parts need to scale very differently. For one developer and one database, a
monolith with clean module boundaries gives the same separation of concerns without that
overhead. If a module (e.g. ML training) later needs to scale on its own, its boundary is already
drawn, so it can be extracted.

```mermaid
flowchart LR
    subgraph Client
        UI[React + TypeScript SPA<br/>Vite · Tailwind · TanStack Query]
        MCPC[MCP client<br/>e.g. Claude Desktop / IDE]
    end

    subgraph Backend["FastAPI modular monolith (Python 3.12)"]
        API[API layer<br/>routers · auth · validation]
        subgraph Domain["Domain services"]
            MD[Market data<br/>service]
            PF[Portfolio &<br/>ledger engine]
            AN[Analytics<br/>engine]
            RK[Risk<br/>engine]
            OPT[Optimization<br/>engine]
            ML[ML service]
            XAI[Explainability]
            RPT[Reports]
        end
        subgraph AI["AI layer"]
            AG[LangGraph agent]
            RAG[RAG retriever]
            TOOLS[Typed tool registry]
        end
        MCPS[MCP server<br/>same tool registry]
        REPO[Repositories<br/>SQLAlchemy]
        PROV[Provider adapters<br/>yfinance · demo dataset]
    end

    subgraph Infra
        PG[(PostgreSQL<br/>+ full-text search)]
        RD[(Redis<br/>cache + broker)]
        WK[Celery worker<br/>sync · training]
        MLF[MLflow<br/>tracking + registry]
    end

    YF[(Yahoo Finance<br/>unofficial)]
    GEM[(Google Gemini<br/>user's own key)]

    UI -- HTTPS JSON / JWT --> API
    MCPC -- stdio / HTTP --> MCPS
    API --> Domain
    API --> AG
    AG --> TOOLS --> Domain
    MCPS --> TOOLS
    TOOLS --> RAG --> PG
    AG -- name and email masked --> GEM
    Domain --> REPO --> PG
    MD --> PROV --> YF
    Domain -. enqueue .-> RD --> WK
    WK --> Domain
    ML --> MLF
    MD -. cache .-> RD
```

## 2. How modules communicate

The rules below keep the monolith from turning into a tangle:

| Rule | Meaning |
|---|---|
| **Layering** | `api` → `services` → (`engines`, `repositories`, `providers`). Never the other way round. |
| **Routers are thin** | A router validates input (Pydantic schema), checks auth, calls one service method, and returns a schema. No SQL or maths in routers. |
| **Engines are pure** | `engines/analytics`, `engines/risk` and `engines/optimization` take NumPy/Pandas data in and return results out. They never touch the DB or HTTP, which makes them easy to unit-test with known numbers. |
| **Services orchestrate** | A service loads data through repositories, calls engines, persists results, and writes audit logs inside one DB transaction. |
| **Providers are adapters** | Every external data source implements one `MarketDataProvider` interface. Swapping Yahoo for a licensed vendor is a new adapter, not a rewrite. |
| **One tool registry** | AI tools are thin typed wrappers around services. The LangGraph agent and the MCP server both use the **same** registry, so there is one source of truth and one set of authorization checks. |
| **Text that can be hostile never meets the power to act** | The model that calls tools is told only how many passages were found; the model that reads them has no tools. MCP clients are outside this wall, so no tool may change or delete data. |
| **LLM never computes numbers** | The LLM chooses tools and writes explanations. Every number in an answer comes from a tool result, and a verification node checks this. |
| **Async work via queue** | Long jobs (market sync, ML training) are queued to Celery via Redis; the API returns a job id that the UI polls. Monte Carlo VaR stays inline: 200,000 paths take about 3 s; so do reports, which take 1 to 2 s. |
| **One report, many formats** | `report_service` fills a format-free `Report`; the PDF, Excel and CSV writers only draw it, so they cannot disagree. Typed-in text is neutralised (spreadsheet formulas, PDF markup). |

### Request lifecycle (example: "Calculate 95% historical VaR")

```mermaid
sequenceDiagram
    participant U as React UI
    participant R as Risk router
    participant S as RiskService
    participant Repo as Repositories
    participant E as Risk engine (pure)
    participant DB as PostgreSQL
    U->>R: POST /api/v1/portfolios/{id}/risk/var {confidence_levels, horizon_days, seed...}
    R->>R: validate JWT + Pydantic body
    R->>S: value_at_risk(portfolio_id, VaRRequest)
    S->>Repo: get_owned_portfolio(id, user) [authorization check]
    S->>Repo: ledger + closes (valuation) and adjusted closes (returns)
    Repo->>DB: SQL
    S->>E: historical / parametric / Monte Carlo VaR, decomposition
    E-->>S: VaRResult per model and confidence, Decomposition
    S->>Repo: save risk_analysis_results rows + audit_log (one transaction)
    S-->>R: RiskReport (model, window, assumptions, limitations per result)
    R-->>U: 200 JSON
```

## 3. Repository structure

```text
mini-aladdin/
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI app factory, middleware, routers
│   │   ├── core/                   # config, logging, database, security, errors
│   │   ├── api/v1/                 # routers (thin HTTP layer)
│   │   ├── models/                 # SQLAlchemy ORM entities (DB tables)
│   │   ├── schemas/                # Pydantic request/response models
│   │   ├── repositories/           # DB queries, ownership-scoped
│   │   ├── services/               # orchestration + transactions
│   │   ├── providers/              # market-data adapters (yfinance, demo)
│   │   ├── engines/
│   │   │   ├── portfolio/          # ledger replay, cost basis, P&L
│   │   │   ├── analytics/          # returns, TWR/MWRR, ratios, attribution
│   │   │   ├── risk/               # VaR/CVaR, stress, decomposition
│   │   │   └── optimization/       # estimates (shrinkage), optimizer (limits, frontier), backtest (walk-forward)
│   │   ├── ml/                     # features, training, walk-forward, registry
│   │   ├── explainability/         # SHAP values, permutation importance
│   │   ├── ai/
│   │   │   ├── agents/             # LangGraph graph
│   │   │   ├── rag/                # ingestion, chunking, retrieval
│   │   │   ├── tools/              # typed tool registry (shared with MCP)
│   │   │   └── mcp/                # MCP server
│   │   ├── reports/                # PDF/CSV/Excel builders
│   │   ├── tasks/                  # Celery tasks
│   │   └── utils/
│   ├── migrations/                 # Alembic
│   ├── tests/                      # unit/, integration/, api/
│   ├── requirements.txt / requirements-dev.txt
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── api/  components/  layouts/  pages/  hooks/  context/  types/  utils/  charts/
│   │   └── features/ dashboard/ portfolios/ transactions/ market/ analytics/ risk/
│   │                 optimization/ predictions/ explainability/ ai-assistant/ reports/ settings/
│   ├── package.json
│   └── Dockerfile
├── docker/                         # postgres init scripts, nginx config
├── docs/                           # architecture, methodology, learning notes
├── .github/workflows/              # CI
├── docker-compose.yml
├── .env.example
└── README.md
```

## 4. Technology decisions (and alternatives)

| Concern | Choice | Why | Alternatives |
|---|---|---|---|
| API | FastAPI + Pydantic v2 | Type-driven validation, automatic OpenAPI/Swagger, fast to learn | Django REST (heavier), Flask (less built-in validation) |
| ORM | SQLAlchemy 2.0 (**sync**) | Mature, explicit, works well with Pandas. Sync is simpler to reason about; FastAPI runs sync endpoints in a thread pool, and our hot paths are CPU-bound NumPy code anyway | Async SQLAlchemy, SQLModel, raw SQL |
| Migrations | Alembic | Standard for SQLAlchemy; versioned, reviewable schema changes | Django migrations |
| DB driver | psycopg 3 | Current official PostgreSQL driver | psycopg2 (legacy) |
| Money | `Numeric(p, s)` in DB, `Decimal` in Python | Floats cannot represent 0.1 exactly; ledgers must reconcile to the paisa. Analytics (returns, covariance) use `float64` deliberately | Integer paise |
| Passwords | Argon2id (`argon2-cffi`) | Current OWASP recommendation, memory-hard | bcrypt |
| Auth | JWT access token (short-lived) + refresh token | Stateless API, works for SPA and MCP | Server sessions |
| Background jobs | Celery + Redis | Retries, scheduling (beat), well documented | RQ, Dramatiq, APScheduler |
| Document search | PostgreSQL full-text search, weighted by word rarity | No model download, one database, ownership filtered in the same SQL. Matches words, not meanings | pgvector + an embedding model, Chroma |
| LLM | Google Gemini over REST, behind a small interface (`ChatModel`) | The development laptop (6 GB RAM, no GPU) cannot run a capable local model. Costs privacy: see README, "What is sent to Google" | Ollama (local, private, needs about 8 GB) |
| HTTPS and front door | Caddy | Gets and renews certificates by itself, in ten lines of configuration | nginx + certbot, Traefik |
| Request limits | Own fixed-window counter on Redis, in memory if Redis fails | 100 lines we understand; keys by address, account and both | slowapi, limits at the proxy (cannot see accounts) |
| ML tracking | MLflow | Experiments, artifacts, model registry | Weights & Biases |

## 5. External dependencies and credentials

| Dependency | Needed from | Credential? | Notes |
|---|---|---|---|
| PostgreSQL 17 | Phase 1 | Local password in `.env` | Runs in Docker |
| Yahoo Finance via `yfinance` | Phase 2 | None | Unofficial; may rate-limit or change without notice. A **deterministic demo dataset**, clearly flagged `is_synthetic=true`, is used for tests and offline development |
| Redis 7 | Phase 2 | None locally | Cache + Celery broker |
| MLflow | Phase 6 | None locally | Runs in Docker: metadata in its own `mlflow` database in the project PostgreSQL, model files on the `mlflow_artifacts` volume, served through the MLflow server; job execution off (~400 MB) |
| Google Gemini | Phase 9 | Your own key in `.env` (`GEMINI_API_KEY`) | Free tier with request limits; Google may use the text sent. Optional: without a key only the assistant is off |
| Host | Phase 17 | None | This laptop, or any Linux server with Docker (docs/DEPLOYMENT.md) |

Secrets live only in `.env` and `.env.production` (git-ignored). `.env.example` documents every variable with safe
placeholder values.

## 6. Data-integrity principles

1. **The transaction ledger is the source of truth.** Holdings, cash and valuation snapshots are
   *projections* that can be rebuilt from the ledger at any time.
2. **Ledger rows are never edited or deleted.** A correction is a reversal transaction plus a new
   transaction, so history is auditable.
3. **Every price row records its `source`** and whether it is synthetic. Analytics report the data
   window, the provider and the freshness they used.
4. **No silent fallbacks.** If prices are missing or history is too short, the API returns a typed
   error (e.g. `INSUFFICIENT_HISTORY`), not a number.
5. **No look-ahead.** ML features at date *t* use only data available at the close of *t*.
