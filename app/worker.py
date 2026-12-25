"""
app/worker.py — Upstream Clinical AI: Celery Inference Worker

Processes uploaded volumes and publishes the scan record and overlay arrays.
Models are loaded on demand and reused by the worker.
"""

# ── Standard library ──────────────────────────────────────────────────────────
import logging
import os
import sys
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryFile
from typing import Any

# ── Third-party ───────────────────────────────────────────────────────────────
import matplotlib
import nibabel as nib
import numpy as np
import torch
from app.task_queue import celery_app
from src.model_files import MODELS, verify


def verify_model_files():
    for number, name in (("297", "TOTALSEG_LIVER_MODEL_DIR"), ("591", "TOTALSEG_LESION_MODEL_DIR")):
        for file, digest in MODELS[number][-1].items():
            verify(Path(os.environ[name]) / file, digest)


if os.getenv("TOTALSEG_LESION_MODEL_DIR"):
    verify_model_files()

from app import runner  # registers cancellable workspace tasks

# ── Path resolution (must run before local imports) ───────────────────────────
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC_DIR = os.path.join(ROOT_DIR, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

# ── Local imports (src/) ──────────────────────────────────────────────────────
from database import LesionResult, Patient, Scan, SessionLocal
from medical_io import load_ct_with_geometry
from object_storage import cache_key, local_copy, put, remove
from totalseg_inference import predict_masked_lesions

# ── Matplotlib non-interactive backend (required for server environments) ─────
matplotlib.use("Agg")

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ── Celery Application ────────────────────────────────────────────────────────
device = torch.device("cpu")


# ── Celery Task ───────────────────────────────────────────────────────────────

@celery_app.task(bind=True, name="process_ct_scan")
def process_ct_scan(
    self,
    patient_id: int,
    file_path: str,
    original_filename: str,
) -> dict[str, Any]:
    """Process the staged scan and return a scan ID or an error to the viewer."""
    db = SessionLocal()
    key = None
    try:
        # Stage 1: Load volume
        self.update_state(
            state="PROGRESS",
            meta={"message": "Loading CT Volume into memory..."},
        )
        def progress(message):
            self.update_state(state="PROGRESS", meta={"message": message})

        with (local_copy(file_path) if file_path.startswith("uploads/") else nullcontext(file_path)) as source:
            source = str(source)
            if not source.lower().endswith((".nii", ".nii.gz")):
                raise ValueError("Upload a complete DICOM series in the portal or a 3D NIfTI volume.")
            scan = nib.load(source)
            response = predict_masked_lesions(source, scan, device, progress)
            volume_hu, spacing, spatial_unit = load_ct_with_geometry(source)

        # Stage 4: Persist results to database
        self.update_state(
            state="PROGRESS",
            meta={"message": "Saving clinical records to database..."},
        )

        total_lesion_volume = float(
            np.sum(response.get("lesion_mask_volume", np.zeros(1)))
        )

        new_scan = Scan(
            patient_id=patient_id,
            uploaded_file_name=original_filename,
            classification=response["classification"],
            confidence_score=response["confidence"],
            liver_slices=int(response["liver_slices_detected"]),
            lesion_slices=int(response["lesion_positive_slices"]),
            total_lesion_volume=total_lesion_volume,
        )
        db.add(new_scan)
        db.flush()

        for slice_idx in response.get("suspicious_slices", []):
            db.add(LesionResult(
                scan_id=new_scan.id,
                slice_number=slice_idx,
                lesion_detected=True,
                confidence=response["slice_confidences"][slice_idx],
            ))

        # Stage 5: Store 3D arrays in object storage
        self.update_state(
            state="PROGRESS",
            meta={"message": "Saving scan visuals..."},
        )
        key = cache_key(new_scan.id)
        liver_mask = response.get("liver_mask_volume", response.get("liver_mask"))
        lesion_mask = response.get("lesion_mask_volume", response.get("lesion_mask"))

        grid_scale = np.divide(volume_hu.shape, lesion_mask.shape)
        mask_spacing = spacing * grid_scale
        mm_per_unit = {"meter": 1000, "mm": 1, "micron": 0.001}.get(spatial_unit, np.nan)
        with TemporaryFile() as archive:
            np.savez_compressed(
                archive,
                original_shape=volume_hu.shape,
                original_spacing=spacing,
                spatial_unit=spatial_unit,
                mask_to_original_scale=grid_scale,
                mask_spacing=mask_spacing,
                lesion_volume_ml=total_lesion_volume * np.prod(mask_spacing * mm_per_unit) / 1000,
                volume_hu=volume_hu,
                liver_mask=liver_mask,
                lesion_mask=lesion_mask,
            )
            archive.seek(0)
            put(key, archive)

        scan_id = new_scan.id
        db.commit()

        final_result: dict[str, Any] = {
            "status": "success",
            "scan_id": scan_id,
            "classification": response["classification"],
            "confidence": response["confidence"],
            "suspicious_slices": response.get("suspicious_slices", []),
        }
        if "model" in response:
            final_result["model"] = response["model"]
        logger.info("Scan %d complete. Classification: %s", scan_id, response["classification"])
        return final_result

    except Exception as exc:
        db.rollback()
        error_result: dict[str, Any] = {"status": "failed", "error": str(exc)}
        if key:
            try:
                remove(key)
            except Exception:
                logger.exception("Could not clean up incomplete scan cache")
        logger.error("Inference task failed for patient %d: %s", patient_id, exc)
        return error_result

    finally:
        db.close()
        try:
            if file_path.startswith("uploads/"):
                remove(file_path)
            elif os.path.exists(file_path):
                os.remove(file_path)
        except Exception:
            logger.exception("Could not clean up staged upload")
