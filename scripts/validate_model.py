"""
scripts/validate_model.py — Upstream Clinical AI: Clinical Validation Benchmark

Runs the full two-stage inference pipeline against every paired volume +
ground-truth segmentation in data/raw/, and computes publication-grade
clinical metrics. Outputs a formal JSON report and a terminal summary table
suitable for screenshot and inclusion in a hospital pitch deck.

Usage:
    # Run from the repository root
    python scripts/validate_model.py --limit 5
    python scripts/validate_model.py --all

Expected data layout in data/raw/:
    volume-0.nii  ←→  segmentation-0.nii
    volume-1.nii  ←→  segmentation-1.nii
    ...
    volume-50.nii ←→  segmentation-50.nii

Segmentation label values (LiTS 2017 standard):
    0 → Background
    1 → Liver (without lesion)
    2 → Lesion (within liver)

Metrics computed:
    Liver Dice Score  — Overlap between AI liver mask and ground truth liver+lesion (label > 0)
    Lesion Dice Score — Overlap between AI lesion mask and ground truth lesion (label == 2)
    Sensitivity       — Of all true lesion voxels, what fraction did the AI find?
    Specificity       — Of all non-lesion voxels, what fraction did the AI correctly ignore?
    Volume Error %    — How close is the AI's liver volume estimate to ground truth?
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

import nibabel as nib
import numpy as np
import torch

# ── Path Setup ────────────────────────────────────────────────────────────────
ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
sys.path.insert(0, str(SRC_DIR))

from inference import run_volume_inference_service, load_models
from medical_io import apply_clinical_windowing

# ── Configuration ─────────────────────────────────────────────────────────────
DATA_DIR        = ROOT_DIR / "data" / "raw"
WEIGHTS_DIR     = ROOT_DIR / "weights"
OUTPUT_PATH     = ROOT_DIR / "model_validation_report.json"

STAGE1_WEIGHTS  = WEIGHTS_DIR / "unet_liver_stage1_best.pth"
STAGE2_WEIGHTS  = WEIGHTS_DIR / "unet_lesion_stage2_best.pth"
STAGE3_WEIGHTS  = WEIGHTS_DIR / "lesion_classifier_best.pth"

# Dice smooth factor (avoids division by zero on empty masks)
SMOOTH = 1e-6


# ── Metric Functions ──────────────────────────────────────────────────────────

def dice_score(pred: np.ndarray, target: np.ndarray) -> float:
    """Compute binary Dice coefficient between two boolean arrays."""
    pred_flat   = pred.flatten().astype(bool)
    target_flat = target.flatten().astype(bool)
    intersection = (pred_flat & target_flat).sum()
    return float((2.0 * intersection + SMOOTH) / (pred_flat.sum() + target_flat.sum() + SMOOTH))


def sensitivity(pred: np.ndarray, target: np.ndarray) -> float:
    """Sensitivity (Recall) = TP / (TP + FN).

    Of all real lesion voxels, what fraction did the AI detect?
    The most critical metric for a clinical screening tool.
    """
    tp = (pred.astype(bool) & target.astype(bool)).sum()
    fn = (~pred.astype(bool) & target.astype(bool)).sum()
    return float((tp + SMOOTH) / (tp + fn + SMOOTH))


def specificity(pred: np.ndarray, target: np.ndarray) -> float:
    """Specificity = TN / (TN + FP).

    Of all non-lesion voxels, what fraction did the AI correctly ignore?
    Measures false positive rate (over-diagnosis).
    """
    tn = (~pred.astype(bool) & ~target.astype(bool)).sum()
    fp = (pred.astype(bool) & ~target.astype(bool)).sum()
    return float((tn + SMOOTH) / (tn + fp + SMOOTH))


def volume_error_pct(pred: np.ndarray, target: np.ndarray) -> float:
    """Volume Error % = |pred_voxels - gt_voxels| / gt_voxels × 100."""
    gt_vol = target.astype(bool).sum()
    if gt_vol == 0:
        return 0.0
    pred_vol = pred.astype(bool).sum()
    return float(abs(pred_vol - gt_vol) / gt_vol * 100.0)


# ── Main Validation Loop ──────────────────────────────────────────────────────

def run_validation(limit: int | None = 5) -> None:
    print("=" * 65)
    print("  UPSTREAM CLINICAL AI — CLINICAL VALIDATION BENCHMARK")
    print("=" * 65)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"\n  Device   : {device.type.upper()}")
    print(f"  Data dir : {DATA_DIR}")
    print(f"  Weights  : {WEIGHTS_DIR}\n")

    # Check that retrained weights exist
    for w in [STAGE1_WEIGHTS, STAGE2_WEIGHTS, STAGE3_WEIGHTS]:
        if not w.exists():
            print(f"  ❌  Weight file not found: {w}")
            print("  Run the Google Colab retraining guide first, then place the new")
            print("  .pth files in the weights/ directory.")
            sys.exit(1)

    print("  Loading models...")
    stage1_model, stage2_model, classifier_model = load_models(
        str(STAGE1_WEIGHTS),
        str(STAGE2_WEIGHTS),
        str(STAGE3_WEIGHTS),
        device,
    )
    print("  Models loaded. ✅\n")

    # Find all paired volumes
    volume_files = sorted(DATA_DIR.glob("volume-*.nii"))
    if not volume_files:
        print("  ❌  No volume-*.nii files found in data/raw/")
        sys.exit(1)

    paired = []
    for vol_path in volume_files:
        idx = vol_path.stem.split("-")[1]
        seg_path = DATA_DIR / f"segmentation-{idx}.nii"
        if seg_path.exists():
            paired.append((vol_path, seg_path))

    available = len(paired)
    paired = paired[:limit]
    print(f"  Selected {len(paired)} of {available} pairs.")
    if not paired:
        raise SystemExit("No paired volume / segmentation files found.")
    print(f"  {'Vol':<6} {'Liver Dice':>11} {'Lesion Dice':>12} {'Sensitivity':>12} {'Specificity':>12} {'Vol Err%':>9} {'Time':>7}")
    print(f"  {'-'*6} {'-'*11} {'-'*12} {'-'*12} {'-'*12} {'-'*9} {'-'*7}")

    per_volume_results = []

    for vol_path, seg_path in paired:
        vol_idx = vol_path.stem.split("-")[1]
        t_start = time.time()

        try:
            # ── Load volume & apply windowing ─────────────────────────────────
            nii_vol = nib.load(str(vol_path))
            raw_hu  = nii_vol.get_fdata().astype(np.float32)
            # NIfTI axis order is (X, Y, Z) → transpose to (Z, X, Y) for inference
            raw_hu  = np.transpose(raw_hu, (2, 0, 1))
            volume_windowed = apply_clinical_windowing(raw_hu)

            # ── Load ground truth segmentation ─────────────────────────────────
            nii_seg = nib.load(str(seg_path))
            seg_arr = nii_seg.get_fdata().astype(np.uint8)
            # Transpose segmentation to same axis order
            seg_arr = np.transpose(seg_arr, (2, 0, 1))

            gt_liver  = (seg_arr > 0).astype(np.float32)   # label 1 or 2 = liver region
            gt_lesion = (seg_arr == 2).astype(np.float32)  # label 2 = lesion only

            # ── Run two-stage inference ────────────────────────────────────────
            result = run_volume_inference_service(
                volume_windowed,
                stage1_model,
                stage2_model,
                classifier_model,
                device,
                batch_size=16,
            )

            pred_liver  = result["liver_mask_volume"] > 0.5
            pred_lesion = result["lesion_mask_volume"] > 0.5

            # ── Resize GT to match inference output size (256×256) ─────────────
            import cv2
            n_slices = pred_liver.shape[0]
            gt_liver_rs  = np.zeros_like(pred_liver, dtype=np.float32)
            gt_lesion_rs = np.zeros_like(pred_lesion, dtype=np.float32)
            n_gt_slices  = min(gt_liver.shape[0], n_slices)
            for i in range(n_gt_slices):
                gt_liver_rs[i]  = cv2.resize(gt_liver[i], (256, 256), interpolation=cv2.INTER_NEAREST)
                gt_lesion_rs[i] = cv2.resize(gt_lesion[i], (256, 256), interpolation=cv2.INTER_NEAREST)

            # ── Compute metrics ────────────────────────────────────────────────
            liver_dice   = dice_score(pred_liver, gt_liver_rs > 0.5)
            lesion_dice  = dice_score(pred_lesion, gt_lesion_rs > 0.5)
            sens         = sensitivity(pred_lesion, gt_lesion_rs > 0.5)
            spec         = specificity(pred_lesion, gt_lesion_rs > 0.5)
            vol_err      = volume_error_pct(pred_liver, gt_liver_rs > 0.5)
            elapsed      = time.time() - t_start

            per_volume_results.append({
                "volume_index"   : vol_idx,
                "liver_dice"     : round(liver_dice, 4),
                "lesion_dice"    : round(lesion_dice, 4),
                "sensitivity"    : round(sens, 4),
                "specificity"    : round(spec, 4),
                "volume_error_%"  : round(vol_err, 2),
                "inference_sec"  : round(elapsed, 1),
                "status"         : "ok",
            })

            print(f"  {vol_idx:<6} {liver_dice:>11.4f} {lesion_dice:>12.4f} {sens:>12.4f} {spec:>12.4f} {vol_err:>8.1f}% {elapsed:>6.1f}s")

        except Exception as exc:
            elapsed = time.time() - t_start
            print(f"  {vol_idx:<6} {'ERROR':>11} {'—':>12} {'—':>12} {'—':>12} {'—':>9} {elapsed:>6.1f}s  ({exc})")
            per_volume_results.append({
                "volume_index": vol_idx,
                "status": "error",
                "error": str(exc),
            })

    # ── Aggregate Metrics ─────────────────────────────────────────────────────
    ok_results = [r for r in per_volume_results if r["status"] == "ok"]

    if ok_results:
        avg_liver_dice  = np.mean([r["liver_dice"]    for r in ok_results])
        avg_lesion_dice = np.mean([r["lesion_dice"]   for r in ok_results])
        avg_sensitivity = np.mean([r["sensitivity"]   for r in ok_results])
        avg_specificity = np.mean([r["specificity"]   for r in ok_results])
        avg_vol_err     = np.mean([r["volume_error_%"] for r in ok_results])

        aggregate = {
            "volumes_evaluated"       : len(ok_results),
            "volumes_failed"          : len(per_volume_results) - len(ok_results),
            "avg_liver_dice"          : round(float(avg_liver_dice),  4),
            "avg_lesion_dice"         : round(float(avg_lesion_dice), 4),
            "avg_sensitivity"         : round(float(avg_sensitivity), 4),
            "avg_specificity"         : round(float(avg_specificity), 4),
            "avg_volume_error_%"      : round(float(avg_vol_err),     2),
        }

        print(f"\n  {'─'*65}")
        print(f"  AGGREGATE RESULTS  ({len(ok_results)}/{len(paired)} volumes)")
        print(f"  {'─'*65}")
        print(f"  Liver Dice Score  : {avg_liver_dice:.4f}  (target > 0.92)")
        print(f"  Lesion Dice Score : {avg_lesion_dice:.4f}  (target > 0.55)")
        print(f"  Sensitivity       : {avg_sensitivity:.4f}  (target > 0.85)")
        print(f"  Specificity       : {avg_specificity:.4f}  (target > 0.90)")
        print(f"  Avg Volume Error  : {avg_vol_err:.2f}%")
        print(f"  {'─'*65}\n")

        # Clinical readiness assessment
        print("  CLINICAL READINESS ASSESSMENT:")
        checks = [
            ("Liver Dice > 0.92",    avg_liver_dice  > 0.92),
            ("Lesion Dice > 0.55",   avg_lesion_dice > 0.55),
            ("Sensitivity > 0.85",   avg_sensitivity > 0.85),
            ("Specificity > 0.90",   avg_specificity > 0.90),
        ]
        all_pass = True
        for label_text, passed in checks:
            status = "✅  PASS" if passed else "❌  FAIL"
            print(f"    {status}  —  {label_text}")
            if not passed:
                all_pass = False

        verdict = "READY FOR CLINICAL PILOT STUDY" if all_pass else "FURTHER TRAINING RECOMMENDED"
        print(f"\n  VERDICT: {verdict}\n")

    else:
        aggregate = {"error": "No volumes evaluated successfully."}

    # ── Save Report ───────────────────────────────────────────────────────────
    report = {
        "report_title"    : "Upstream Clinical AI — Model Validation Report",
        "model_architecture": "AttentionUNet (Phase 1 Upgrade)",
        "dataset"         : "LiTS 2017 Benchmark",
        "aggregate"       : aggregate,
        "per_volume"      : per_volume_results,
    }

    output_path = OUTPUT_PATH if limit is None else OUTPUT_PATH.with_stem(f"{OUTPUT_PATH.stem}_limit_{limit}")
    with open(output_path, "w") as f:
        json.dump(report, f, indent=2)

    print(f"  Report saved to: {output_path}")
    if len(ok_results) != len(paired):
        raise SystemExit(1)
    print("=" * 65)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Benchmark paired LiTS volumes.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--limit", type=int, default=5, help="Maximum pairs to evaluate (default 5)")
    group.add_argument("--all", action="store_true", help="Evaluate every pair")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be positive")
    run_validation(None if args.all else args.limit)
