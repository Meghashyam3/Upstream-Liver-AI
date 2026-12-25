"""Archive expiry. Dry-run unless explicitly enabled by the operator."""
import argparse
from datetime import datetime, timedelta
from types import SimpleNamespace
from app.api import delete_scan,delete_patient
from app.records import Archive,ArchivedAt,Audit
from database import SessionLocal,Doctor


def expire(days,apply):
    if days<1:
        raise ValueError("Positive retention required")
    cutoff=datetime.utcnow()-timedelta(days=days)
    with SessionLocal() as db:
        keys=db.query(ArchivedAt.kind,ArchivedAt.target).filter(ArchivedAt.created<cutoff).all()
    print(len(keys),"expired archive entries",flush=True)
    if not apply:
        return
    for kind,target in keys:
        with SessionLocal() as db:
            stamp=db.query(ArchivedAt).filter_by(kind=kind,target=target).filter(ArchivedAt.created<cutoff).with_for_update().first()
            entry=db.get(Archive,(kind,target))
            if not stamp or not entry:
                continue
            actor=db.get(Doctor,entry.owner)
            if actor is None:
                continue
            request=SimpleNamespace(state=SimpleNamespace(actor=actor.id),headers={"X-Confirm-Delete":f"DELETE {target}"})
            db.add(Audit(actor=actor.id,event=f"Retention purge {kind}/{target} after {days} days"))
            if kind=="scans":
                delete_scan(scan_id=target,request=request,current_doctor=actor,db=db)
            elif kind=="patients":
                delete_patient(patient_id=target,request=request,current_doctor=actor,db=db)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--days",type=int,default=90)
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    expire(args.days,args.apply)
