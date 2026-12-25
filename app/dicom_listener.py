"""
app/dicom_listener.py — Upstream Clinical AI: DICOM PACS Listener Node

Implements a DICOM Service Class Provider (SCP) that listens on a configurable
TCP port for C-STORE requests from hospital PACS systems or CT scanners.

Accept only explicitly de-identified images for a unique active subject.

Usage:
    python app/dicom_listener.py
"""

# ── Standard library ──────────────────────────────────────────────────────────
import logging
import os
import sys

# ── Third-party ───────────────────────────────────────────────────────────────
from tempfile import TemporaryFile
from pynetdicom import AE, evt
from pynetdicom.sop_class import CTImageStorage

# ── Path resolution (must run before local imports) ───────────────────────────
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from app.task_queue import enqueue_scan
from database import Patient, SessionLocal
from src.object_storage import put, upload_key

# ── Configuration ─────────────────────────────────────────────────────────────

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


# ── DICOM Event Handler ───────────────────────────────────────────────────────

def handle_store(event: evt.Event) -> int:
    """Collect one explicitly de-identified CT series per association."""
    from app.records import Archive
    from app.workspace import role
    from app.imaging import MAX_BYTES, MAX_VOXELS
    from pydicom.uid import generate_uid
    assoc = event.assoc
    if getattr(assoc, "_ct_failed", False):
        return 0xC000
    assoc._ct_failed = True  # prevent dispatch of a partial series on any error
    dataset = event.dataset
    code = getattr(dataset, "PatientID", "")
    if (not code or getattr(dataset, "PatientIdentityRemoved", "") != "YES"
            or getattr(dataset, "BurnedInAnnotation", "") != "NO"
            or getattr(dataset, "Modality", "") != "CT"
            or int(getattr(dataset, "NumberOfFrames", 1)) != 1):
        return 0xC000
    identity = (code, dataset.StudyInstanceUID, dataset.SeriesInstanceUID)
    if not hasattr(assoc, "_ct_files"):
        with SessionLocal() as db:
            matches = db.query(Patient).filter_by(patient_code=code).limit(2).all()
            if len(matches) != 1 or db.get(Archive, ("patients", matches[0].id)):
                return 0xC000
            if role(matches[0].doctor_id) == "Viewer":
                return 0xC000
            assoc._ct_pid = matches[0].id
        assoc._ct_identity = identity
        assoc._ct_files = []
        assoc._ct_size = 0
        assoc._ct_voxels = 0
        assoc._ct_ids = (generate_uid(), generate_uid())
    if identity != assoc._ct_identity:
        return 0xC000
    assoc._ct_size += len(dataset.PixelData)
    assoc._ct_voxels += int(dataset.Rows) * int(dataset.Columns)
    if assoc._ct_size > MAX_BYTES or assoc._ct_voxels > MAX_VOXELS:
        return 0xA700
    keep = set(("SOPClassUID Modality SliceThickness SpacingBetweenSlices ImagePositionPatient "
                "ImageOrientationPatient SamplesPerPixel PhotometricInterpretation Rows Columns "
                "PixelSpacing BitsAllocated BitsStored HighBit PixelRepresentation PixelData "
                "RescaleIntercept RescaleSlope NumberOfFrames BurnedInAnnotation PatientIdentityRemoved").split())
    for tag in list(dataset.keys()):
        if dataset[tag].keyword not in keep:
            del dataset[tag]
    dataset.StudyInstanceUID, dataset.SeriesInstanceUID = assoc._ct_ids
    dataset.file_meta = event.file_meta
    dataset.SOPInstanceUID = generate_uid()
    dataset.file_meta.MediaStorageSOPInstanceUID = dataset.SOPInstanceUID
    source = TemporaryFile()
    assoc._ct_files.append(source)
    dataset.save_as(source, enforce_file_format=True)
    source.seek(0)
    assoc._ct_failed = False
    return 0x0000


def finish_series(event):
    from app.imaging import dicom_series
    from app.records import Archive
    from app.workspace import role
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace
    from uuid import uuid4
    assoc = event.assoc
    files = getattr(assoc, "_ct_files", [])
    try:
        if event.event != evt.EVT_RELEASED or getattr(assoc, "_ct_failed", True) or len(files) < 2:
            return
        with SessionLocal() as db:
            patient = db.get(Patient, assoc._ct_pid)
            if (not patient or patient.patient_code != assoc._ct_identity[0]
                    or db.get(Archive, ("patients", patient.id)) or role(patient.doctor_id) == "Viewer"):
                return
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "scan.nii.gz"
            dicom_series([SimpleNamespace(file=f) for f in files], path)
            filename = f"dicom_{uuid4().hex}.nii.gz"
            key = upload_key(filename)
            with path.open("rb") as source:
                put(key, source)
            enqueue_scan(assoc._ct_pid, key, filename)
    except Exception:
        logger.error("CT series conversion or dispatch failed")
    finally:
        for source in files:
            source.close()
        files.clear()


# ── DICOM SCP Server ──────────────────────────────────────────────────────────

def start_dicom_node(port: int = 11112) -> None:
    """Start the DICOM SCP (Service Class Provider) node and begin listening.

    Registers support for CT image storage SOP classes, then binds
    to all interfaces on the given port and blocks indefinitely.

    Args:
        port: The TCP port number to listen on. Defaults to 11112 (standard
            DICOM port). Must be open in the server's firewall.
    """
    ae = AE(ae_title=b"QURE_AI_NODE")
    ae.add_supported_context(CTImageStorage)


    handlers = [(evt.EVT_C_STORE, handle_store), (evt.EVT_RELEASED, finish_series), (evt.EVT_ABORTED, finish_series)]

    logger.info("=" * 42)
    logger.info("UPSTREAM CLINICAL AI — DICOM SCP NODE STARTED")
    logger.info("Listening for CT scans on port %d", port)
    logger.info("=" * 42)

    ae.start_server(("0.0.0.0", port), block=True, evt_handlers=handlers)


if __name__ == "__main__":
    start_dicom_node()
