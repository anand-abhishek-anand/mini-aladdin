"""Celery: background jobs and the daily schedule.

* **Broker** (Redis): the API puts a message "run market.sync_all" on a queue.
* **Worker**: a separate process that takes messages off the queue and runs them, so a
  multi-minute bulk sync never blocks an HTTP request.
* **Beat**: a scheduler process that enqueues `market.sync_all` every weekday evening.

Run locally (from backend/, venv active; Windows needs the single-process "solo" pool):
    celery -A app.tasks.celery_app worker --pool=solo --loglevel=INFO
    celery -A app.tasks.celery_app beat --loglevel=INFO
"""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab

from app.core.config import get_settings
from app.core.logging import configure_logging

settings = get_settings()
configure_logging(settings.log_level, settings.log_format)

celery_app = Celery(
    "mini_aladdin",
    broker=settings.redis_url or "memory://",
    backend=settings.redis_url or "cache+memory://",
    include=["app.tasks.market_tasks", "app.tasks.portfolio_tasks", "app.tasks.ml_tasks"],
)
celery_app.conf.update(
    timezone="Asia/Kolkata",
    enable_utc=True,
    task_acks_late=True,  # a job is removed from the queue only after it finishes
    worker_prefetch_multiplier=1,  # long jobs: take one at a time
    task_track_started=True,
    result_expires=60 * 60 * 24,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"socket_connect_timeout": 3, "socket_timeout": 5},
    beat_schedule={
        "daily-market-sync": {
            "task": "market.sync_all",
            # After NSE closes (15:30 IST) and Yahoo has published the end-of-day bar.
            "schedule": crontab(
                hour=settings.market_sync_hour_ist,
                minute=settings.market_sync_minute_ist,
                day_of_week="mon-fri",
            ),
        }
    },
)
