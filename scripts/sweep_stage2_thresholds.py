"""Compare Stage 2 checkpoints at matched false-positive budgets on LiTS validation."""
import json
from statistics import mean

import cv2
import nibabel as nib
import numpy as np
import torch
from scipy.ndimage import label

from trace_lesion_validation import ROOT, load_models, load_nifti_volume, run_volume_inference_service
from models.unet import AttentionUNet

THRESHOLDS = (0.05, 0.1, 0.2, 0.35, 0.5, 0.65, 0.8, 0.9, 0.95, 0.98, 0.99, 0.995, 0.999)
CASES = (45, 46, 47, 6, 5, 7, 8, 9)


def evaluate(probability, lesion, annotated, num_annotated, threshold):
    predicted_mask = probability > threshold
    components, count = label(predicted_mask)
    overlap = predicted_mask & lesion
    overlapping_voxels = int(overlap.sum())
    count_voxels = int(predicted_mask.sum() + lesion.sum())
    return {
        "dice": 2 * overlapping_voxels / count_voxels if count_voxels else None,
        "overlapping_voxels": overlapping_voxels,
        "reference_components": num_annotated,
        "detected_components": int(np.unique(annotated[overlap]).size),
        "false_positive_components": count - int(np.unique(components[overlap]).size),
    }


def aggregate(rows):
    positive = [r for r in rows if r["reference_components"]]
    return {
        "mean_dice_positive": mean(r["dice"] for r in positive),
        "detected_components": sum(r["detected_components"] for r in rows),
        "reference_components": sum(r["reference_components"] for r in rows),
        "false_positive_components": sum(r["false_positive_components"] for r in rows),
        "false_positives_per_scan": mean(r["false_positive_components"] for r in rows),
    }


def main():
    torch.set_num_threads(2)
    device = torch.device("cuda")
    weights = ROOT / "weights"
    stage1, baseline, classifier = load_models(
        str(weights / "unet_liver_stage1_best.pth"),
        str(weights / "unet_lesion_stage2_best.pth"),
        str(weights / "lesion_classifier_best.pth"),
        device,
    )
    candidate = AttentionUNet(in_channels=1, out_channels=1)
    candidate.load_state_dict(torch.load(weights / "unet_lesion_stage2_size_aware.pth",
                                         map_location="cpu", weights_only=True))
    models = {"baseline": baseline, "size_aware": candidate.eval().to(device)}
    result = {name: {str(t): {} for t in THRESHOLDS} for name in models}
    report = {"cases": list(CASES), "device": str(device), "torch_version": torch.__version__,
              "scope": "Stage 2 masks before classifier filtering; 6-connected components; any voxel overlap",
              "per_case": result}
    dataset = ROOT / "30gb_dataset"
    path = ROOT / "reports" / "stage2_threshold_sweep.json"
    for case in CASES:
        ct_path = next(dataset.rglob(f"volume-{case}.nii"))
        mask_path = next(dataset.rglob(f"segmentation-{case}.nii"))
        ct, mask = nib.load(ct_path), nib.load(mask_path)
        if ct.shape != mask.shape or not np.allclose(ct.affine, mask.affine):
            raise ValueError(f"Geometry mismatch on case {case}")
        volume = load_nifti_volume(str(ct_path))
        lesion = np.stack([
            cv2.resize(np.asarray(mask.dataobj[:, :, z], dtype=np.uint8), (256, 256),
                       interpolation=cv2.INTER_NEAREST) == 2
            for z in range(mask.shape[2])
        ])
        annotated, num_annotated = label(lesion)
        for name, model in models.items():
            prediction = run_volume_inference_service(
                volume, stage1, model, classifier, device, batch_size=2,
                transpose_slices=True, return_lesion_probabilities=True)
            probability = prediction["lesion_probability_volume"]
            np.testing.assert_array_equal(probability > 0.5, prediction["lesion_mask_volume"])
            for t in THRESHOLDS:
                result[name][str(t)][str(case)] = evaluate(probability, lesion, annotated, num_annotated, t)
            del prediction, probability
        path.write_text(json.dumps(report, indent=2) + "\n")
        print(f"Completed {case} for both checkpoints", flush=True)
    summary = {name: {t: aggregate(list(rows.values())) for t, rows in thresholds.items()}
               for name, thresholds in result.items()}
    report["summary"] = summary
    budget = summary["baseline"]["0.5"]["false_positive_components"]
    report["false_positive_budget"] = budget
    report["best_within_budget"] = {
        name: max(
            ({"threshold": float(t), **metrics} for t, metrics in thresholds.items()
             if metrics["false_positive_components"] <= budget),
            key=lambda row: (row["detected_components"], row["mean_dice_positive"],
                             -row["false_positive_components"]),
            default=None,
        )
        for name, thresholds in summary.items()
    }
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["best_within_budget"]), flush=True)


if __name__ == "__main__":
    main()
