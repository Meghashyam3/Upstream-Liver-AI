"""Integration check in a disposable database only. Uses reference labels, never model metrics."""

import os
import sys

if os.environ.get("DISPOSABLE_PORTAL") != "yes":
    sys.exit("Requires disposable test database")
import json
import secrets
import zipfile
from pathlib import Path

import nibabel as nib
import numpy as np
import requests

from app import runner
from app.records import Job
from database import SessionLocal
from object_storage import put, upload_key

api = "http://localhost:8000"


def call(path, **kwargs):
    r = requests.post(api + path, **kwargs)
    r.raise_for_status()
    return r.json()


def account():
    u = dict(
        full_name="Test reviewer",
        password=secrets.token_hex(16),
        email=secrets.token_hex(8) + "@example.invalid",
    )
    call("/auth/register", json=u)
    return {"Authorization": "Bearer " + call("/auth/login", json=u)["access_token"]}


headers = account()
other = account()
p = call(
    "/patients",
    headers=headers,
    json=dict(patient_code=secrets.token_hex(5), patient_name="Test study"),
)


def fixture(root, db, jid):
    a = nib.load(root / "scan.nii")
    if a.shape[2] == 123:
        ref = nib.load("/tmp/ref.nii")
        assert np.allclose(a.affine, ref.affine)
        mask = np.asanyarray(ref.dataobj)
    else:
        mask = np.zeros(a.shape, np.uint8)
        mask[100:250, 100:240, 210:250] = 1
        mask[135:140, 130:139, 219:223] = 2
    mask = np.moveaxis(mask, -1, 0)
    np.save(root / "liver", mask > 0)
    np.save(root / "lesion", mask == 2)
    (root / "result.json").write_text(
        json.dumps(
            dict(
                classification="Test fixture only",
                liver_slices_detected=0,
                lesion_positive_slices=0,
                suspicious_slices=[],
                slice_confidences={},
            )
        )
    )


runner.infer = fixture
for large in [False, True]:
    key = upload_key("scan.nii")
    if large:
        with zipfile.ZipFile("/tmp/objects.zip") as z:
            with z.open(next(k for k in z.namelist() if k.startswith("uploads/"))) as f:
                put(key, f)
    else:
        with open("/tmp/ct.nii", "rb") as f:
            put(key, f)
    jid = secrets.token_hex(12)
    with SessionLocal() as db:
        from database import Patient

        owner = db.get(Patient, p["id"]).doctor_id
        db.add(
            Job(
                id=jid,
                patient_id=p["id"],
                owner=owner,
                source=key,
                name="demo.nii",
                thumbnail="",
            )
        )
        db.commit()
    runner.analyze.run(jid)
    with SessionLocal() as db:
        j = db.get(Job, jid)
        assert j.state == "completed", j.stage
        sid = j.scan_id
    for path in [
        "/task_status/" + jid,
        f"/studies/{sid}",
        f"/studies/{sid}/0/lesion",
        f"/scans/{sid}/visuals",
    ]:
        assert requests.get(api + path, headers=other).status_code in (403, 404)
    r = requests.get(api + f"/studies/{sid}/0/lesion", headers=headers)
    r.raise_for_status()
    Path("/tmp/export.nii.gz").write_bytes(r.content)
    output = nib.load("/tmp/export.nii.gz")
    if not large:
        ref = nib.load("/tmp/ref.nii")
        assert np.allclose(output.affine, ref.affine)
        assert np.array_equal(output.dataobj, np.asanyarray(ref.dataobj) == 2)
    print("Verified", sid, output.shape, flush=True)
    Path("/tmp/portal-test.json").write_text(
        json.dumps(dict(headers=headers, pid=p["id"], sid=sid))
    )
