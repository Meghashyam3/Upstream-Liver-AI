"""Manual retention for failed uploads, plus read-only object inventory."""

import argparse
from datetime import datetime, timedelta

from app.records import Audit, Job, Revision
from database import Scan, SessionLocal
from object_storage import bucket, cache_key, client, remove, report_key


def retention(days, apply):
    if days < 1:
        raise ValueError("Use at least one day")
    with SessionLocal() as db:
        rows = (
            db.query(Job)
            .filter(
                Job.state.in_(("failed", "cancelled")),
                Job.updated < datetime.utcnow() - timedelta(days=days),
            )
            .with_for_update()
            .all()
        )
        print(len(rows), "expired jobs")
        if apply:
            for j in rows:
                if j.source:
                    remove(j.source)
                db.add(Audit(actor=j.owner, event="Retention cleanup " + j.id))
                db.delete(j)
            db.commit()


def inventory():
    with SessionLocal() as db:
        referenced = {j.source for j in db.query(Job) if j.source}
        for scan in db.query(Scan):
            referenced.update(
                [cache_key(scan.id), report_key(scan.id), f"cache/{scan.id}-ct.gz"]
            )
        for rev in db.query(Revision):
            referenced.update([rev.prefix + "masks.npz", rev.prefix + "report.pdf"])
    objects = [
        item
        for page in client().get_paginator("list_objects_v2").paginate(Bucket=bucket())
        for item in page.get("Contents", [])
        if item["Key"] not in referenced
    ]
    print(
        len(objects),
        "unlinked objects,",
        sum(o["Size"] for o in objects),
        "bytes. Review manually.",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--apply", action="store_true")
    args = p.parse_args()
    retention(args.days, args.apply)
    inventory()
