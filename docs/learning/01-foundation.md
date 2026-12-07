# Learning note 01: The Foundation (Milestone 1)

This note explains what was built in Milestone 1, why, and how the pieces fit. Read it with
the code open beside you. Each section ends with **Try it**, something to run or change.

---

## 1. The big picture: three programs talking

```
Browser (React app)  --HTTP/JSON-->  FastAPI (Python)  --SQL-->  PostgreSQL
     port 5173                        port 8000                 port 5432 (Docker)
```

* **PostgreSQL** stores data durably. It runs inside Docker so everyone gets the same version
  with one command.
* **FastAPI** is the backend: it receives HTTP requests, applies business rules and talks to
  the database. In later milestones it is also where every financial calculation happens.
* **React** is the frontend: it runs in the browser, calls the API, and draws the result.

Why split them? The browser can never be trusted (users can modify it), so **all rules and
calculations live on the server**. The UI only displays what the API returns.

**Try it:** open http://127.0.0.1:8000/docs, expand `GET /api/v1/health/ready`, click *Try it out →
Execute*. That is exactly the call the React page makes.

---

## 2. Configuration: `backend/app/core/config.py`

**What:** a `Settings` class whose fields (database URL, log level, CORS origins, JWT secret) are
filled from environment variables or the `.env` file.

**Why:** the same code must run on your laptop, in CI, and in production with different values.
Hard-coding a password in code means it ends up in git history forever. The "12-factor app"
principle: *configuration lives in the environment*.

**How:** `pydantic-settings` reads `DATABASE_URL` → `database_url`, converts types (`"5"` → `5`),
and runs validators. `_production_guards` refuses to start in production with the placeholder
JWT secret or a `*` CORS origin. A wrong deployment fails loudly at start-up, not silently later.

`get_settings()` is wrapped in `@lru_cache`, so the environment is read once per process.

**Alternatives:** `python-dotenv` + `os.getenv` (no validation), Dynaconf, Hydra.

**Try it:** in `.env` set `LOG_LEVEL=LOUD` and start uvicorn: you get a clear validation error.
Put it back afterwards.

---

## 3. The database layer

### 3.1 ORM models (`backend/app/models/`)
An **ORM** (Object-Relational Mapper) lets you describe a table as a Python class:

```python
class Portfolio(TimestampMixin, Base):
    __tablename__ = "portfolios"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(120))
```

* `Mapped[str]` → `NOT NULL`. `Mapped[str | None]` → nullable. The type hint *is* the schema.
* `ForeignKey(... ondelete="RESTRICT")` → the DB refuses to delete a user who still owns
  portfolios. Financial records must not vanish by accident.
* `UniqueConstraint("owner_id", "name")` → one user cannot have two portfolios with the same
  name, but two different users can.

### 3.2 Why `Decimal` and `NUMERIC`, not `float`
Try this in Python:

```python
>>> 0.1 + 0.2
0.30000000000000004
>>> from decimal import Decimal
>>> Decimal("0.1") + Decimal("0.2")
Decimal('0.3')
```

Floats are binary fractions and cannot represent most decimal amounts exactly. In a ledger,
rounding errors accumulate across thousands of transactions and the cash balance stops
reconciling. So money and quantities are `NUMERIC(20,4)` in PostgreSQL and `Decimal` in Python.
(Later, statistical calculations such as volatility will deliberately use `float64`: there,
estimation error is millions of times larger than rounding error, and NumPy needs floats.)

### 3.3 Constraints: let the database defend itself
Python validation can be bypassed (a bug, a script, raw SQL). **CHECK constraints** cannot:

```sql
CHECK ((txn_type IN ('DEPOSIT','WITHDRAWAL')) = (instrument_id IS NULL))
```

reads: "cash-only transactions have no instrument, and every other type must have one." The test
`test_unknown_transaction_type_rejected_by_database` inserts `'GIFT'` with raw SQL and proves
the DB rejects it.

### 3.4 The ledger is the source of truth
`transactions` records *events* (deposit ₹5,00,000; buy 50 RELIANCE @ ₹2,602.35). `holdings` and
`cash_ledger_entries` are **projections**: summaries you can always recompute by replaying events.
Banks and brokers work the same way: you never "edit a balance", you post an entry. Corrections
are new reversing entries, never edits, so the audit trail survives. Milestone 3 builds the
replay engine.

### 3.5 Sessions and transactions (`core/database.py`)
A **session** groups changes; `commit()` writes them **atomically** (all or nothing). If a BUY
inserts a transaction row *and* two cash entries and the third insert fails, none of them stay.
That is the "A" in ACID.

`get_db()` is a FastAPI **dependency**: FastAPI calls it per request, hands the session to your
endpoint, and the `finally` always closes it.

**Try it:** `docker compose exec db psql -U aladdin -d mini_aladdin -c "\d transactions"`
shows the real table with all constraints.

---

## 4. Migrations with Alembic

You will change the schema many times (Milestone 2 adds sync-run tables, Milestone 6 adds
predictions...). You cannot drop and recreate a database that holds data, so every change is
a **migration**: a versioned Python script with `upgrade()` and `downgrade()`.

Workflow (from `backend/`, venv active):

```powershell
# 1. edit a model
alembic revision --autogenerate -m "add data_sync_runs"   # 2. generate
# 3. READ the generated file in migrations/versions/: autogenerate can miss things
alembic upgrade head                                        # 4. apply
alembic downgrade -1                                        # undo the last one
alembic current                                             # what is applied?
```

