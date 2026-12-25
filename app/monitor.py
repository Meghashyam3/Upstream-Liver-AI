"""Check worker process heartbeat and dependencies without a Celery control request."""

import os
import sys
import time
from pathlib import Path

import psycopg2
from redis import Redis

from object_storage import bucket, client


def check():
    if time.time() - Path("/tmp/upstream-alive").stat().st_mtime > 120:
        raise RuntimeError("Worker heartbeat is stale")
    Redis.from_url(os.environ["REDIS_URL"], socket_timeout=2).ping()
    with psycopg2.connect(
        os.environ["DATABASE_URL"].replace("+psycopg2", ""), connect_timeout=3
    ) as db:
        with db.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM analysis_jobs WHERE state='running' AND updated < (now() AT TIME ZONE 'UTC') - interval '15 minutes'"
            )
            if cur.fetchone()[0]:
                raise RuntimeError("Analysis has stopped reporting progress")
    client().head_bucket(Bucket=bucket())


if __name__ == "__main__":
    try:
        check()
    except Exception as exc:
        print(
            "Worker dependency or progress check failed:",
            type(exc).__name__,
            file=sys.stderr,
        )
        sys.exit(1)
