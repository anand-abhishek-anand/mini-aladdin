# MLflow tracking server + model registry. Metadata lives in its own "mlflow" database in the
# project's PostgreSQL; model files live on the mlflow_artifacts volume and are served (proxied)
# by this server, so the backend and worker only need its URL.
FROM ghcr.io/mlflow/mlflow:v3.18.1

RUN pip install --no-cache-dir "psycopg[binary]==3.3.9"

COPY start.py /start.py
EXPOSE 5000
CMD ["python", "/start.py"]
