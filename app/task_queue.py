"""Shared Celery configuration for producers and the inference worker."""
import os
from pathlib import Path

from celery import Celery
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
celery_app = Celery("oncology_tasks", broker=redis_url, backend="cache+memory://" if os.getenv("UPSTREAM_LOCAL_DIR") else redis_url)


def enqueue_scan(patient_id: int, upload_key: str, filename: str):
    return celery_app.send_task("process_ct_scan", args=(patient_id, upload_key, filename))
