import gzip
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

import nibabel as nib
import numpy as np
from celery.signals import worker_ready

from app.records import Job
from app.review import canonical, discard, snapshot
from app.task_queue import celery_app
from database import LesionResult, Scan, SessionLocal
from object_storage import cache_key, local_copy, put, remove


@worker_ready.connect
def recover_interrupted(**kwargs):
    def heartbeat():
        while True:
            Path("/tmp/upstream-alive").touch()
            time.sleep(25)

    if not os.getenv("UPSTREAM_LOCAL_DIR"):
        threading.Thread(target=heartbeat, daemon=True).start()
    # One worker per deployment. Interrupted processes cannot still own the job.
    with SessionLocal() as db:
        for j in (
            db.query(Job)
            .filter(Job.state.in_(("running", "cancelling")))
            .with_for_update()
        ):
            if j.state == "cancelling":
                remove(j.source)
                j.fingerprint = j.source = None
                j.stage = "Cancelled"
                j.state = "cancelled"
            else:
                j.stage = "Worker restarted. Retry from Activity."
                j.state = "failed"
        db.commit()


class Cancelled(Exception):
    pass


def checkpoint(db, jid, stage):
    j = db.query(Job).filter_by(id=jid).with_for_update().one()
    if j.state != "running":
        db.rollback()
        raise Cancelled()
    j.stage = stage
    j.updated = datetime.utcnow()
    db.commit()


def infer(root, db, jid):
    proc = subprocess.Popen(
        [sys.executable, "-m", "app.predict", str(root)],
        env={**os.environ, "TMPDIR": str(root)},
        start_new_session=True,
    )
    stage = root / "stage"
    try:
        while proc.poll() is None:
            try:
                if os.getenv("UPSTREAM_LOCAL_DIR") and (Path(os.environ["UPSTREAM_LOCAL_DIR"]).parent / "stop").exists():
                    raise RuntimeError("Local worker stopped")
                proc.wait(3)
            except subprocess.TimeoutExpired:
                message = stage.read_text() if stage.exists() else ""
                checkpoint(db, jid, message or "Loading models")
        if proc.returncode:
            raise RuntimeError("Model process failed")
    finally:
        if proc.poll() is None:
            if os.name == "nt":
                proc.kill()
            else:
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()


def save_visuals(file, **arrays):
    """Stream NPZ members with fast lossless compression for large CT volumes."""
    with ZipFile(file, "w", compression=ZIP_DEFLATED, compresslevel=1) as archive:
        for name, array in arrays.items():
            with archive.open(name + ".npy", "w", force_zip64=True) as entry:
                np.save(entry, array, allow_pickle=False)


