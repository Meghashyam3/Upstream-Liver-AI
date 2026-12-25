"""Run inside the worker with python on stdin. No network storage or real jobs."""
import os
import tempfile
from pathlib import Path
from contextlib import nullcontext
import gzip
import json
import hashlib

import nibabel as nib
import numpy as np

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
from app import runner, review, records, workspace
from database import Patient
from fastapi import UploadFile
from unittest.mock import patch
from database import SessionLocal, engine

assert engine.url.database == ":memory:"
records.migrate()
objects = {}
runner.put = review.put = lambda key, source: objects.update({key: source.read()})
runner.remove = review.remove = lambda key: objects.pop(key, None)


def fixture(root, db, jid):
    mask = np.zeros((8, 32, 32), dtype=bool)
    mask[:, 2:30, 2:30] = True
    np.save(root / "liver.npy", mask)
    mask[:] = False
    mask[2:4, 12:16, 12:16] = True
    np.save(root / "lesion.npy", mask)
    (root / "result.json").write_text(json.dumps(dict(
        classification="Synthetic", liver_slices_detected=8, lesion_positive_slices=2,
        suspicious_slices=[2,3], model="Synthetic", configuration={"device":"cpu"})))


runner.infer = fixture
with tempfile.TemporaryDirectory() as tmp, SessionLocal() as db:
    path = Path(tmp) / "scan.nii"
    img = nib.Nifti1Image(np.arange(8192,dtype=np.int16).reshape(32,32,8),np.eye(4))
    img.header.set_xyzt_units("mm")
    nib.save(img,path)
    runner.local_copy = lambda key: nullcontext(path)
    db.add(Patient(id=1,patient_code="synthetic",patient_name="Demo",doctor_id=1))
    db.commit()
    def submit(preview):
        with path.open("rb") as stream:
            file=UploadFile(file=stream,filename="volume.nii",size=path.stat().st_size)
            return workspace.submit(db,1,1,[file],preview=preview)
    assert submit(True)["image"]
    with patch.object(workspace,"put",runner.put),patch.object(workspace.celery_app,"send_task") as send:
        jid=submit(False)["task_id"]
        send.assert_called_once()
    job=db.get(records.Job,jid)
    cwd=Path.cwd()
    try:
        if not os.getenv("TOTALSEG_LESION_MODEL_DIR"):
            # CI uses disposable model files solely for the manifest checksum.
            os.chdir(tmp)
            os.environ["TOTALSEG_LESION_MODEL_DIR"]=tmp
            os.environ["TOTALSEG_LIVER_MODEL_DIR"]=tmp
            for filename in ("fold_0/checkpoint_final.pth",):
                file=Path(tmp)/filename
                file.parent.mkdir()
                file.write_bytes(b"synthetic")
        runner.analyze.run(jid)
    finally:
        os.chdir(cwd)
    db.refresh(job)
    assert job.state=="completed", job.stage
    digest=hashlib.sha256(job.result["manifest"].encode()).hexdigest()
    assert digest==job.result["manifest_hash"]
    assert job.result["details"]["phase"]=="Unknown"
    assert any(k.endswith(".pdf") and v.startswith(b"%PDF") for k,v in objects.items())
    buf=review.export(np.ones((4,4,4)),np.eye(4),"mm",digest)
    assert digest.encode() in gzip.decompress(buf)
    print("Worker fixture, report, manifest and mask export passed")

from app import api
from types import SimpleNamespace
from fastapi import HTTPException
routes={(r.path,next(iter(r.methods))):r.endpoint for r in api.app.routes if getattr(r,"methods",None) and len(r.methods)==1}
with tempfile.TemporaryDirectory() as export_dir, SessionLocal() as db:
    user=SimpleNamespace(id=1)
    workspace.masks=lambda r:(np.ones((32,32,8),dtype=bool),np.pad(np.ones((4,4,2),dtype=bool),((12,16),(12,16),(2,4))))
    workspace.grid=lambda sid:(np.zeros((32,32,8),dtype=np.float32),np.eye(4),"mm")
    review.masks=workspace.masks
    decisions={"1":"Dismissed"}
    routes["/studies/{sid}/{number}/decisions","PUT"](1,0,decisions,user,db)
    req=workspace.Review(base=0,notes="",strokes=[],decisions=decisions,finalize=True,marks=[dict(kind="Ruler",axis=0,start=[0,0,0],end=[1,1,0])])
    routes["/studies/{sid}","POST"](1,req,user,db)
    item=routes["/studies/{sid}","GET"](1,user,db)[0]
    assert item["status"]=="Finalized" and item["marks"] and item["findings"][0]["decision"]=="Dismissed"
    export=routes["/studies/{sid}/{number}/{kind}","GET"]
    assert len(export(1,1,"csv",user,db).body.splitlines())==1
    assert item["metrics"]["lesion_dice"]==0 and item["metrics"]["voxels_removed"]==32
    assert "lesion_dice" in export(1,1,"agreement",user,db).body.decode()
    import asyncio,io,zipfile
    from app import bundle
    bundle.grid=workspace.grid
    bundle.masks=workspace.masks
    def pdf_copy(key):
        pdf=Path(export_dir)/"report.pdf"
        pdf.write_bytes(objects[key])
        return nullcontext(pdf)
    bundle.local_copy=pdf_copy
    async def collect(response):
        return b"".join([part async for part in response.body_iterator])
    with zipfile.ZipFile(io.BytesIO(asyncio.run(collect(export(1,1,"bundle",user,db))))) as z:
        assert {"report.pdf","liver.nii.gz","lesion.nii.gz","manifest.json","agreement.csv","candidates.csv","README.txt","dicom/SEG.dcm"}<=set(z.namelist())
        assert hashlib.sha256(z.read("manifest.json")).hexdigest()==digest
    print("Reproducibility bundle passed")
    correction=workspace.Review(base=1,notes="",strokes=[],decisions={},finalize=False,
        changes=[dict(bit=2,runs=[[1024+32+1,2]])])
    routes["/studies/{sid}","POST"](1,correction,user,db)
    updated=routes["/studies/{sid}","GET"](1,user,db)[0]
    assert updated["number"]==2 and len(updated["findings"])==2
    assert any(f.get("edited") for f in updated["findings"])
    assert any("boundary" in flag for flag in updated["flags"])
    print("Sparse edit, candidate and revision flags passed")
    os.environ["READ_ONLY_USER_IDS"]="1"
    try:
        export(1,1,"json",user,db)
        raise AssertionError("Viewer exported JSON")
    except HTTPException as e:
        assert e.status_code==403
    print("Draft, finalize, annotations, CSV and permissions passed")
