import base64
import csv
import io
from fastapi.responses import StreamingResponse
from app.records import Agreement, Annotation, Draft, Quality, ArchivedAt
from app.measurements import included, rounded
import nibabel as nib
import pydicom
from zipfile import ZipFile
from types import SimpleNamespace
from collections import Counter
import gzip
import os
import shutil
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4

import numpy as np
from fastapi import Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.imaging import MAX_BYTES, dicom_series, inspect_volume, require
from app.records import ACTIVE, Archive, Audit, Job, Revision, migrate
from app.review import canonical, discard, export, grid, masks, snapshot, stroke_masks
from app.task_queue import celery_app
from database import Patient, Scan, SessionLocal, get_db
from object_storage import put, remove, upload_key


class Stroke(BaseModel):
    layer: Literal["liver", "lesion"]
    point: tuple[int, int, int]
    radius: int = Field(ge=1, le=24)
    paint: bool


class Mark(BaseModel):
    kind: Literal["Ruler","ROI"]
    axis: int = Field(ge=0,le=2)
    start: tuple[int,int,int]
    end: tuple[int,int,int]


class Changes(BaseModel):
    bit: Literal[1,2]
    runs: list[tuple[int,int]] = Field(max_length=300000)


class Review(BaseModel):
    review_seconds:int=Field(default=0,ge=0,le=86400)
    changes: list[Changes] = Field(default_factory=list,max_length=2)
    marks: list[Mark] = Field(default_factory=list,max_length=128)
    base: int
    strokes: list[Stroke] = Field(max_length=30000)
    decisions: dict[str, Literal["Pending", "Accepted", "Dismissed"]]
    notes: str = Field(max_length=4000)
    finalize: bool = False


def owned(db, owner, jid, lock=False):
    q = db.query(Job).filter_by(id=jid, owner=owner)
    j = (q.with_for_update() if lock else q).first()
    if not j:
        raise HTTPException(404, "Job unavailable")
    return j


def lookup(db, owner, sid, lock=False):
    q = db.query(Scan).join(Patient).filter(Scan.id == sid, Patient.doctor_id == owner)
    s = (q.with_for_update() if lock else q).first()
    if not s:
        raise HTTPException(404, "Scan unavailable")
    return s


def revisions(db, sid):
    return db.query(Revision).filter_by(scan_id=sid).order_by(Revision.number.desc())


def cleanup(db, pid, sid=None):
    q = db.query(Job).filter_by(patient_id=pid)
    if sid is not None:
        q = q.filter_by(scan_id=sid)
    jobs = q.with_for_update().all()
    if any(j.state in ACTIVE for j in jobs):
        raise HTTPException(409, "Cancel active jobs first.")
    for j in jobs:
        if j.source:
            remove(j.source)
        if j.scan_id:
            remove(f"cache/{j.scan_id}-ct.gz")
            for r in revisions(db, j.scan_id):
                discard(r)
                db.delete(r)
        db.delete(j)
    db.flush()


def dispatch(db, j):
    jid = j.id
    db.commit()
    try:
        if not os.getenv("UPSTREAM_LOCAL_DIR"):
            celery_app.send_task("workspace.analyze", args=[jid], task_id=jid, retry=False)
    except Exception:
        db.query(Job).filter_by(id=jid, state="queued").update(
            dict(state="failed", stage="Queue unavailable. Retry.")
        )
        db.commit()
        raise HTTPException(503, "Queue unavailable. Retry from dashboard.")
    return dict(task_id=jid, status="processing")