@celery_app.task(name="workspace.analyze", acks_late=True)
def analyze(jid):
    key = rev = viewkey = None
    with SessionLocal() as db:
        j = db.query(Job).filter_by(id=jid).with_for_update().first()
        if not j or j.state != "queued":
            return
        source = j.source
        j.state = "running"
        j.started = datetime.utcnow()
        j.stage = "Validating CT"
        db.commit()
        try:
            with local_copy(source) as path:
                img = nib.load(path)
                root = path.parent
                infer(root, db, jid)
                checkpoint(db, jid, "Preparing overlays")
                result = json.loads((root / "result.json").read_text())
                liver, lesion = [
                    np.load(root / (layer + ".npy")) for layer in ["liver", "lesion"]
                ]
                raw = img.get_fdata(dtype=np.float32)
                unit = img.header.get_xyzt_units()[0]
                spacing = np.array(img.header.get_zooms())[[2, 0, 1]]
                j = db.get(Job, jid)
                scan = Scan(
                    patient_id=j.patient_id,
                    uploaded_file_name=j.name,
                    classification=result["classification"],
                    liver_slices=result["liver_slices_detected"],
                    lesion_slices=result["lesion_positive_slices"],
                    total_lesion_volume=float(lesion.sum()),
                )
                if os.getenv("UPSTREAM_LOCAL_DIR"):
                    checkpoint(db, jid, "Generating report")
                db.add(scan)
                db.flush()
                for k in result["suspicious_slices"]:
                    db.add(
                        LesionResult(
                            scan_id=scan.id, slice_number=k, lesion_detected=True
                        )
                    )
                key = cache_key(scan.id)
                with TemporaryFile() as buf:
                    save_visuals(
                        buf,
                        hu=raw,
                        affine=img.affine,
                        spatial_unit=unit,
                        original_spacing=spacing,
                        original_shape=liver.shape,
                        mask_spacing=spacing,
                        mask_to_original_scale=np.ones(3),
                        liver_mask=liver,
                        lesion_mask=lesion,
                        volume_hu=np.moveaxis(np.clip((raw + 100) / 300, 0, 1), 2, 0),
                    )
                    buf.seek(0)
                    put(key, buf)
                if not os.getenv("UPSTREAM_LOCAL_DIR"):
                    with SessionLocal() as progress:
                        checkpoint(progress, jid, "Generating report")
                j.model = result["model"]
                view = canonical(raw, img.affine)
                viewkey = f"cache/{scan.id}-ct.gz"
                with TemporaryFile() as payload:
                    with gzip.GzipFile(
                        fileobj=payload, mode="wb", compresslevel=1
                    ) as zipped:
                        for frame in np.moveaxis(view.dataobj, 2, 0):
                            zipped.write(
                                np.clip(frame, -32768, 32767)
                                .astype("<i2")
                                .tobytes(order="F")
                            )
                    payload.seek(0)
                    put(viewkey, payload)
                result["display"] = {
                    "X-Dim": ",".join(map(str, view.shape)),
                    "X-Unit": unit,
                    "X-Spacing": ",".join(map(str, view.header.get_zooms())),
                }
                masks = [
                    canonical(
                        np.moveaxis(m, 0, 2).astype("uint8"), img.affine
                    ).dataobj.astype(bool)
                    for m in (liver, lesion)
                ]
                from hashlib import sha256, file_digest
                def checksum(path):
                    with open(path,"rb") as stream:
                        return file_digest(stream,"sha256").hexdigest()
                result["details"] = (j.result or {}).get("details", {})
                from app.bundle import versions
                probabilities=None
                if (root/"scores.npy").exists():
                    crop=tuple(slice(*pair) for pair in result["configuration"]["crop"])
                    native=np.zeros(img.shape,dtype=np.float32)
                    native[crop]=np.load(root/"scores.npy",mmap_mode="r")
                    probabilities=canonical(native,img.affine).dataobj
                    if (probabilities[masks[1]] < .499).any():
                        raise ValueError("Score and lesion geometry mismatch")
                manifest = dict(versions=versions(), model_scores=probabilities is not None,software="Upstream 2", model=j.model, task="liver_lesions",
                    input_grid_sha256=j.fingerprint.split(":")[-1] if j.fingerprint else None,
                    lesion_checkpoint_sha256=checksum(os.path.join(os.environ["TOTALSEG_LESION_MODEL_DIR"],"fold_0","checkpoint_final.pth")),
                    liver_checkpoint_sha256=checksum(os.path.join(os.environ["TOTALSEG_LIVER_MODEL_DIR"],"fold_0","checkpoint_final.pth")),
                    started_utc=j.started.isoformat()+"Z",
                    processing_seconds=round((datetime.utcnow()-j.started).total_seconds(),2),
                    settings=result.get("configuration"))
                result["manifest"] = json.dumps(manifest,sort_keys=True, separators=(",",":"))
                result["manifest_hash"] = sha256(result["manifest"].encode()).hexdigest()
                j.result = result.copy()
                rev = snapshot(
                    db, scan, j, 0, "", "Draft", view.dataobj, view.affine, unit, *masks, probabilities=probabilities
                )
                db.refresh(j, with_for_update=True, attribute_names=["state"])
                if j.state != "running":
                    raise Cancelled()
                j.state = "completed"
                j.stage = "Completed"
                j.scan_id = scan.id
                j.result = dict(status="success", scan_id=scan.id, **result)
                j.source = None
                db.commit()
        except Exception as exc:
            db.rollback()
            logging.error("Job %s ended with %s", jid, type(exc).__name__)
            j = db.query(Job).filter_by(id=jid).with_for_update().one()
            if j.state == "completed":
                return
            cancelled = j.state == "cancelling"
            j.state = "cancelled" if cancelled else "failed"
            j.stage = (
                "Cancelled"
                if cancelled
                else f"RUN_FAILED at {j.stage or 'processing'}. Check worker resources and retry."
            )
            j.fingerprint = None if cancelled else j.fingerprint
            if cancelled:
                j.source = None
            db.commit()
            if key:
                remove(key)
            if viewkey:
                remove(viewkey)
            if rev:
                discard(rev)
            if not cancelled:
                return
        remove(source)
