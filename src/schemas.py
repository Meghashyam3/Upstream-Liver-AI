"""
src/schemas.py — Upstream Clinical AI: Pydantic Request/Response Schemas

Defines all data transfer objects (DTOs) used by the FastAPI backend for
request validation and response serialization.

Schema groups:
    Auth       : DoctorCreate, DoctorLogin, Token
    Patients   : PatientCreate, PatientUpdate, PatientOut
    Scans      : ScanFinalize, ScanOut
"""

# ── Standard library ──────────────────────────────────────────────────────────
from datetime import datetime
from typing import Optional

# ── Third-party ───────────────────────────────────────────────────────────────
from pydantic import BaseModel, ConfigDict


# ── Authentication Schemas ────────────────────────────────────────────────────

class DoctorCreate(BaseModel):
    """Request body for POST /auth/register."""

    full_name: str
    email: str
    password: str


class DoctorLogin(BaseModel):
    """Request body for POST /auth/login."""

    email: str
    password: str


class Token(BaseModel):
    """Response body for POST /auth/login containing the JWT session token."""

    access_token: str
    token_type: str
    doctor_name: str


# ── Patient Schemas ───────────────────────────────────────────────────────────

class PatientCreate(BaseModel):
    """Request body for POST /patients. All DICOM metadata fields are optional."""

    patient_name: str
    patient_code: str
    age: Optional[int] = None
    gender: Optional[str] = None
    dicom_patient_id: Optional[str] = None
    study_date: Optional[str] = None
    study_time: Optional[str] = None
    series_description: Optional[str] = None
    modality: str = "CT"


class PatientUpdate(BaseModel):
    """Request body for PUT /patients/{id}. All fields are optional."""

    patient_name: Optional[str] = None
    patient_code: Optional[str] = None
    age: Optional[int] = None


class PatientOut(BaseModel):
    """Response schema for patient records. Maps directly from the ORM model."""

    id: int
    patient_code: str
    patient_name: str
    age: Optional[int] = None
    gender: Optional[str] = None
    dicom_patient_id: Optional[str] = None
    study_date: Optional[str] = None
    modality: Optional[str] = None
    series_description: Optional[str] = None
    created_at: datetime

    # Pydantic V2: enables ORM mode for SQLAlchemy model serialization
    model_config = ConfigDict(from_attributes=True)


# ── Scan Schemas ──────────────────────────────────────────────────────────────

class ScanFinalize(BaseModel):
    """Request body for POST /scans/{id}/finalize."""

    clinical_notes: str


class ScanOut(BaseModel):
    """Response schema for scan records. Maps directly from the ORM model."""

    id: int
    patient_id: int
    uploaded_file_name: str
    classification: str
    confidence_score: Optional[float] = None
    liver_slices: Optional[int] = None
    lesion_slices: Optional[int] = None
    total_lesion_volume: Optional[float] = None
    status: str
    clinical_notes: Optional[str] = None
    report_path: Optional[str] = None
    created_at: datetime

    # Pydantic V2: enables ORM mode for SQLAlchemy model serialization
    model_config = ConfigDict(from_attributes=True)