def series_files(files, folder, selected):
    if len(files) == 1 and (files[0].filename or "").lower().endswith(".zip"):
        expanded = []
        with ZipFile(files[0].file) as archive:
            entries = [e for e in archive.infolist() if not e.is_dir()]
            for entry in entries:
                parts=entry.filename.replace(chr(92),"/").split("/")
                require(not entry.flag_bits & 1 and ".." not in parts and parts[0] and ":" not in parts[0]
                        and (entry.external_attr>>16)&0o170000 != 0o120000,
                        "Unsupported CT archive path or encrypted entry.")
            require(len(entries) <= 4096 and sum(e.file_size for e in entries) <= MAX_BYTES,
                    "Series too large after decompression.")
            for i, entry in enumerate(entries):
                path = Path(folder) / str(i)
                with archive.open(entry) as src, path.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                expanded.append(SimpleNamespace(file=path))
        files = expanded
    groups = {}
    for f in files:
        try:
            d = pydicom.dcmread(f.file, stop_before_pixels=True)
        except pydicom.errors.InvalidDicomError:
            continue
        finally:
            if not isinstance(f.file, Path):
                f.file.seek(0)
        if getattr(d,"Modality","") == "CT" and getattr(d,"SeriesInstanceUID",None):
            groups.setdefault((d.StudyInstanceUID,d.SeriesInstanceUID), []).append((f,d))
    require(groups, "Choose a CT series. No DICOM CT images found.")
    choices = []
    for i, group in enumerate(groups.values()):
        d = group[0][1]
        choices.append(dict(index=i, slices=len(group), thickness=float(getattr(d,"SliceThickness",0) or 0),
            tags=sum(bool(getattr(d,k,None)) for k in ("PatientName","PatientID","PatientBirthDate","AccessionNumber"))))
    if selected == -1:
        selected = 0
    require(0 <= selected < len(choices), "Select one CT series.")
    return [f for f,_ in list(groups.values())[selected]], choices


def submit(db, owner, pid, files, preview=False, study="", label="", phase="Unknown", series=0):
    if not preview and not db.query(Patient).filter_by(id=pid, doctor_id=owner).first():
        raise HTTPException(404, "Patient unavailable")
    db.rollback()
    if study:
        try:
            study = datetime.strptime(study, "%Y-%m-%d").date().isoformat()
        except ValueError:
            raise HTTPException(422, "Invalid scan date.")
    name = Path(files[0].filename or "CT").name[:240]
    if sum(f.size or 0 for f in files) > MAX_BYTES:
        raise HTTPException(413, "Upload exceeds 768 MiB.")
    choices = []
    with TemporaryDirectory() as folder:
        if shutil.disk_usage(folder).free < 3*sum(f.size or 0 for f in files):
            raise HTTPException(507,"Insufficient temporary storage for this upload.")
        try:
            if len(files) == 1 and name.lower().endswith((".nii", ".nii.gz")):
                path = Path(folder) / (
                    "scan.nii.gz" if name.lower().endswith(".gz") else "scan.nii"
                )
                with path.open("wb") as dst:
                    shutil.copyfileobj(files[0].file, dst)
                if path.name.endswith(".gz"):
                    with gzip.open(path) as source:
                        remaining=MAX_BYTES
                        while block:=source.read(1024*1024):
                            remaining-=len(block)
                            require(remaining>=0,"Series too large after decompression.")
            else:
                files, choices = series_files(files, folder, series)
                if len(choices)>1 and series == -1:
                    require(preview, "Select one CT series.")
                    return dict(choices=choices)
                require(len(files)>1,"Choose a complete CT series with multiple slices.")
                path = Path(folder) / "scan.nii"
                name = "DICOM series"
                study = dicom_series(files, path) or study
            digest, thumb, shape = inspect_volume(path)
        except Exception as exc:
            msg = (
                str(exc)
                if type(exc) == ValueError
                and str(exc).startswith(
                    (
                        "This looks",
                        "Invalid CT",
                        "Unsupported CT",
                        "Mixed or",
                        "Select one",
                        "Choose a",
                        "Missing,",
                        "Series too",
                    )
                )
                else "Unreadable or unsupported CT. Check the selected files."
            )
            raise HTTPException(422, msg) from exc
        encoded = base64.b64encode(thumb).decode()
        if preview:
            img = nib.load(path)
            return dict(image=encoded, shape=shape, study=study, choices=choices,
                unit=img.header.get_xyzt_units()[0], spacing=list(map(float,img.header.get_zooms())), orientation="".join(nib.aff2axcodes(img.affine)))
        patient = (
            db.query(Patient)
            .filter_by(id=pid, doctor_id=owner)
            .with_for_update()
            .first()
        )
        if not patient:
            raise HTTPException(404, "Patient unavailable")
        if db.get(Archive, ("patients", pid)):
            raise HTTPException(409, "Restore this subject before uploading.")
        fingerprint = f"{pid}:cpu-v2-297-591:{digest}"
        old = db.query(Job).filter_by(fingerprint=fingerprint).first()
        if old:
            return dict(task_id=old.id, status=old.state)
        key = upload_key(path.name)
        with path.open("rb") as stream:
            put(key, stream)
        j = Job(
            id=uuid4().hex,
            patient_id=pid,
            owner=owner,
            source=key,
            name="CT study",
            result={"details": {"label":label.strip(), "phase":phase}},
            fingerprint=fingerprint,
            study=study[:32],
            thumbnail=encoded,
        )
        db.add(j)
        try:
            db.flush()
        except Exception:
            remove(key)
            raise
        return dispatch(db, j)