The `alembic_version` table stores the applied revision; `/health/ready` reports it.

The **naming convention** in `models/base.py` gives every constraint a predictable name
(`ck_transactions_txn_type`), so future migrations can drop or alter it reliably.

Test `test_models_and_migrations_are_in_sync` fails if someone edits a model but forgets to
generate a migration.

---

## 5. The API layer

### 5.1 Routers, schemas, dependencies
`api/v1/health.py` shows the pattern every endpoint will follow:

```python
@router.get("/ready", response_model=ReadinessResponse)
def ready(response: Response, db: Annotated[Session, Depends(get_db)]) -> ReadinessResponse:
```

* `response_model` → FastAPI validates the output and documents it in Swagger.
* `Depends(get_db)` → dependency injection; tests swap it for a test session.

### 5.2 Liveness vs readiness
* **Liveness**: "is the process alive?" It never touches the DB. If the DB is slow, restarting
  the API would not help, so liveness stays green.
* **Readiness**: "can I serve traffic?" It checks the DB and returns **503** if not, so a load
  balancer stops routing users here. Kubernetes, Render and similar hosts use exactly these
  two probes.

### 5.3 One error format (`core/errors.py`)
Every error, from validation to bugs, returns:

```json
{"error": {"code": "INSUFFICIENT_DATA", "message": "...", "details": {}, "request_id": "9f2c..."}}
```

The frontend handles one shape. `code` is machine-readable and `message` is for humans. The
**request id** links a user's error screen to the exact server log lines. Unexpected
exceptions return a generic 500: stack traces stay in logs because they leak internals.

A bug the tests caught: `JSONResponse(content, status_code)` was first called with arguments in
the wrong order. Tests like `test_unhandled_exception_returns_generic_500_without_internals`
exist to catch exactly this.

### 5.4 Middleware and logging
`core/middleware.py` runs around every request: assigns the request id, times the request, and
logs `GET /api/v1/health/ready -> 200 (8.5 ms)`. Set `LOG_FORMAT=json` to get one JSON object
per line, which log platforms can search by field.

### 5.5 CORS
Browsers block a page from `http://localhost:5173` reading responses from
`http://127.0.0.1:8000` unless the server allows that origin (**CORS**). We allow only listed
origins. In development the Vite proxy makes API calls same-origin anyway; CORS matters when
the frontend and API are deployed on different domains.

---

## 6. Password hashing (`core/security.py`)
We never store passwords, only an **Argon2id hash**: a one-way function with a random **salt**
(so equal passwords get different hashes) that is deliberately slow and memory-hungry (so
attackers cannot try billions of guesses per second on GPUs). Login = hash the attempt and
compare. Registration and JWT login are built in Milestone 3.

---

## 7. The frontend (`frontend/src/`)

| File | Role |
|---|---|
| `main.tsx` | Mounts React; provides TanStack Query and the router |
| `router.tsx` | URL → page mapping |
| `layouts/AppLayout.tsx` | Header, disclaimer, navigation, `<Outlet/>` for the page |
| `api/client.ts` | One Axios instance; converts every failure into `ApiError` |
| `features/system/useSystemStatus.ts` | TanStack Query hooks (fetch, cache, auto-refresh) |
| `features/system/SystemStatusPage.tsx` | Loading, error and success states |

**Server state vs UI state:** data owned by the server (portfolio values, prices) is cached by
**TanStack Query**, which handles loading flags, retries, background refresh and
de-duplication. That is why the page has no `useEffect` + `useState` fetching code.

Navigation only lists pages that work; each milestone adds its own.

---

## 8. Testing strategy

| Kind | Example | Needs DB? |
|---|---|---|
| Unit | `tests/unit/test_security.py`, `test_config.py` | No |
| Integration | `tests/integration/test_schema.py`, `test_health_api.py` | Yes (`mini_aladdin_test`) |
| Frontend component | `SystemStatusPage.test.tsx` (API mocked) | No |

`conftest.py` builds the test DB **using the real migrations**, then wraps each test in a
transaction that is rolled back, so tests are isolated and fast.

Current results: backend **42 passed** (96% coverage), frontend **9 passed**. ruff, strict mypy,
ESLint and `tsc` are all clean.

---

## 9. Common errors

| Error | Cause → fix |
|---|---|
| Alembic/uvicorn hang ~minutes at start | `localhost` → IPv6 `::1`; use `127.0.0.1` in `DATABASE_URL` |
| `connection refused` | Docker Desktop not running, or `docker compose up -d db` not run |
| `relation "users" does not exist` | Migrations not applied → `alembic upgrade head` |
| `ModuleNotFoundError: app` | Run commands from `backend/` with the venv active |
| `py` uses 3.9 | Always `py -3.12` or activate `.venv` |

---

## 10. Check your understanding

1. Why is `holdings` called a *projection*, and what would go wrong if it were edited directly?
2. Why does `/health/live` not query the database?
3. What do the `price > 0` and `high >= low` constraints protect against, given that the data
   comes from an unofficial provider?
4. Why would `0.1 + 0.2 != 0.3` matter for a cash ledger but not much for annualised volatility?
5. What would happen if you edited `models/portfolio.py` (added a column) and ran `pytest`
   without generating a migration?

**Next, Milestone 2 (Market data):** the provider interface, the yfinance adapter, a clearly
labelled demo dataset, validation, idempotent upserts, freshness tracking, and instrument search.
