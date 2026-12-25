"""
src/medical_io.py — Upstream Clinical AI: Medical Image I/O Utilities

Provides functions for loading and preprocessing medical imaging data from
both DICOM and NIfTI file formats. All functions return normalized float32
numpy arrays with values in [0.0, 1.0], ready for direct model inference.

Key preprocessing step — Clinical HU Windowing:
    CT images are stored in Hounsfield Units (HU). Raw HU values span from
    -3024 (air) to +3071 (dense bone). Feeding raw values to the network
    introduces massive noise from irrelevant tissues. The windowing function
    clips to the soft-tissue/liver window [-100, +200 HU] and linearly
    normalizes to [0.0, 1.0], making liver and tumor boundaries clearly visible
    while suppressing bone and air artifacts.
"""

# ── Standard library ──────────────────────────────────────────────────────────
import io
from datetime import datetime
from typing import Dict, List, Optional, Tuple

# ── Third-party ───────────────────────────────────────────────────────────────
import nibabel as nib
import numpy as np
import pydicom

# ── HU Windowing Constants ────────────────────────────────────────────────────
# Soft-tissue / liver window — standard clinical values for abdominal CT
HU_WINDOW_MIN: int = -100
HU_WINDOW_MAX: int = 200


# ── HU Windowing ─────────────────────────────────────────────────────────────

def apply_clinical_windowing(
    image_hu: np.ndarray,
    window_min: int = HU_WINDOW_MIN,
    window_max: int = HU_WINDOW_MAX,
) -> np.ndarray:
    """Apply clinical HU windowing and normalize CT values to [0.0, 1.0].

    Clips the raw Hounsfield Unit values to the soft-tissue window, then
    linearly scales to the [0.0, 1.0] range expected by the U-Net models.

    Args:
        image_hu: A numpy array of raw Hounsfield Unit values (any shape).
        window_min: Lower HU clip value. Default -100 (soft tissue window).
        window_max: Upper HU clip value. Default 200 (soft tissue window).

    Returns:
        A float32 numpy array of the same shape with values in [0.0, 1.0].
    """
    image_clipped = np.clip(image_hu, window_min, window_max)
    image_normalized = (image_clipped - window_min) / (window_max - window_min)
    return image_normalized.astype(np.float32)


# ── NIfTI Loading ─────────────────────────────────────────────────────────────

def load_nifti_volume(filepath: str) -> np.ndarray:
    """Load a 3D NIfTI volume from disk and apply clinical HU windowing.

    Handles both compressed (.nii.gz) and uncompressed (.nii) NIfTI files.
    The volume axis order is transposed from NIfTI convention (X, Y, Z) to
    the slice-first convention (Z, X, Y) expected by the inference pipeline.

    Args:
        filepath: Absolute or relative path to the .nii or .nii.gz file.

    Returns:
        A float32 numpy array of shape (N_slices, H, W) with values in [0, 1].

    Raises:
        ValueError: If the file cannot be read or parsed by nibabel.
    """
    return load_nifti_with_geometry(filepath)[0]


DICOM_STACK_DESCRIPTION = b"Upstream DICOM stack in row-column order"


def needs_training_slice_transpose(filepath: str) -> bool:
    """Return whether the loaded volume uses NIfTI X/Y axes instead of DICOM rows/columns."""
    if filepath.lower().endswith(".dcm"):
        return False
    description = nib.load(filepath).header["descrip"].item()
    return description != DICOM_STACK_DESCRIPTION


def load_ct_with_geometry(filepath: str) -> tuple[np.ndarray, np.ndarray, str]:
    """Load a NIfTI volume or one single-frame DICOM image for inference."""
    if not filepath.lower().endswith(".dcm"):
        return load_nifti_with_geometry(filepath)

    dataset = pydicom.dcmread(filepath)
    if int(getattr(dataset, "NumberOfFrames", 1)) != 1 or int(dataset.SamplesPerPixel) != 1:
        raise ValueError("Expected a single-frame grayscale DICOM image")
    pixels = dataset.pixel_array.astype(np.float32)
    slope = float(getattr(dataset, "RescaleSlope", 1))
    intercept = float(getattr(dataset, "RescaleIntercept", 0))
    height, width = getattr(dataset, "PixelSpacing", (np.nan, np.nan))
    depth = getattr(dataset, "SliceThickness", np.nan)
    return (
        apply_clinical_windowing((pixels * slope + intercept)[None]),
        np.array([depth, height, width], dtype=float),
        "mm",
    )


def load_nifti_with_geometry(filepath: str):
    """Return windowed slices, native Z/X/Y spacing and the NIfTI spatial unit."""
    try:
        nii = nib.load(filepath)
        x, y, z = nii.header.get_zooms()[:3]
        unit = nii.header.get_xyzt_units()[0]
        image_hu = nii.get_fdata().astype(np.float32)
        # Transpose from NIfTI (X, Y, Z) → inference pipeline (Z, X, Y)
        image_hu = np.transpose(image_hu, (2, 0, 1))
        return apply_clinical_windowing(image_hu), np.array([z, x, y]), unit
    except Exception as exc:
        raise ValueError(f"Failed to parse NIfTI file: {exc}") from exc


# ── DICOM Metadata Extraction ─────────────────────────────────────────────────

