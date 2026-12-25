"""Trace lesion misses against the local LiTS validation annotation."""
import argparse
import json
import sys
from pathlib import Path

import cv2
import nibabel as nib
import numpy as np
import torch
from scipy.ndimage import label

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from inference import load_models, run_volume_inference_service
from medical_io import load_nifti_volume


def score(pred, truth):
    predicted, total_predicted = label(pred)
    annotated, total_annotated = label(truth)
    hit = np.count_nonzero(pred & truth)
    return {
        "dice": float(2 * hit / (pred.sum() + truth.sum())) if pred.any() or truth.any() else None,
        "overlapping_voxels": int(hit),
        "reference_voxels": int(truth.sum()),
        "detected_reference_components": int(np.unique(annotated[pred & truth]).size),
        "reference_components": total_annotated,
        "false_positive_components": total_predicted - int(np.unique(predicted[pred & truth]).size),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training-orientation", action="store_true",
                        help="Use the Y/X slice orientation from training preprocessing")
    parser.add_argument("--case", type=int, action="append", help="Evaluate an aligned validation case (repeatable)")
    parser.add_argument("--remaining", action="store_true", help="Evaluate aligned validation cases missing from the report")
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--stage2-checkpoint", type=Path, help="Evaluate a separate lesion checkpoint")
    parser.add_argument("--report", type=Path, help="Write to a separate JSON report")
    args = parser.parse_args()
    if args.remaining and args.case is not None:
        parser.error("--remaining and --case are mutually exclusive")
    if args.stage2_checkpoint is not None and args.report is None:
        parser.error("--stage2-checkpoint requires --report")
    torch.set_num_threads(2)
    dataset = ROOT / "30gb_dataset"
    ct = {int(p.stem.split("-")[1]): p for p in dataset.rglob("volume-*.nii")}
    masks = {int(p.stem.split("-")[1]): p for p in dataset.rglob("segmentation-*.nii")}
    ids = sorted(ct.keys() & masks.keys())
    def aligned(i):
        a, b = nib.load(ct[i]), nib.load(masks[i])
        return a.shape == b.shape and np.allclose(a.affine, b.affine)
    invalid = [i for i in ids if not aligned(i)]
    splits = {}
    for split in ("train", "val", "stage2_train", "stage2_val", "test"):
        files = (ROOT / "data" / "processed" / split).glob("vol_*_ct.npy")
        splits[split] = sorted({int(p.name.split("_")[1]) for p in files})
    report = {
        "slice_orientation": "Y/X" if args.training_orientation else "X/Y",
        "paired_ids": ids, "unpaired_masks": sorted(masks.keys() - ct.keys()),
        "unpaired_volumes": sorted(ct.keys() - masks.keys()),
        "geometry_mismatches": invalid, "local_splits": splits,
        "paired_ids_without_training_or_validation_membership": sorted(set(ids) - set().union(*(splits[s] for s in ("train", "val", "stage2_train", "stage2_val")))),
        "cases": [],
    }
    filename = "dataset_validation_yx.json" if args.training_orientation else "dataset_validation.json"
    path = args.report or ROOT / "reports" / filename
    stage2 = args.stage2_checkpoint or ROOT / "weights" / "unet_lesion_stage2_best.pth"
    report["stage2_checkpoint"] = str(stage2.resolve())
    def save():
        path.write_text(json.dumps(report, indent=2) + "\n")
    if path.exists():
        previous = json.loads(path.read_text())
        if previous["slice_orientation"] != report["slice_orientation"]:
            parser.error("Existing report has a different orientation")
        if previous.get("stage2_checkpoint", str(ROOT / "weights" / "unet_lesion_stage2_best.pth")) != report["stage2_checkpoint"]:
            parser.error("Existing report has a different Stage 2 checkpoint")
        report["cases"] = previous["cases"]
    save()
    device = torch.device(args.device)
    models = load_models(
        str(ROOT / "weights" / "unet_liver_stage1_best.pth"),
        str(stage2),
        str(ROOT / "weights" / "lesion_classifier_best.pth"),
        device,
    )
    eligible = set(splits["val"]) & set(splits["stage2_val"]) & (set(ids) - set(invalid))
    if args.case is not None and not set(args.case).issubset(eligible):
        parser.error("--case must be an aligned case in both validation splits")
    selected = (args.case if args.case is not None
                else sorted(eligible, key=lambda i: ct[i].stat().st_size)[:2])
    if args.remaining:
        completed = {case["id"] for case in report["cases"]}
        selected = sorted(eligible - completed, key=lambda i: ct[i].stat().st_size)
    for i in selected:
        print(f"Evaluating volume {i}", flush=True)
        volume = load_nifti_volume(str(ct[i]))
        native = np.asarray(nib.load(masks[i]).dataobj).transpose(2, 0, 1)
        if args.training_orientation:
            volume = volume.swapaxes(1, 2)
            native = native.swapaxes(1, 2)
        reference = np.stack([cv2.resize(s.astype(np.uint8), (256, 256), interpolation=cv2.INTER_NEAREST)
                              for s in native])
        liver, lesion = reference > 0, reference == 2
        del native, reference
        result = run_volume_inference_service(volume, *models, device, batch_size=2)
        liver_pred, lesion_pred = (result[k].astype(bool) for k in ("liver_mask_volume", "lesion_mask_volume"))
        flagged = np.zeros(len(volume), dtype=bool)
        flagged[result["suspicious_slices"]] = True
        slices = lesion.any(axis=(1, 2))
        row = {"id": i, "slices": len(volume), "device": str(device), "torch_version": torch.__version__, "liver": score(liver_pred, liver),
               "lesion": score(lesion_pred, lesion),
               "reference_lesion_voxels_inside_predicted_liver": int((lesion & liver_pred).sum()),
               "lesion_on_classifier_flagged_slices": score(lesion_pred & flagged[:, None, None], lesion)}
        if slices.any():
            # Substitute only the annotated liver on lesion-bearing slices to isolate the cascade.
            oracle = torch.from_numpy(liver[slices, None].astype(np.float32)) * 20 - 10
            batches = iter(oracle.split(2))
            isolated = run_volume_inference_service(volume[slices], lambda _: next(batches),
                                                    *models[1:], device, batch_size=2)
            oracle_pred = isolated["lesion_mask_volume"].astype(bool)
            row["oracle_liver_overlapping_lesion_voxels"] = int((oracle_pred & lesion[slices]).sum())
        report["cases"] = [case for case in report["cases"] if case["id"] != i] + [row]
        save()
        print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
