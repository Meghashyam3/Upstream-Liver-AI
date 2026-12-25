"""
src/inference.py — Upstream Clinical AI: Two-Stage PyTorch Inference Pipeline

Implements the core AI inference logic that processes a full 3D CT volume
through two sequential U-Net models and a CNN classifier:

    Stage 1 — Liver Segmentation:
        The Stage 1 U-Net (unet_liver_stage1_best.pth) scans every 2D axial
        slice in batches, producing a binary liver mask. Only the largest
        connected component is retained to eliminate spurious activations.

    Stage 2 — Lesion Detection:
        For each slice where liver was detected, an ROI crop is extracted
        around the liver bounding box (with padding), masked to remove
        non-liver tissue, and passed to the Stage 2 U-Net
        (unet_lesion_stage2_best.pth) to produce a lesion mask.

    Stage 3 — Lesion Classification:
        For each slice where Stage 2 found a candidate lesion, a tight crop
        around the largest lesion bounding box is fed to the LesionClassifier
        CNN (lesion_classifier_best.pth). Only predictions with >50% confidence
        are retained as confirmed positive findings.
"""

# ── Standard library ──────────────────────────────────────────────────────────
import os
from typing import Any

# ── Third-party ───────────────────────────────────────────────────────────────
import cv2
import matplotlib
import matplotlib.colors as mcolors
import matplotlib.pyplot as plt
import numpy as np
import torch
import torch.nn.functional as F
from skimage.measure import label, regionprops

matplotlib.use("Agg")

# ── Local imports ─────────────────────────────────────────────────────────────
from models.unet import AttentionUNet
from classifier import LesionClassifier

# ── Module-level Constants ────────────────────────────────────────────────────
# Padding (in pixels) added around the liver bounding box before the Stage 2 crop
ROI_PADDING: int = 20

# All slices are resized to this spatial resolution before inference
INFERENCE_TARGET_SIZE: tuple[int, int] = (256, 256)

# Confidence threshold (%) above which a candidate lesion is confirmed positive
LESION_CONFIDENCE_THRESHOLD: float = 50.0


# ── Utility Functions ─────────────────────────────────────────────────────────

def get_largest_connected_component(binary_mask: np.ndarray) -> np.ndarray:
    """Retain only the largest connected region in a binary mask.

    Used after Stage 1 liver segmentation to eliminate small spurious
    activations outside the liver (e.g., in the heart or kidneys).

    Args:
        binary_mask: A 2D boolean or binary float array of shape (H, W).

    Returns:
        A float32 array of shape (H, W) with only the largest connected
        component set to 1.0. Returns the input unchanged if no components
        are found.
    """
    labeled = label(binary_mask)
    if labeled.max() == 0:
        return binary_mask
    component_sizes = np.bincount(labeled.flat)
    largest_label = np.argmax(component_sizes[1:]) + 1
    return (labeled == largest_label).astype(np.float32)


# ── Model Loading ─────────────────────────────────────────────────────────────

def load_models(
    stage1_path: str,
    stage2_path: str,
    stage3_path: str,
    device: torch.device,
) -> tuple[AttentionUNet, AttentionUNet, LesionClassifier]:
    """Load all three pre-trained model weights from disk into inference mode.

    Stage 1 and Stage 2 use AttentionUNet (Phase 1 upgrade). Stage 3 uses
    the existing LesionClassifier CNN (unchanged). All models are set to
    eval() mode and moved to the target device. Called once at Celery worker startup.

    Args:
        stage1_path: Absolute path to the Stage 1 AttentionUNet checkpoint (.pth file).
        stage2_path: Absolute path to the Stage 2 AttentionUNet checkpoint (.pth file).
        stage3_path: Absolute path to the LesionClassifier checkpoint (.pth file).
        device: The torch.device to load models onto ('cuda' or 'cpu').

    Returns:
        A tuple of (stage1_model, stage2_model, classifier_model), all in
        eval mode and transferred to the specified device.
    """
    stage1 = AttentionUNet(in_channels=1, out_channels=1).to(device).eval()
    stage1.load_state_dict(torch.load(stage1_path, map_location=device))

    stage2 = AttentionUNet(in_channels=1, out_channels=1).to(device).eval()
    stage2.load_state_dict(torch.load(stage2_path, map_location=device))

    classifier = LesionClassifier().to(device).eval()
    classifier.load_state_dict(torch.load(stage3_path, map_location=device))

    return stage1, stage2, classifier


# ── Main Inference Entry Point ────────────────────────────────────────────────

