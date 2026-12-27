"""
src/database.py — Upstream Clinical AI: Database Engine & ORM Models

Configures the SQLAlchemy engine and session factory from the DATABASE_URL
environment variable, and defines all ORM models for the clinical platform.

Supported databases:
    - SQLite  (default for local development, zero config required)
    - PostgreSQL (recommended for production deployments)

Tables created automatically on first import via Base.metadata.create_all().
"""

# ── Standard library ──────────────────────────────────────────────────────────
import os
from datetime import datetime
from typing import Generator

# ── Third-party ───────────────────────────────────────────────────────────────
from dotenv import load_dotenv
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    create_engine,
)
from sqlalchemy.orm import Session, declarative_base, relationship, sessionmaker

# ── Configuration ─────────────────────────────────────────────────────────────
load_dotenv()

# Falls back to SQLite for local development if DATABASE_URL is not set in .env
DATABASE_URL: str = os.getenv(
    "DATABASE_URL", "sqlite:///./oncology_db.db"
)

if "sqlite" in DATABASE_URL:
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False, "timeout": 60})
else:
    # PostgreSQL / other databases: use connection pooling for Celery concurrency
    engine = create_engine(DATABASE_URL, pool_size=10, max_overflow=20)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


# ── ORM Models ────────────────────────────────────────────────────────────────

class Doctor(Base):
    """Represents a registered clinician who owns patient and scan records.

    Attributes:
        id: Auto-incremented primary key.
        full_name: Doctor's display name.
        email: Unique login email address.
        hashed_password: bcrypt hash of the doctor's password.
        hospital_name: Optional affiliated hospital name.
        created_at: UTC timestamp of account creation.
        patients: One-to-many relationship to Patient records.
    """

    __tablename__ = "doctors"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    hospital_name = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow)

    patients = relationship("Patient", back_populates="doctor")

    def verify_password(self, plain_password: str) -> bool:
        """Verify a plain-text password against this doctor's stored bcrypt hash.

        Args:
            plain_password: The raw password string to check.

        Returns:
            True if the password matches, False otherwise.
        """
        import bcrypt
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            self.hashed_password.encode("utf-8"),
        )


class Patient(Base):
    """Represents a clinical patient managed by a doctor.

    Stores both manual demographic data and DICOM header metadata extracted
    from PACS transfers.

    Attributes:
        id: Auto-incremented primary key.
        patient_code: Unique identifier string (e.g., hospital MRN).
        patient_name: Full name of the patient.
        age: Patient age in years.
        gender: Patient biological sex.
        doctor_id: Foreign key to the owning Doctor record.
        dicom_patient_id: PatientID field from DICOM header.
        study_date: Study date from DICOM header (YYYYMMDD format).
        study_time: Study time from DICOM header.
        series_description: SeriesDescription from DICOM header.
        modality: Imaging modality (CT, MR, etc.).
        created_at: UTC timestamp of record creation.
        doctor: Many-to-one relationship to Doctor.
        scans: One-to-many relationship to Scan records.
    """

    __tablename__ = "patients"

    id = Column(Integer, primary_key=True, index=True)
    patient_code = Column(String, unique=True, index=True, nullable=False)
    patient_name = Column(String, nullable=False)
    age = Column(Integer)
    gender = Column(String)
    doctor_id = Column(Integer, ForeignKey("doctors.id"))

    # DICOM header metadata fields
    dicom_patient_id = Column(String)
    study_date = Column(String)
    study_time = Column(String)
    series_description = Column(String)
    modality = Column(String, default="CT")

    created_at = Column(DateTime, default=datetime.utcnow)

    doctor = relationship("Doctor", back_populates="patients")
    scans = relationship("Scan", back_populates="patient")


class Scan(Base):
    """Represents a single CT scan analysis result for a patient.

    Created by the Celery worker after the AI pipeline completes inference.
    A scan record transitions from 'Draft' to 'Finalized' once the doctor
    adds clinical notes and generates the PDF report.

    Attributes:
        id: Auto-incremented primary key.
        patient_id: Foreign key to the owning Patient record.
        uploaded_file_name: Original filename as uploaded by the doctor.
        classification: AI classification string (e.g., "Findings suspicious...").
        confidence_score: Highest lesion confidence score (0.0–100.0).
        liver_slices: Number of slices where liver was detected.
        lesion_slices: Number of slices where lesions were flagged.
        total_lesion_volume: Sum of lesion pixel areas across all slices.
        report_path: Absolute file path to the generated PDF report.
        status: Workflow state — "Draft" or "Finalized".
        clinical_notes: Free-text notes added by the radiologist.
        created_at: UTC timestamp of scan creation.
        patient: Many-to-one relationship to Patient.
        lesion_results: One-to-many relationship to LesionResult records.
    """

    __tablename__ = "scans"

    id = Column(Integer, primary_key=True, index=True)
    patient_id = Column(Integer, ForeignKey("patients.id"))
    uploaded_file_name = Column(String, nullable=False)
    classification = Column(String, nullable=False)
    confidence_score = Column(Float)
    liver_slices = Column(Integer)
    lesion_slices = Column(Integer)
    total_lesion_volume = Column(Float, default=0.0)
    report_path = Column(String)
    status = Column(String, default="Draft")
    clinical_notes = Column(String, default="")
    created_at = Column(DateTime, default=datetime.utcnow)

    patient = relationship("Patient", back_populates="scans")
    lesion_results = relationship("LesionResult", back_populates="scan")


class LesionResult(Base):
    """Represents a per-slice lesion detection result for a scan.

    One record is created for each suspicious slice flagged by the Stage 2
    U-Net and confirmed by the LesionClassifier.

    Attributes:
        id: Auto-incremented primary key.
        scan_id: Foreign key to the owning Scan record.
        slice_number: Zero-indexed slice index within the 3D volume.
        lesion_detected: True if the classifier confirmed a lesion.
        confidence: Classifier confidence score for this specific slice.
        created_at: UTC timestamp of result creation.
        scan: Many-to-one relationship to Scan.
    """

    __tablename__ = "lesion_results"

    id = Column(Integer, primary_key=True, index=True)
    scan_id = Column(Integer, ForeignKey("scans.id"))
    slice_number = Column(Integer)
    lesion_detected = Column(Boolean)
    confidence = Column(Float)
    created_at = Column(DateTime, default=datetime.utcnow)

    scan = relationship("Scan", back_populates="lesion_results")


# ── Table Initialization ──────────────────────────────────────────────────────
# All tables are created automatically on first import if they do not exist.
Base.metadata.create_all(bind=engine)


# ── FastAPI Session Dependency ────────────────────────────────────────────────

def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that provides a transactional SQLAlchemy session.

    Yields a database session and ensures it is closed after the request
    completes, even if an exception is raised.

    Yields:
        A SQLAlchemy Session instance bound to the configured database engine.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()