def role(uid):
    viewers = os.getenv("READ_ONLY_USER_IDS", "").replace(" ", "").split(",")
    if str(uid) in viewers:
        return "Viewer"
    return "Admin" if str(uid) in os.getenv("ADMIN_USER_IDS","").replace(" ","").split(",") else "Reviewer"


def confirm_delete(db, request, kind, target):
    entry = db.query(Archive).filter_by(kind=kind, target=target,
        owner=request.state.actor).with_for_update().first()
    if not entry or request.headers.get("X-Confirm-Delete") != f"DELETE {target}":
        raise HTTPException(409, "Archive first and confirm the record ID.")
    db.query(ArchivedAt).filter_by(kind=kind,target=target).delete()
    db.delete(entry)


def install(app, auth, stream):
    migrate()

    @app.middleware("http")
    async def private(request: Request, call_next):
        if (
            request.method in ("POST", "PUT")
            and request.headers.get("content-length") is None
        ):
            return JSONResponse({"detail": "Content length required"}, 411)
        if int(request.headers.get("content-length", 0)) > MAX_BYTES + 2**20:
            return JSONResponse({"detail": "Upload too large"}, 413)
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cross-Origin-Opener-Policy"]="same-origin"
        response.headers["Cross-Origin-Embedder-Policy"]="require-corp"
        response.headers["Cross-Origin-Resource-Policy"]="same-origin"
        response.headers["Referrer-Policy"]="no-referrer"
        response.headers["Permissions-Policy"]="camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; worker-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'self'"
        route = request.scope.get("route")
        if (
            route
            and getattr(request.state, "actor", None)
            and not request.url.path.startswith("/task_status")
            and request.url.path not in ("/workspace", "/workspace/events")
        ):
            with SessionLocal() as session:
                session.add(
                    Audit(
                        actor=request.state.actor,
                        event=f"{request.method} {request.url.path} {response.status_code}",
                    )
                )
                session.commit()
        return response

    @app.post("/archive/{kind}/{target}/{action}")
    def archive(kind: Literal["patients", "scans"], target: int,
                action: Literal["archive", "restore"], user=Depends(auth),
                db: Session = Depends(get_db)):
        if kind == "patients":
            subject = db.query(Patient).filter_by(id=target, doctor_id=user.id).with_for_update().first()
            if not subject:
                raise HTTPException(404, "Subject unavailable")
            if db.query(Job).filter(Job.patient_id == target, Job.state.in_(ACTIVE)).first():
                raise HTTPException(409, "Wait for active jobs to finish.")
        else:
            lookup(db, user.id, target, True)
        entry = db.get(Archive, (kind, target))
        if action == "archive" and not entry:
            db.add(Archive(kind=kind, target=target, owner=user.id))
            db.merge(ArchivedAt(kind=kind,target=target,created=datetime.utcnow()))
        elif action == "restore" and entry:
            db.query(ArchivedAt).filter_by(kind=kind,target=target).delete()
            db.delete(entry)
        db.commit()
        return {"ok": True}

    @app.get("/workspace/events")
    def events(user=Depends(auth), db: Session = Depends(get_db)):
        query=db.query(Audit)
        if role(user.id)!="Admin":
            query=query.filter_by(actor=user.id)
        rows=query.order_by(Audit.id.desc()).limit(100)
        return [dict(id=r.id, created=r.created, event=f"User {r.actor} / {r.event}") for r in rows]

    @app.get("/workspace/config")
    def config():
        return {"registration": os.getenv("ALLOW_REGISTRATION", "1") == "1"}

    @app.post("/workspace/upload")
    def upload(
        patient_id: int = Form(...),
        files: list[UploadFile] = File(...),
        preview: bool = Form(False),
        label: str = Form("",max_length=64),
        phase: Literal["Unknown","Non-contrast","Arterial","Portal venous","Delayed"] = Form("Unknown"),
        series: int = Form(-1),
        confirmed: bool = Form(False),
        study: str = Form(""),
        user=Depends(auth),
        db: Session = Depends(get_db),
    ):
        if not confirmed:
            raise HTTPException(422, "Confirm de-identified or synthetic data first.")
        return submit(db, user.id, patient_id, files, preview, study, label, phase, series)

    @app.get("/workspace")
    def dashboard(user=Depends(auth), db: Session = Depends(get_db)):
        jobs = db.query(Job).filter_by(owner=user.id).order_by(Job.created.desc()).all()
        scans = (
            db.query(Scan)
            .join(Patient)
            .filter(Patient.doctor_id == user.id)
            .order_by(Scan.created_at.desc())
        )
        latest = {}
        from sqlalchemy import func
        newest = db.query(Revision.scan_id,func.max(Revision.number).label("number")).group_by(Revision.scan_id).subquery()
        for r in (db.query(Revision).join(Scan).join(Patient).filter(Patient.doctor_id==user.id)
                  .join(newest,(Revision.scan_id==newest.c.scan_id)&(Revision.number==newest.c.number))):
            if r.scan_id not in latest:
                latest[r.scan_id] = dict(number=r.number, counts=Counter(f["decision"] for f in r.findings),
                    largest=max((f["diameter"] for f in r.findings if f.get("diameter")), default=None),
                    updated=r.created)
        waiting = [
            i
            for (i,) in db.query(Job.id).filter_by(state="queued").order_by(Job.created)
        ]
        return dict(
            role=role(user.id),
            archived=[dict(kind=a.kind, id=a.target) for a in db.query(Archive).filter_by(owner=user.id)],
            jobs=[
                dict(
                    id=j.id,
                    pid=j.patient_id,
                    scan=j.scan_id,
                    state=j.state,
                    stage=j.stage,
                    created=j.created,
                    updated=j.updated,
                    started=j.started,
                    position=waiting.index(j.id) + 1 if j.id in waiting else None,
                    study=j.study,
                    model=j.model,
                    details=(j.result or {}).get("details",{}),
                    manifest=(j.result or {}).get("manifest_hash"),
                    configuration=(j.result or {}).get("configuration"),
                )
                for j in jobs
            ],
            scans=[
                dict(
                    id=s.id,
                    pid=s.patient_id,
                    date=s.created_at,
                    status=s.status,
                    name=f"Study {s.id}", candidate_summary=latest.get(s.id),
                    summary={"Possible liver lesion detected": "Liver lesion candidates for review",
                             "No suspicious lesions detected": "No candidates marked by AI"}.get(
                                 s.classification, s.classification),
                )
                for s in scans
            ],
        )

    @app.get("/jobs/{jid}/manifest")
    def manifest(jid: str, user=Depends(auth), db: Session = Depends(get_db)):
        job = owned(db,user.id,jid)
        content = (job.result or {}).get("manifest")
        if not content:
            raise HTTPException(404,"Manifest unavailable for this run.")
        return Response(content, media_type="application/json",
                        headers={"Content-Disposition": 'attachment; filename="manifest.json"'})

    @app.get("/jobs/{jid}/thumbnail")
    def thumbnail(jid: str, user=Depends(auth), db: Session = Depends(get_db)):
        return Response(
            base64.b64decode(owned(db, user.id, jid).thumbnail), media_type="image/png"
        )

    @app.get("/task_status/{jid}")
    def status(jid: str, user=Depends(auth), db: Session = Depends(get_db)):
        j = owned(db, user.id, jid)
        return dict(
            task_id=jid,
            task_status={
                "failed": "FAILURE",
                "cancelled": "FAILURE",
                "completed": "SUCCESS",
            }.get(j.state, "PROGRESS"),
            task_result=j.result,
            message=j.stage,
        )

    @app.post("/jobs/{jid}/{action}")
    def control(
        jid: str,
        action: Literal["cancel", "retry", "delete"],
        payload: dict | None = None,
        user=Depends(auth),
        db: Session = Depends(get_db),
    ):
        j = owned(db, user.id, jid, True)
        if action == "retry" and db.get(Archive, ("patients",j.patient_id)):
            raise HTTPException(409,"Restore this subject before retrying.")
        if action == "cancel" and j.state in ("queued", "running"):
            if j.state == "queued":
                remove(j.source)
                j.source = j.fingerprint = None
                j.state = "cancelled"
                j.stage = "Cancelled"
            else:
                j.state = "cancelling"
                j.stage = "Stopping analysis"
        elif action == "retry" and j.state == "failed" and j.source:
            j.state = "queued"
            j.stage = "Waiting in queue"
            j.started = None
            j.created = datetime.utcnow()
            return dispatch(db, j)
        elif action == "delete" and j.state in ("failed", "cancelled"):
            if payload != {"confirmation": "DELETE"}:
                raise HTTPException(409, "Confirm deletion first.")
            if j.source:
                remove(j.source)
            db.delete(j)
        else:
            raise HTTPException(409, "Job state changed. Refresh the dashboard.")
        db.commit()
        return dict(ok=True)

    def marks_for(db,r):
        row=db.get(Annotation,r.id)
        return row.data if row else []

    @app.put("/studies/{sid}/{number}/decisions")
    def draft(sid:int,number:int,choices:dict[str,Literal["Pending","Accepted","Dismissed"]],
              user=Depends(auth),db:Session=Depends(get_db)):
        lookup(db,user.id,sid,True)
        r=revisions(db,sid).first()
        if not r or r.number!=number:
            raise HTTPException(409,"Revision changed. Reopen this study.")
        if set(choices)!={str(f["id"]) for f in r.findings}:
            raise HTTPException(422,"Candidate list changed. Reopen this study.")
        db.merge(Draft(revision=r.id,decisions=choices))
        db.commit()
        return {"ok":True}

    @app.get("/studies/{sid}")
    def study(sid: int, user=Depends(auth), db: Session = Depends(get_db)):
        lookup(db, user.id, sid)
        return [
            dict(
                number=r.number,
                status=r.status,
                author=r.author,
                created=r.created,
                notes=r.notes,
                findings=r.findings,
                marks=marks_for(db,r),
                metrics=getattr(db.get(Agreement,r.id),'data',{}),
                flags=getattr(db.get(Quality,r.id),"flags",None),
                draft=getattr(db.get(Draft,r.id),"decisions",None) if role(user.id)!="Viewer" else None,
            )
            for r in revisions(db, sid)
        ]

    @app.get("/studies/{sid}/ct.gz")
    def volume_file(sid:int,request:Request,user=Depends(auth),db:Session=Depends(get_db)):
        """Byte offsets refer to the compressed representation."""
        import re
        from object_storage import client,bucket
        lookup(db,user.id,sid)
        job=db.query(Job).filter_by(scan_id=sid,owner=user.id).first()
        if not job or not (job.result or {}).get("display"):
            raise HTTPException(404,"Volume unavailable.")
        key=f"cache/{sid}-ct.gz"
        storage=client()
        size=storage.head_object(Bucket=bucket(),Key=key)["ContentLength"]
        start,end=0,size-1
        byte_range=request.headers.get("range")
        headers={"Accept-Ranges":"bytes",**job.result["display"]}
        if byte_range:
            match=re.fullmatch(r"bytes=([0-9]{1,15})-([0-9]{0,15})",byte_range)
            if match:
                start=int(match[1])
                if match[2]:
                    end=min(end,int(match[2]))
            if not match or start>end:
                raise HTTPException(416,"Invalid byte range.",headers={"Content-Range":f"bytes */{size}"})
            headers["Content-Range"]=f"bytes {start}-{end}/{size}"
        headers["Content-Length"]=str(end-start+1)
        body=storage.get_object(Bucket=bucket(),Key=key,Range=f"bytes={start}-{end}")["Body"]
        def blocks():
            with body:
                yield from iter(lambda:body.read(1024*1024),b"")
        return StreamingResponse(blocks(),status_code=206 if byte_range else 200,
            media_type="application/gzip",headers=headers)

    @app.get("/studies/{sid}/{number}/{kind}")
    def download(
        sid: int,
        number: int,
        kind: Literal["ct","layers","report","liver","lesion","surfaces","csv","json","dicom","bundle","agreement"],
        user=Depends(auth),
        db: Session = Depends(get_db),
    ):
        lookup(db, user.id, sid)
        r = revisions(db, sid).filter_by(number=number).first()
        if not r:
            raise HTTPException(404, "Revision unavailable")
        if role(user.id)=="Viewer" and kind not in ("ct","layers","surfaces"):
            raise HTTPException(403,"Exports require reviewer access.")
        j=db.query(Job).filter_by(scan_id=sid).one()
        code=f"SUB-{j.patient_id:06d}"
        digest=(j.result or {}).get("manifest_hash")
        filename=f"{code}_study{sid}_rev{number}_{kind}"
        metrics=getattr(db.get(Agreement,r.id),"data",{})
        if kind=="agreement":
            if "lesion_dice" not in metrics:
                raise HTTPException(409,"Finalize a new revision for agreement metrics.")
            data=io.StringIO()
            writer=csv.writer(data)
            writer.writerow(["subject","study","revision",*metrics])
            writer.writerow([code,sid,number,*metrics.values()])
            return Response(data.getvalue(),media_type="text/csv")
        if kind=="bundle":
            from app.bundle import package
            return package(sid,r,j,code,lambda k:download(sid,number,k,user,db),metrics)
        if kind=="json":
            return dict(subject=code,study=sid,revision=number,status=r.status,author=r.author,
                        created=r.created,manifest_sha256=digest,metrics=metrics,findings=r.findings,annotations=marks_for(db,r))
        if kind=="csv":
            stream_csv=io.StringIO()
            fields="id decision slices long_mm short_mm max3d_mm ml diameter mean_hu sd_hu voxels model_mean model_p90".split()
            writer=csv.writer(stream_csv)
            writer.writerow(["subject","study","revision","manifest_sha256",*fields])
            for f in r.findings:
                if f["decision"]!="Dismissed":
                    row=rounded(f)
                    writer.writerow([code,sid,number,digest,*[row.get(k) for k in fields]])
            return Response(stream_csv.getvalue(),media_type="text/csv")
        if kind == "surfaces":
            from app.surfaces import surfaces

            return Response(surfaces(r,(j.result or {}).get("display")), media_type="application/octet-stream",
                            headers={"Content-Encoding": "gzip", "Cache-Control": "private, no-store"})
        if kind == "report":
            return stream(r.prefix + "report.pdf", "application/pdf", filename + ".pdf")
        if kind == "ct":
            j = db.query(Job).filter_by(scan_id=sid).one()
            if j.result.get("display"):
                response = stream(
                    f"cache/{sid}-ct.gz", "application/octet-stream", "ct.gz"
                )
                response.headers.update(j.result["display"])
                response.headers["Content-Encoding"] = "gzip"
                return response
        if kind == "layers":
            a, b = masks(r)
            data = (a.astype("uint8") + 2 * b.astype("uint8")).tobytes(order="F")
            headers = {}
        else:
            raw, affine, unit = grid(sid)
            if kind != "ct":
                j = db.query(Job).filter_by(scan_id=sid).one()
                liver,lesion=masks(r)
                if kind!="liver":
                    lesion=included(lesion,r.findings)
                if kind=="dicom":
                    from app.interchange import dicom_package
                    package=dicom_package(canonical(raw,affine),unit,liver,lesion,code,digest,number>0)
                    def chunks():
                        with package:
                            yield from iter(lambda:package.read(1024*1024),b"")
                    return StreamingResponse(chunks(),media_type="application/zip",headers={"Content-Disposition":f'attachment; filename="{filename}.zip"'})
                data=export(liver if kind=="liver" else lesion,affine,unit,digest)
                return Response(
                    data,
                    media_type="application/gzip",
                    headers={
                        "Content-Disposition": f'attachment; filename="{filename}.nii.gz"'
                    },
                )
            view = canonical(raw, affine)
            data = np.clip(view.dataobj, -32768, 32767).astype("<i2").tobytes(order="F")
            headers = {
                "X-Dim": ",".join(map(str, view.shape)),
                "X-Unit":unit,
                "X-Spacing": ",".join(map(str, view.header.get_zooms())),
            }
        return Response(
            gzip.compress(data, compresslevel=1),
            media_type="application/octet-stream",
            headers={**headers, "Content-Encoding": "gzip"},
        )

    @app.post("/studies/{sid}")
    def save(sid: int, body: Review, user=Depends(auth), db: Session = Depends(get_db)):
        s = lookup(db, user.id, sid, True)
        r = revisions(db, sid).first()
        if not r or r.number != body.base:
            raise HTTPException(409, "A newer review exists. Reopen the study.")
        edited=bool(body.strokes or body.changes)
        if edited and body.finalize:
            raise HTTPException(409, "Save corrections before finalizing.")
        liver, lesion = masks(r)
        previous=((None,lesion.copy()),{tuple(f["point"]) for f in r.findings if f.get("edited")})
        stroke_masks(liver, lesion, body.strokes)
        for change in body.changes:
            target=(liver if change.bit==1 else lesion).T
            last=0
            for start,length in change.runs:
                if start<last or length<1 or start+length>target.size:
                    raise HTTPException(422,"Invalid edit coordinates.")
                last=start+length
                target.flat[start:last]=np.logical_not(target.flat[start:last])
        raw, affine, unit = grid(sid)
        v = canonical(raw, affine)
        j = db.query(Job).filter_by(scan_id=sid).one()
        for mark in body.marks:
            if mark.start[2-mark.axis]!=mark.end[2-mark.axis] or any(
                not 0<=x<n for point in (mark.start,mark.end) for x,n in zip(point,v.shape)):
                raise HTTPException(422,"Invalid measurement coordinates.")
        rev = snapshot(
            db,
            s,
            j,
            r.number + 1,
            body.notes,
            "Finalized" if body.finalize else "Draft",
            v.dataobj,
            v.affine,
            unit,
            liver,
            lesion,
            {} if edited else body.decisions, previous=previous,parent=r,seconds=body.review_seconds,
        )
        db.query(Draft).filter_by(revision=r.id).delete()
        if body.marks:
            db.add(Annotation(revision=rev.id,data=[m.model_dump() for m in body.marks]))
        if body.finalize:
            db.add(Audit(actor=user.id,event=f"Finalized study {sid} revision {rev.number}"))
        db.commit()
        return dict(number=rev.number)

