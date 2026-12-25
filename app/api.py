"""
app/api.py — Upstream Clinical AI: FastAPI Backend

Provides all REST API endpoints for authentication, patient management,
scan analysis orchestration, and PDF report generation.

Architecture:
    - Auth routes   : /auth/register, /auth/login
    - Patient routes: /patients, /patients/{id}, /patients/{id}/scans
    - Scan routes   : /analyze, /task_status/{id}, /scans/{id}, /scans/{id}/finalize
    - Report routes : /scans/{id}/report
"""

# ── Standard library ──────────────────────────────────────────────────────────
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
from typing import Any
from urllib.parse import quote

# ── Third-party ───────────────────────────────────────────────────────────────
import numpy as np
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

# ── Path resolution (must run before local imports) ───────────────────────────
load_dotenv()

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC_DIR = os.path.join(ROOT_DIR, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

# ── Local imports (src/) ──────────────────────────────────────────────────────
from app.records import Archive, Revoked, ArchivedAt
from hashlib import sha256
from datetime import datetime as SessionTime
from auth import create_access_token, hash_password, verify_password, verify_token
from database import Doctor, LesionResult, Patient, Scan, get_db
from object_storage import cache_key, local_copy, open_object, put, remove, report_key, upload_key
from reporting import generate_clinical_pdf, generate_snapshots
from schemas import (
    DoctorCreate,
    DoctorLogin,
    PatientCreate,
    PatientOut,
    PatientUpdate,
    ScanFinalize,
    ScanOut,
    Token,
)
from sqlalchemy.exc import IntegrityError
from fastapi.responses import JSONResponse
from fastapi import Request
from fastapi.staticfiles import StaticFiles
from app import workspace, session
from fastapi import Response

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

# ── Application ───────────────────────────────────────────────────────────────
app = FastAPI(
    title="Upstream Clinical AI — Oncology Backend",
    description="Enterprise-grade REST API for liver lesion detection and clinical reporting.",
    version="2.0.0",
)

@app.exception_handler(IntegrityError)
async def conflict(request,exc):
    return JSONResponse({"detail":"That identifier is unavailable."},409)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/login",auto_error=False)


# ── Dependency: Authenticated Doctor ─────────────────────────────────────────

def get_current_doctor(
    request: Request,
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> Doctor:
    """FastAPI dependency that resolves and validates the JWT bearer token.

    Args:
        token: The raw JWT string from the Authorization header.
        db: SQLAlchemy database session (injected by FastAPI).

    Returns:
        The authenticated Doctor ORM instance.

    Raises:
        HTTPException(401): If the token is missing, expired, or the doctor
            record no longer exists in the database.
    """
    if not token:
        token=request.cookies.get(session.COOKIE)
        if not token:
            raise HTTPException(401,"Sign in first.")
        if request.method!="GET" and not session.same_site(request):
            raise HTTPException(403,"Refresh the portal and try again.")
    payload = verify_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )
    doctor_id = payload.get("sub")
    if not doctor_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
        )
    doctor = db.query(Doctor).filter(Doctor.id == int(doctor_id)).first()
    if not doctor:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Doctor not found",
        )
    session_id = sha256(token.encode()).hexdigest()
    session.check(session_id,doctor.id,request)
    if db.get(Revoked, session_id):
        raise HTTPException(401, "Session ended")
    request.state.session_id = session_id
    request.state.expiry = SessionTime.utcfromtimestamp(payload["exp"])
    expected = request.headers.get("x-workspace-account")
    if expected is not None and expected != str(doctor.id):
        raise HTTPException(401, "Account changed. Reopen the workspace.")
    request.state.actor = doctor.id
    if (workspace.role(doctor.id) == "Viewer" and request.method != "GET"
            and request.url.path != "/auth/logout"):
        raise HTTPException(403, "Viewer access is read-only.")
    if workspace.role(doctor.id)=="Viewer" and request.url.path.endswith(("/report","/visuals","/manifest")):
        raise HTTPException(403,"Exports require reviewer access.")
    return doctor


# ── Authentication Routes ─────────────────────────────────────────────────────

@app.get("/auth/session")
def browser_session(response: Response, user=Depends(get_current_doctor)):
    response.headers["Cache-Control"] = "private, no-store"
    return {"id": user.id, "doctor_name": user.full_name}


