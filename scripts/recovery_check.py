"""Run only in a disposable worker container. Never access real records or objects."""
import os
os.environ["DATABASE_URL"]="sqlite:///:memory:"
from io import BytesIO
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace
from contextlib import nullcontext
from unittest.mock import patch
import nibabel as nib
import numpy as np
from fastapi import HTTPException, UploadFile
from app import api, runner, workspace, records
from database import SessionLocal,engine,Patient
assert engine.url.database==":memory:"
records.migrate()
records.migrate()
routes={r.path:r.endpoint for r in api.app.routes if hasattr(r,"endpoint")}
def upload(data):
    return UploadFile(file=BytesIO(data),size=len(data),filename="scan.nii")
def reject(code,fn):
    try: fn()
    except HTTPException as e: assert e.status_code==code,e
    else: raise AssertionError(code)
with TemporaryDirectory() as folder, SessionLocal() as db:
    path=Path(folder)/"scan.nii"
    img=nib.Nifti1Image(np.arange(8192,dtype=np.int16).reshape(32,32,8)-1024,np.eye(4))
    img.header.set_xyzt_units("mm")
    nib.save(img,path)
    payload=path.read_bytes()
    db.add(Patient(id=1,patient_code="SYN",patient_name="Demo",doctor_id=1))
    db.commit()
    def submit(data=payload):
        return workspace.submit(db,1,1,[upload(data)])
    reject(422,lambda:submit(payload[:150]))
    fake=upload(payload)
    fake.size=workspace.MAX_BYTES+1
    reject(413,lambda:workspace.submit(db,1,1,[fake],preview=True))
    labels=nib.Nifti1Image(np.zeros((32,32,8),dtype=np.uint8),np.eye(4))
    reject(422,lambda:submit(labels.to_bytes()))
    with patch.object(workspace,"put"),patch.object(workspace,"remove"),patch.object(workspace.celery_app,"send_task") as send:
        first=submit()
        again=submit()
        assert again["task_id"]==first["task_id"] and again["status"]=="queued"
        send.assert_called_once()
        user=SimpleNamespace(id=1)
        action=routes["/jobs/{jid}/{action}"]
        action(first["task_id"],"cancel",None,user,db)
        cancelled=workspace.owned(db,1,first["task_id"])
        assert cancelled.state=="cancelled" and not cancelled.source and not cancelled.fingerprint
        reject(409,lambda:action(first["task_id"],"delete",None,user,db))
        action(first["task_id"],"delete",{"confirmation":"DELETE"},user,db)
        print("Mask, size limit, duplicate prevention, cancellation and deletion checks passed")
    assert db.query(records.Job).count()==0
    assert workspace.submit(db,1,1,[upload(payload)],preview=True)["shape"]
    with patch.object(workspace,"put"),patch.object(workspace.celery_app,"send_task",side_effect=ConnectionError):
        reject(503,submit)
    job=db.query(records.Job).one()
    assert job.state=="failed"
    jid=job.id
    reject(404,lambda:workspace.owned(db,2,jid))
    def retry():
        with patch.object(workspace.celery_app,"send_task") as send:
            routes["/jobs/{jid}/{action}"](jid,"retry",None,SimpleNamespace(id=1),db)
            send.assert_called_once()
        db.refresh(job)
        assert job.state=="queued"
    retry()
    job.state="running"
    db.commit()
    with patch.object(runner.threading,"Thread"):
        runner.recover_interrupted()
    db.refresh(job)
    assert job.state=="failed" and "restart" in job.stage
    retry()
    with patch.object(runner,"local_copy",side_effect=ConnectionError):
        runner.analyze.run(jid)
    db.refresh(job)
    assert job.state=="failed" and job.source
    retry()
    with patch.object(runner,"local_copy",return_value=nullcontext(path)),patch.object(runner,"infer",side_effect=RuntimeError):
        runner.analyze.run(jid)
    db.refresh(job)
    assert job.state=="failed" and job.source
    retry()
print("Interrupted upload, account isolation, queue failure, restart recovery, storage failure, inference failure and retry passed")