def run_volume_inference_service(
    volume_hu: np.ndarray,
    stage1_model: AttentionUNet,
    stage2_model: AttentionUNet,
    classifier_model: LesionClassifier,
    device: torch.device,
    batch_size: int = 16,
    *,
    transpose_slices: bool = False,
    return_lesion_probabilities: bool = False,
    preserve_stage2_context: bool = False,
) -> dict[str, Any]:
    """Run the complete two-stage inference pipeline on a 3D CT volume.

    Processes every axial slice through Stage 1 (liver segmentation) in
    batches, then for each liver-containing slice, runs Stage 2 (lesion
    detection) and Stage 3 (classification). Results are aggregated into
    a summary dict used by the Celery worker to build the database record.

    Args:
        volume_hu: A 3D numpy array of shape (N_slices, H, W) containing
            HU-windowed and normalized CT values in [0.0, 1.0].
        stage1_model: The loaded Stage 1 liver segmentation U-Net.
        stage2_model: The loaded Stage 2 lesion detection U-Net.
        classifier_model: The loaded LesionClassifier CNN.
        device: The torch.device to run inference on.
        batch_size: Number of slices to process simultaneously in Stage 1.
            Larger values are faster but use more GPU/CPU memory. Default: 16.

        transpose_slices: Use the training slice orientation and restore the source axes.
        return_lesion_probabilities: Include the mapped Stage 2 scores for offline
            threshold evaluation. Areas outside the model crop have score zero.
        preserve_stage2_context: Include tissue outside the liver within the ROI for
            evaluation of checkpoints trained on context-preserving crops.

    Returns:
        A dict containing:
            - error (None): Always None on success.
            - total_slices_analyzed (int): Total number of input slices.
            - liver_slices_detected (int): Slices where Stage 1 found liver.
            - lesion_positive_slices (int): Slices with confirmed lesions.
            - suspicious_slices (list[int]): Slice indices with detections.
            - classification (str): Human-readable clinical classification.
            - confidence (float): Highest classifier confidence score (0–100).
            - volume_hu (np.ndarray): The (possibly resized) input volume.
            - liver_mask_volume (np.ndarray): 3D binary liver mask array.
            - lesion_mask_volume (np.ndarray): 3D binary lesion mask array.
    """
    if volume_hu.ndim == 2:
        volume_hu = np.expand_dims(volume_hu, axis=0)

    if transpose_slices:
        volume_hu = volume_hu.swapaxes(1, 2)

    total_slices = volume_hu.shape[0]
    liver_slices_detected = 0
    lesion_positive_slices = 0
    temperature = float(os.getenv("CLASSIFIER_TEMPERATURE", "1"))
    if not np.isfinite(temperature) or temperature <= 0:
        raise ValueError("CLASSIFIER_TEMPERATURE must be finite and positive")
    highest_confidence = 0.0
    suspicious_slices: list[int] = []
    slice_confidences: dict[int, float] = {}

    liver_mask_volume = np.zeros((total_slices, *INFERENCE_TARGET_SIZE), dtype=np.float32)
    lesion_mask_volume = np.zeros((total_slices, *INFERENCE_TARGET_SIZE), dtype=np.float32)

    lesion_probabilities = np.zeros_like(lesion_mask_volume) if return_lesion_probabilities else None

    # Pre-resize entire volume to target size to avoid per-slice overhead
    if volume_hu.shape[1:] != INFERENCE_TARGET_SIZE:
        resized_vol = np.zeros(
            (total_slices, *INFERENCE_TARGET_SIZE), dtype=np.float32
        )
        for i in range(total_slices):
            resized_vol[i] = cv2.resize(
                volume_hu[i], INFERENCE_TARGET_SIZE, interpolation=cv2.INTER_AREA
            )
        volume_hu = resized_vol

    with torch.no_grad():
        for batch_start in range(0, total_slices, batch_size):
            batch_slices = volume_hu[batch_start: batch_start + batch_size]
            tensor_batch = (
                torch.tensor(batch_slices, dtype=torch.float32)
                .unsqueeze(1)
                .to(device)
            )

            # ── Stage 1: Batch liver segmentation ────────────────────────────
            stage1_probs = (
                torch.sigmoid(stage1_model(tensor_batch)).cpu().numpy().squeeze(1)
            )

            for j, orig_slice in enumerate(batch_slices):
                global_idx = batch_start + j
                raw_mask = stage1_probs[j] > 0.5
                liver_mask = get_largest_connected_component(raw_mask)

                rows, cols = np.where(liver_mask > 0)
                if len(rows) == 0:
                    continue  # No liver detected in this slice

                liver_slices_detected += 1
                liver_mask_volume[global_idx] = liver_mask

                # ── Build ROI crop around the liver bounding box ──────────────
                min_y = max(0, int(np.min(rows)) - ROI_PADDING)
                max_y = min(INFERENCE_TARGET_SIZE[0], int(np.max(rows)) + ROI_PADDING)
                min_x = max(0, int(np.min(cols)) - ROI_PADDING)
                max_x = min(INFERENCE_TARGET_SIZE[1], int(np.max(cols)) + ROI_PADDING)

                # Use the crop convention associated with the Stage 2 checkpoint.
                roi_source = orig_slice if preserve_stage2_context else orig_slice * liver_mask
                roi_crop = roi_source[min_y:max_y, min_x:max_x]

                # Centre-pad the crop into the target canvas
                crop_h, crop_w = roi_crop.shape
                stage2_input = np.zeros(INFERENCE_TARGET_SIZE, dtype=np.float32)
                offset_y = (INFERENCE_TARGET_SIZE[0] - crop_h) // 2
                offset_x = (INFERENCE_TARGET_SIZE[1] - crop_w) // 2
                stage2_input[
                    offset_y: offset_y + crop_h,
                    offset_x: offset_x + crop_w,
                ] = roi_crop

                # ── Stage 2: Lesion segmentation on ROI ──────────────────────
                t2 = (
                    torch.tensor(stage2_input, dtype=torch.float32)
                    .unsqueeze(0)
                    .unsqueeze(0)
                    .to(device)
                )
                crop_probabilities = torch.sigmoid(stage2_model(t2))[
                    0, 0, offset_y:offset_y + crop_h, offset_x:offset_x + crop_w
                ]
                final_lesion_mask = lesion_mask_volume[global_idx]
                final_lesion_mask[min_y:max_y, min_x:max_x] = (crop_probabilities > 0.5).cpu().numpy()
                if lesion_probabilities is not None:
                    lesion_probabilities[global_idx, min_y:max_y, min_x:max_x] = crop_probabilities.cpu().numpy()

                if np.max(final_lesion_mask) == 0:
                    continue  # No lesion candidate in this slice

                # ── Stage 3: Classify the largest lesion candidate ────────────
                lesion_labels = label(final_lesion_mask)
                regions = regionprops(lesion_labels)
                largest_region = max(regions, key=lambda r: r.area)
                ly, lx, hy, hx = largest_region.bbox

                # Add margin around the bounding box for the classifier crop
                ly = max(0, ly - 10)
                hy = min(INFERENCE_TARGET_SIZE[0], hy + 10)
                lx = max(0, lx - 10)
                hx = min(INFERENCE_TARGET_SIZE[1], hx + 10)

                classifier_crop = cv2.resize(
                    orig_slice[ly:hy, lx:hx], (128, 128)
                )
                t3 = (
                    torch.tensor(classifier_crop, dtype=torch.float32)
                    .unsqueeze(0)
                    .unsqueeze(0)
                    .to(device)
                )
                confidence = (
                    F.softmax(classifier_model(t3) / temperature, dim=1)[0][1].item() * 100
                )

                if confidence > LESION_CONFIDENCE_THRESHOLD:
                    lesion_positive_slices += 1
                    suspicious_slices.append(global_idx)
                    slice_confidences[global_idx] = round(confidence, 2)
                    if confidence > highest_confidence:
                        highest_confidence = confidence

    if transpose_slices:
        volume_hu = volume_hu.swapaxes(1, 2)
        liver_mask_volume = liver_mask_volume.swapaxes(1, 2)
        lesion_mask_volume = lesion_mask_volume.swapaxes(1, 2)
        if lesion_probabilities is not None:
            lesion_probabilities = lesion_probabilities.swapaxes(1, 2)

    return {
        "error": None,
        "total_slices_analyzed": total_slices,
        "liver_slices_detected": liver_slices_detected,
        "lesion_positive_slices": lesion_positive_slices,
        "suspicious_slices": suspicious_slices,
        "slice_confidences": slice_confidences,
        "classification": (
            "Unable to assess lesions: liver not detected"
            if liver_slices_detected == 0
            else "Possible liver lesion detected"
            if lesion_positive_slices > 0
            else "No suspicious lesions detected"
        ),
        "confidence": round(highest_confidence, 2),
        "volume_hu": volume_hu,
        "liver_mask_volume": liver_mask_volume,
        "lesion_mask_volume": lesion_mask_volume,
        **({"lesion_probability_volume": lesion_probabilities} if return_lesion_probabilities else {}),
    }
