"""Smoke test in the disposable backend after portal_fixture.py."""

import json
import time
from pathlib import Path

import nibabel as nib
import numpy as np
import requests

conf = json.loads(Path("/tmp/portal-test.json").read_text())
http = requests.Session()
http.headers.update(conf["headers"])
base = "http://localhost:8000"


def upload(n):
    data = np.zeros((48, 64, 24), np.int16)
    data[:12] = -1000
    data[20:40] = 100 + n
    img = nib.Nifti1Image(data, np.diag([-1.0, 1.0, 2.0, 1.0]))
    img.header.set_xyzt_units("mm")
    r = http.post(
        base + "/workspace/upload",
        files={"files": ("scan.nii", img.to_bytes())},
        data={"patient_id": conf["pid"]},
    )
    r.raise_for_status()
    return r.json()["task_id"]


def state(jid):
    return next(
        j for j in http.get(base + "/workspace").json()["jobs"] if j["id"] == jid
    )["state"]


def cancel(jid):
    http.post(base + "/jobs/" + jid + "/cancel").raise_for_status()


seed = int(time.time()) % 10000
a = upload(seed)
assert upload(seed) == a
b = upload(seed + 1)
assert state(b) == "queued"
cancel(b)
assert state(b) == "cancelled"
for _ in range(20):
    if state(a) == "running":
        break
    time.sleep(1)
assert state(a) == "running"
cancel(a)
for _ in range(20):
    if state(a) == "cancelled":
        break
    time.sleep(1)
assert state(a) == "cancelled"
print("Duplicate + queued and running cancellation passed", flush=True)
c = upload(seed + 2)
for _ in range(200):
    if state(c) in ("completed", "failed"):
        break
    time.sleep(3)
print("Small synthetic CPU inference:", state(c), flush=True)
assert state(c) == "completed"
