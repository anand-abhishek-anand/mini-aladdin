"""Create the "mlflow" database on first start (the Postgres volume may predate MLflow), then
run the tracking server. Credentials come from the environment (.env), never from this file.

The store URI (which contains the password) is passed through the environment variable
MLFLOW_BACKEND_STORE_URI, not as a command-line argument: arguments are visible to anyone who
can list processes (`ps`, `docker top`).
"""

import os
from urllib.parse import quote_plus

import psycopg

user = os.environ["POSTGRES_USER"]
password = os.environ["POSTGRES_PASSWORD"]
host = os.environ.get("POSTGRES_HOST", "db")
database = os.environ.get("MLFLOW_DATABASE", "mlflow")
port = os.environ.get("MLFLOW_PORT", "5000")  # where the host publishes it

with psycopg.connect(
    host=host,
    user=user,
    password=password,
    dbname=os.environ.get("POSTGRES_DB", "postgres"),
    autocommit=True,
) as conn:
    exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,)).fetchone()
    if not exists:
        conn.execute(f'CREATE DATABASE "{database}"')
        print(f"created database {database}", flush=True)

# MLflow 3 also starts a job runner and 8 queue consumers (~230 MB each) for its GenAI
# evaluation features. Model tracking and the registry do not need them.
os.environ.setdefault("MLFLOW_SERVER_ENABLE_JOB_EXECUTION", "false")
os.environ["MLFLOW_BACKEND_STORE_URI"] = (
    f"postgresql+psycopg://{quote_plus(user)}:{quote_plus(password)}@{host}:5432/{database}"
)
os.execvp(
    "mlflow",
    [
        "mlflow",
        "server",
        "--host", "0.0.0.0",
        "--port", "5000",
        "--workers", "1",  # one request-handling process instead of the default four
        "--artifacts-destination", "/mlartifacts",
        "--serve-artifacts",
        # Host-header check (DNS-rebinding protection): the names this server is reached by.
        "--allowed-hosts",
        "mlflow,mlflow:5000,localhost,localhost:5000,127.0.0.1,127.0.0.1:5000,"
        f"localhost:{port},127.0.0.1:{port}",
    ],
)