@app.post("/auth/logout")
def logout(request: Request, response: Response, user=Depends(get_current_doctor), db: Session = Depends(get_db)):
    session.end(request.state.session_id)
    response.delete_cookie(session.COOKIE)
    response.delete_cookie("upstream_active")
    db.query(Revoked).filter(Revoked.expires < SessionTime.utcnow()).delete()
    db.merge(Revoked(token=request.state.session_id, expires=request.state.expiry))
    db.commit()
    return {"ok": True}


@app.post("/auth/register", status_code=status.HTTP_201_CREATED)
def register_doctor(doctor: DoctorCreate, db: Session = Depends(get_db)) -> dict[str, str]:
    """Register a new doctor account.

    Args:
        doctor: Registration payload containing full_name, email, and password.
        db: SQLAlchemy database session.

    Returns:
        A confirmation message dict on success.

    Raises:
        HTTPException(400): If the email address is already registered.
    """
    if os.getenv("ALLOW_REGISTRATION","1")!="1":
        raise HTTPException(403,"Registration disabled. Contact the workspace owner.")
    if not 12<=len(doctor.password.encode())<=72 or not doctor.full_name.strip():
        raise HTTPException(422,"Enter a name and a password of 12 to 72 bytes.")
    existing = db.query(Doctor).filter(Doctor.email == doctor.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    new_doctor = Doctor(
        full_name=doctor.full_name,
        email=doctor.email,
        hashed_password=hash_password(doctor.password),
    )
    db.add(new_doctor)
    db.commit()
    db.refresh(new_doctor)
    logger.info("Reviewer %d registered", new_doctor.id)
    return {"message": "Doctor registered successfully"}


@app.post("/auth/login", response_model=Token)
def login(request: Request, doctor: DoctorLogin, db: Session = Depends(get_db)) -> dict[str, str]:
    """Authenticate a doctor and issue a JWT access token.

    Args:
        doctor: Login payload containing email and password.
        db: SQLAlchemy database session.

    Returns:
        A Token schema containing the access_token, token_type, and doctor_name.

    Raises:
        HTTPException(401): If the email/password combination is incorrect.
    """
    keys=session.limits(request,doctor.email)
    db_doctor = db.query(Doctor).filter(Doctor.email == doctor.email).first()
    if not db_doctor or len(doctor.password.encode())>72 or not verify_password(doctor.password, db_doctor.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    request.state.actor = db_doctor.id
    access_token = create_access_token(data={"sub": str(db_doctor.id)})
    session.start(access_token,db_doctor.id,keys)
    if session.browser_request(request):
        if not session.same_site(request):
            raise HTTPException(403,"Invalid origin.")
        reply=JSONResponse({"doctor_name":db_doctor.full_name})
        secure=request.url.hostname not in ("localhost","127.0.0.1","::1") or request.url.scheme=="https"
        reply.set_cookie(session.COOKIE,access_token,secure=secure,httponly=True,samesite="lax",max_age=7200)
        reply.set_cookie("upstream_active","1",secure=secure,samesite="lax",max_age=7200)
        return reply
    logger.info("Reviewer %d signed in", db_doctor.id)
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "doctor_name": db_doctor.full_name,
    }


# ── Patient Routes ────────────────────────────────────────────────────────────

@app.get("/patients", response_model=list[PatientOut])
def get_patients(
    db: Session = Depends(get_db),
    current_doctor: Doctor = Depends(get_current_doctor),
) -> list[Patient]:
    """Retrieve all patients belonging to the authenticated doctor.

    Args:
        db: SQLAlchemy database session.
        current_doctor: The authenticated doctor (resolved from JWT).

    Returns:
        A list of PatientOut schemas.
    """
    return db.query(Patient).filter(Patient.doctor_id == current_doctor.id).all()


@app.post("/patients", response_model=PatientOut)
def create_patient(
    patient: PatientCreate,
    db: Session = Depends(get_db),
    current_doctor: Doctor = Depends(get_current_doctor),
) -> Patient:
    """Create a new patient record under the authenticated doctor's account.

    Args:
        patient: Patient creation payload (name, code, age, modality, etc.).
        db: SQLAlchemy database session.
        current_doctor: The authenticated doctor.

    Returns:
        The newly created PatientOut schema.

    Raises:
        HTTPException(400): If a patient with the same code already exists.
    """
    existing = db.query(Patient).filter(
        Patient.patient_code == patient.patient_code,
        Patient.doctor_id == current_doctor.id,
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Patient code already exists")

    new_patient = Patient(**patient.dict(), doctor_id=current_doctor.id)
    db.add(new_patient)
    db.commit()
    db.refresh(new_patient)
    logger.info("Record %d created",new_patient.id)
    return new_patient


@app.put("/patients/{patient_id}", response_model=PatientOut)
def update_patient(
    patient_id: int,
    patient_update: PatientUpdate,
    db: Session = Depends(get_db),
    current_doctor: Doctor = Depends(get_current_doctor),
) -> Patient:
    """Update an existing patient's demographic information.

    Args:
        patient_id: The database primary key of the patient to update.
        patient_update: Fields to update (all optional).
        db: SQLAlchemy database session.
        current_doctor: The authenticated doctor.

    Returns:
        The updated PatientOut schema.

    Raises:
        HTTPException(404): If the patient is not found or unauthorized.
        HTTPException(400): If the new patient_code conflicts with an existing one.
    """
    patient = db.query(Patient).filter(
        Patient.id == patient_id,
        Patient.doctor_id == current_doctor.id,
    ).first()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    if patient_update.patient_code is not None:
        conflict = db.query(Patient).filter(
            Patient.patient_code == patient_update.patient_code,
            Patient.doctor_id == current_doctor.id,
            Patient.id != patient_id,
        ).first()
        if conflict:
            raise HTTPException(status_code=400, detail="Patient code already exists")
        patient.patient_code = patient_update.patient_code

    if patient_update.patient_name is not None:
        patient.patient_name = patient_update.patient_name
    if patient_update.age is not None:
        patient.age = patient_update.age

    db.commit()
    db.refresh(patient)
    return patient


@app.get("/patients/{patient_id}/scans", response_model=list[ScanOut])
def get_patient_scans(
    patient_id: int,
    db: Session = Depends(get_db),
    current_doctor: Doctor = Depends(get_current_doctor),
) -> list[Scan]:
    """Retrieve all CT scans for a specific patient.

    Args:
        patient_id: The database primary key of the patient.
        db: SQLAlchemy database session.
        current_doctor: The authenticated doctor.

    Returns:
        A list of ScanOut schemas for the patient.

    Raises:
        HTTPException(404): If the patient does not belong to this doctor.
    """
    patient = db.query(Patient).filter(
        Patient.id == patient_id,
        Patient.doctor_id == current_doctor.id,
    ).first()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    return db.query(Scan).filter(Scan.patient_id == patient_id).all()


@app.get("/patients/{patient_id}/progression")
def get_patient_progression(
    patient_id: int,
    db: Session = Depends(get_db),
    current_doctor: Doctor = Depends(get_current_doctor),
) -> list[dict[str, Any]]:
    """Retrieve lesion volume progression data across all scans for a patient.

    Used to render the temporal progression chart in the Streamlit frontend.

    Args:
        patient_id: The database primary key of the patient.
        db: SQLAlchemy database session.
        current_doctor: The authenticated doctor.

    Returns:
        A chronologically ordered list of dicts with scan_id, date,
        total_lesion_volume, and status.

    Raises:
        HTTPException(404): If the patient is not found or unauthorized.
    """
    patient = db.query(Patient).filter(
        Patient.id == patient_id,
        Patient.doctor_id == current_doctor.id,
    ).first()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    scans = (
        db.query(Scan)
        .filter(Scan.patient_id == patient_id)
        .order_by(Scan.created_at.asc())
        .all()
    )
    return [
        {
            "scan_id": s.id,
            "date": s.created_at.isoformat(),
            "total_lesion_volume": s.total_lesion_volume,
            "status": s.status,
        }
        for s in scans
    ]


# ── Scan Routes ───────────────────────────────────────────────────────────────

@app.get("/scans/{scan_id}")
def get_single_scan(
    scan_id: int,
    db: Session = Depends(get_db),
    current_doctor: Doctor = Depends(get_current_doctor),
) -> dict[str, Any]:
    """Retrieve full details for a single scan record.

    Args:
        scan_id: The database primary key of the scan.
        db: SQLAlchemy database session.
        current_doctor: The authenticated doctor.

    Returns:
        A dict containing nested 'scan' and 'patient' detail objects.

    Raises:
        HTTPException(404): If the scan is not found or belongs to another doctor.
    """
    scan = (
        db.query(Scan)
        .join(Patient)
        .filter(Scan.id == scan_id, Patient.doctor_id == current_doctor.id)
        .first()
    )
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    return {
        "scan": {
            "id": scan.id,
            "classification": scan.classification,
            "confidence_score": scan.confidence_score,
            "lesion_slices": scan.lesion_slices,
            "status": scan.status,
        },
        "patient": {
            "id": scan.patient.id,
            "patient_code": scan.patient.patient_code,
            "patient_name": scan.patient.patient_name,
        },
    }


@app.delete("/scans/{scan_id}")
def delete_scan(
    request: Request,
    scan_id: int,
    current_doctor: Doctor = Depends(get_current_doctor),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Permanently delete a scan and all associated data (lesion records, cache, PDF).

    Args:
        scan_id: The database primary key of the scan to delete.
        current_doctor: The authenticated doctor.
        db: SQLAlchemy database session.

    Returns:
        A confirmation message dict.

    Raises:
        HTTPException(404): If the scan is not found.
        HTTPException(403): If the scan belongs to a different doctor.
    """
    scan = db.query(Scan).filter(Scan.id == scan_id).first()
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    patient = db.query(Patient).filter(
        Patient.id == scan.patient_id,
        Patient.doctor_id == current_doctor.id,
    ).first()
    if not patient:
        raise HTTPException(status_code=403, detail="Unauthorized")

    workspace.confirm_delete(db, request, "scans", scan_id)
    workspace.cleanup(db,scan.patient_id,scan_id)
    remove(cache_key(scan_id))
    remove(report_key(scan_id))
    db.query(LesionResult).filter(LesionResult.scan_id == scan_id).delete()
    db.delete(scan)
    db.commit()

    logger.info("Scan %d deleted by doctor %d", scan_id, current_doctor.id)
    return {"message": "Scan deleted"}


@app.delete("/patients/{patient_id}")
def delete_patient(
    request: Request,
    patient_id: int,
    current_doctor: Doctor = Depends(get_current_doctor),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Permanently delete a patient and all their associated scans and data.

    Args:
        patient_id: The database primary key of the patient to delete.
        current_doctor: The authenticated doctor.
        db: SQLAlchemy database session.

    Returns:
        A confirmation message dict.

    Raises:
        HTTPException(404): If the patient is not found or unauthorized.
    """
    patient = db.query(Patient).filter(
        Patient.id == patient_id,
        Patient.doctor_id == current_doctor.id,
    ).first()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found or unauthorized")

    db.refresh(patient,with_for_update=True)
    workspace.confirm_delete(db, request, "patients", patient_id)
    db.query(ArchivedAt).filter(ArchivedAt.kind=="scans",ArchivedAt.target.in_(db.query(Scan.id).filter_by(patient_id=patient_id))).delete(synchronize_session=False)
    db.query(Archive).filter(Archive.kind == "scans", Archive.target.in_(
        db.query(Scan.id).filter_by(patient_id=patient_id))).delete(synchronize_session=False)
    workspace.cleanup(db,patient_id)
    scans = db.query(Scan).filter(Scan.patient_id == patient_id).all()
    for scan in scans:
        db.query(LesionResult).filter(LesionResult.scan_id == scan.id).delete()
        remove(cache_key(scan.id))
        remove(report_key(scan.id))
        db.delete(scan)

    db.delete(patient)
    db.commit()
    logger.info("Patient %d deleted by doctor %d", patient_id, current_doctor.id)
    return {"message": "Patient deleted"}


@app.post("/scans/{scan_id}/finalize")
def finalize_scan(
    scan_id: int,
    finalize_data: ScanFinalize,
    db: Session = Depends(get_db),
    current_doctor: Doctor = Depends(get_current_doctor),
) -> dict[str, str]:
    """Save clinical notes, mark scan as Finalized, and regenerate the PDF report.

    Loads the cached 3D NumPy arrays from object storage, regenerates diagnostic
    snapshots, and produces a fresh PDF embedding the doctor's notes.

    Args:
        scan_id: The database primary key of the scan to finalize.
        finalize_data: Payload containing the radiologist's clinical_notes string.
        db: SQLAlchemy database session.
        current_doctor: The authenticated doctor.

    Returns:
        A success status message dict.

    Raises:
        HTTPException(404): If the scan is not found or unauthorized.
    """
    scan = (
        db.query(Scan)
        .join(Patient)
        .filter(Scan.id == scan_id, Patient.doctor_id == current_doctor.id)
        .first()
    )
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    if workspace.revisions(db,scan_id).first():
        raise HTTPException(409,"Review this study in the workspace.")
    scan.clinical_notes = finalize_data.clinical_notes
    scan.status = "Finalized"

    with TemporaryDirectory() as directory:
        snapshot_paths = []
        try:
            with local_copy(cache_key(scan.id)) as cache_path, np.load(cache_path) as data:
                results = db.query(LesionResult).filter(LesionResult.scan_id == scan.id).all()
                snapshot_paths = generate_snapshots(
                    data["volume_hu"], data["liver_mask"], data["lesion_mask"],
                    [result.slice_number for result in results], scan.id, directory,
                )
        except FileNotFoundError:
            pass

        key = report_key(scan.id)
        report_path = Path(directory) / Path(key).name
        generate_clinical_pdf(
            patient_id=scan.patient.patient_code,
            patient_name=scan.patient.patient_name,
            scan_id=scan.id,
            classification=scan.classification,
            confidence=scan.confidence_score,
            liver_slices=scan.liver_slices,
            lesion_slices=scan.lesion_slices,
            snapshot_paths=snapshot_paths,
            output_pdf_path=str(report_path),
            clinical_notes=scan.clinical_notes,
        )
        with report_path.open("rb") as report:
            put(key, report)
        scan.report_path = key

    db.commit()
    db.refresh(scan)
    logger.info("Scan %d finalized by doctor %d", scan_id, current_doctor.id)
    return {"status": "success", "message": "Report finalized successfully"}


@app.get("/scans/{scan_id}/report")
def download_report(
    scan_id: int,
    current_doctor: Doctor = Depends(get_current_doctor),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Stream the generated PDF clinical report to the client.

    Args:
        scan_id: The database primary key of the scan.
        current_doctor: The authenticated doctor (for ownership verification).
        db: SQLAlchemy database session.

    Returns:
        A StreamingResponse streaming the PDF binary.

    Raises:
        HTTPException(404): If the scan or report file is not found.
        HTTPException(403): If the scan belongs to a different doctor.
    """
    scan = db.query(Scan).filter(Scan.id == scan_id).first()
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    patient = db.query(Patient).filter(
        Patient.id == scan.patient_id,
        Patient.doctor_id == current_doctor.id,
    ).first()
    if not patient:
        raise HTTPException(status_code=403, detail="Unauthorized")

    return stream_artifact(
        scan.report_path if (scan.report_path or "").startswith("reviews/") else report_key(scan_id), "application/pdf",
        f"Clinical_Report_{scan_id}.pdf",
    )


def stream_artifact(key, media_type, filename):
    try:
        body, size = open_object(key)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Scan artifact not found") from exc

    def chunks():
        with body:
            while chunk := body.read(1024 * 1024):
                yield chunk

    return StreamingResponse(chunks(), media_type=media_type, headers={
        "Content-Length": str(size),
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe=""),
        "Cache-Control": "private, no-store",
    })


@app.get("/scans/{scan_id}/visuals")
def download_visuals(
    scan_id: int,
    current_doctor: Doctor = Depends(get_current_doctor),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    scan = db.query(Scan).join(Patient).filter(
        Scan.id == scan_id, Patient.doctor_id == current_doctor.id,
    ).first()
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")
    key = cache_key(scan.id)
    return stream_artifact(key, "application/octet-stream", Path(key).name)


# ── Analysis Routes ───────────────────────────────────────────────────────────

@app.post("/analyze")
def analyze_scan(
    patient_id: int = Form(...),
    confirmed: bool = Form(False),
    file: UploadFile = File(...),
    current_doctor: Doctor = Depends(get_current_doctor),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if not confirmed:
        raise HTTPException(422,"Confirm authorized research use and de-identification.")
    return workspace.submit(db,current_doctor.id,patient_id,[file])

workspace.install(app,get_current_doctor,stream_artifact)

@app.get("/studies")
@app.get("/worklist")
@app.get("/upload")
def portal_route(request: Request):
    from fastapi.responses import RedirectResponse
    from urllib.parse import urlencode
    params = dict(request.query_params)
    if request.url.path == "/studies":
        params.setdefault("status","all")
        return RedirectResponse("/worklist?" + urlencode(params))
    params["page"] = request.url.path[1:]
    return RedirectResponse("/portal/?" + urlencode(params))
if Path("web/out").is_dir():
    app.mount("/portal",StaticFiles(directory="web/out",html=True),name="portal")

# ── Health Check ──────────────────────────────────────────────────────────────

@app.get("/")
def read_root(request: Request):
    """Health check endpoint to verify the API is running.

    Returns:
        A simple status message dict.
    """
    if "text/html" in request.headers.get("accept",""):
        from fastapi.responses import RedirectResponse
        return RedirectResponse("/portal/")
    return {"message": "AI Oncology Backend is online."}