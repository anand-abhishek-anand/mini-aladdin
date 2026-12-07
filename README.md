# Mini-Aladdin

An India-focused (NSE/BSE) **educational** investment-management, portfolio-analytics and
risk platform: full-stack engineering, quantitative finance, machine learning and agentic AI
in one integrated prototype.

> ⚠️ Educational prototype. Not investment advice. It never executes trades. Market data from
> Yahoo Finance (`yfinance`) is unofficial and delayed/historical, and is labelled as such.
> Inspired by the *categories* of capability in institutional platforms. No proprietary code,
> branding or interfaces are used.

**Status:** Milestone 1 (foundation) complete. See [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md).

## Stack

| Layer | Technology |
|---|---|
| Frontend | React 19, TypeScript, Vite, Tailwind CSS 4, React Router, TanStack Query, Axios |
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic |
| Database | PostgreSQL 17 (+ pgvector), via Docker |
| Later milestones | Redis + Celery, pandas/NumPy/SciPy, scikit-learn/XGBoost, SHAP, MLflow, LangGraph, Ollama, MCP |

Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · Schema: [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) ·
Learning notes: [docs/learning/](docs/learning/)

## Prerequisites (Windows 11)

* Python 3.12 (`py -3.12 --version`)
* Node.js 20+ (`node --version`)
* Docker Desktop, running
* Git

## Quick start: local development

From the repository root in PowerShell:

```powershell
Copy-Item .env.example .env        # then edit POSTGRES_PASSWORD (and the two URLs) and JWT_SECRET_KEY
docker compose up -d db            # PostgreSQL on 127.0.0.1:5432 (+ creates mini_aladdin_test)
```

Backend (terminal 1):

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
alembic upgrade head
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

## Everything in Docker

```powershell
docker compose up -d --build       # db + backend (runs migrations) + frontend (nginx)
```

Open http://localhost:3000. Stop with `docker compose down` (add `-v` to also delete the
database volume).

## Tests and quality checks

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pytest --cov=app                   # needs the db container running (uses mini_aladdin_test)
ruff check . ; ruff format --check . ; mypy app
```

```powershell
cd frontend
npm test ; npm run lint ; npm run typecheck ; npm run build
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| Backend or Alembic hangs for a long time, then errors | Use `127.0.0.1`, not `localhost`, in `DATABASE_URL`. On Windows `localhost` may resolve to IPv6 `::1`, where Docker is not listening |
| `password authentication failed` | The `.env` password differs from the one the DB volume was created with. Fix `.env`, or reset with `docker compose down -v` (deletes local data) |
| `TEST_DATABASE_URL is not set` | Copy the variable from `.env.example` into `.env` |
| `Activate.ps1 cannot be loaded` | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| Port 5432 already in use | Set `POSTGRES_PORT=5433` and update both URLs in `.env` |

## License

MIT (added in Milestone 11 with the full documentation set).