def extract_dicom_metadata(dicom_file) -> Dict[str, Optional[str]]:
    """Extract clinical metadata fields from a DICOM dataset or file object.

    Safely reads common DICOM tags with fallback defaults for any missing
    or malformed values. Intended for populating the Patient database record
    during DICOM ingestion.

    Args:
        dicom_file: Either a pydicom.Dataset instance, a file-like object
            with a .read() method, or raw bytes.

    Returns:
        A dict with the following string keys:
            - patient_name (str): Patient name ('' if missing).
            - patient_id (str): PatientID tag value ('' if missing).
            - patient_age (int | None): Age in years, or None if unavailable.
            - patient_sex (str | None): Biological sex, or None.
            - study_date (str): YYYYMMDD format (today if missing).
            - study_time (str): HHMMSS format ('000000' if missing).
            - series_description (str): SeriesDescription tag ('CT Scan' fallback).
            - modality (str): Modality tag ('CT' fallback).

    Raises:
        ValueError: If the DICOM file cannot be read or parsed by pydicom.
    """
    try:
        if isinstance(dicom_file, pydicom.Dataset):
            file_obj = dicom_file
        else:
            raw = dicom_file.read() if hasattr(dicom_file, "read") else dicom_file
            file_obj = pydicom.dcmread(io.BytesIO(raw))

        # Patient name
        patient_name = str(getattr(file_obj, "PatientName", "")).replace("^", " ").strip()
        if patient_name.lower() == "unknown patient":
            patient_name = ""

        # Patient ID
        patient_id = str(getattr(file_obj, "PatientID", "") or "").strip()
        if patient_id.lower() == "unknown":
            patient_id = ""

        # Patient age (stored as "045Y" etc.)
        patient_age: Optional[int] = None
        raw_age = getattr(file_obj, "PatientAge", None)
        if raw_age:
            try:
                patient_age = int(str(raw_age).replace("Y", "").strip())
            except ValueError:
                patient_age = None

        # Patient sex
        patient_sex: Optional[str] = None
        raw_sex = getattr(file_obj, "PatientSex", None)
        if raw_sex:
            patient_sex = str(raw_sex).strip()

        study_date = str(
            getattr(file_obj, "StudyDate", datetime.now().strftime("%Y%m%d")) or ""
        ).strip()
        study_time = str(getattr(file_obj, "StudyTime", "000000") or "").strip()
        series_description = str(
            getattr(file_obj, "SeriesDescription", "CT Scan") or "CT Scan"
        ).strip()
        modality = str(getattr(file_obj, "Modality", "CT") or "CT").strip()

        return {
            "patient_name": patient_name,
            "patient_id": patient_id,
            "patient_age": patient_age,
            "patient_sex": patient_sex,
            "study_date": study_date,
            "study_time": study_time,
            "series_description": series_description,
            "modality": modality,
        }
    except Exception as exc:
        raise ValueError(f"Failed to extract DICOM metadata: {exc}") from exc


# ── DICOM Series Loading ──────────────────────────────────────────────────────

def load_dicom_files_batch(
    uploaded_files: List,
) -> Tuple[np.ndarray, Dict[str, Optional[str]]]:
    """Load a batch of DICOM slice files and reconstruct the 3D CT volume.

    Extracts clinical metadata from the first file, sorts all slices by
    InstanceNumber to restore correct anatomical ordering, then stacks the
    rescaled pixel arrays into a 3D volume and applies HU windowing.

    Args:
        uploaded_files: A list of file-like objects, each representing one
            DICOM slice (.dcm file) from the same CT series.

    Returns:
        A tuple of:
            - volume_hu (np.ndarray): Float32 array of shape (N, H, W)
              with windowed+normalized HU values in [0.0, 1.0].
            - metadata (dict): Clinical metadata extracted from the first
              file (see extract_dicom_metadata() for field details).

    Raises:
        ValueError: If any file cannot be read, or the slice stack fails.
    """
    try:
        slices = []
        metadata: Optional[Dict] = None

        for file_idx, file_obj in enumerate(uploaded_files):
            file_obj.seek(0)
            dicom = pydicom.dcmread(io.BytesIO(file_obj.read()))
            slices.append(dicom)
            if file_idx == 0:
                file_obj.seek(0)
                metadata = extract_dicom_metadata(dicom)

        # Sort by InstanceNumber to reconstruct correct anatomical order
        slices.sort(key=lambda x: int(getattr(x, "InstanceNumber", 0)))

        volume_hu_list = []
        for dicom in slices:
            image = dicom.pixel_array.astype(np.float32)
            slope = float(getattr(dicom, "RescaleSlope", 1.0))
            intercept = float(getattr(dicom, "RescaleIntercept", 0.0))
            volume_hu_list.append((image * slope) + intercept)

        volume_hu = np.array(volume_hu_list)
        return volume_hu, metadata

    except Exception as exc:
        raise ValueError(f"Failed to parse DICOM series: {exc}") from exc


def load_dicom_series(uploaded_files: List) -> np.ndarray:
    """Load a DICOM series and return only the windowed 3D volume array.

    Convenience wrapper around load_dicom_files_batch() when metadata is
    not required by the caller.

    Args:
        uploaded_files: A list of file-like objects for each DICOM slice.

    Returns:
        A float32 numpy array of shape (N_slices, H, W) with values in [0, 1].

    Raises:
        ValueError: If any slice cannot be read or the series is malformed.
    """
    try:
        slices = []
        for file_obj in uploaded_files:
            file_obj.seek(0)
            dicom = pydicom.dcmread(io.BytesIO(file_obj.read()))
            slices.append(dicom)

        slices.sort(key=lambda x: int(x.InstanceNumber))

        volume_hu_list = []
        for dicom in slices:
            image = dicom.pixel_array.astype(np.float32)
            slope = float(getattr(dicom, "RescaleSlope", 1.0))
            intercept = float(getattr(dicom, "RescaleIntercept", 0.0))
            volume_hu_list.append((image * slope) + intercept)

        return np.array(volume_hu_list)

    except Exception as exc:
        raise ValueError(f"Failed to parse DICOM series: {exc}") from exc