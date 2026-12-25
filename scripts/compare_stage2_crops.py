"""Compare saved Stage 2 crops with annotated-liver crops for LiTS validation case 45."""
import json

import cv2
import nibabel as nib
import numpy as np
import torch

from trace_lesion_validation import ROOT, score
from inference import get_largest_connected_component, load_models, ROI_PADDING
from medical_io import load_nifti_volume


def main():
    torch.set_num_threads(2)
    dataset = ROOT / "30gb_dataset"
    volume = load_nifti_volume(str(next(dataset.rglob("volume-45.nii")))).swapaxes(1, 2)
    mask = np.asarray(nib.load(next(dataset.rglob("segmentation-45.nii"))).dataobj).transpose(2, 1, 0)
    reference = np.stack([cv2.resize(s.astype(np.uint8), (256, 256), interpolation=cv2.INTER_NEAREST)
                          for s in mask])
    weights = ROOT / "weights"
    _, model, _ = load_models(*(str(weights / (name + ".pth")) for name in (
        "unet_liver_stage1_best", "unet_lesion_stage2_best", "lesion_classifier_best")), torch.device("cpu"))
    saved = ROOT / "data" / "processed" / "stage2_val"
    metadata = json.loads((saved / "Validation_metadata.json").read_text())
    rows = []
    for i in np.flatnonzero((reference == 2).any(axis=(1, 2))):
        label = reference[i]
        name = f"vol_045_slice_{i:03d}"
        entry = metadata.get(name)
        liver = get_largest_connected_component(label > 0)
        ys, xs = np.where(liver)
        y, x = max(0, ys.min() - ROI_PADDING), max(0, xs.min() - ROI_PADDING)
        h = min(256, ys.max() + ROI_PADDING) - y
        w = min(256, xs.max() + ROI_PADDING) - x
        ct = cv2.resize(volume[i], (256, 256), interpolation=cv2.INTER_AREA)
        reconstructed = dict(original_y_min=y, original_x_min=x, crop_h=h, crop_w=w,
                             pad_offset_y=(256-h)//2, pad_offset_x=(256-w)//2)
        row = {"slice": int(i)}
        for kind, geometry in (("saved", entry), ("reconstructed", reconstructed)):
            if geometry is None:
                row[kind] = None
                continue
            y, x, h, w, oy, ox = (geometry[k] for k in
                                 ("original_y_min", "original_x_min", "crop_h", "crop_w",
                                  "pad_offset_y", "pad_offset_x"))
            crop = np.zeros((256, 256), dtype=np.float32)
            crop[oy:oy+h, ox:ox+w] = (ct*liver)[y:y+h, x:x+w]
            if kind == "saved":
                crop = np.load(saved / f"{name}_stage2_ct.npy")
            with torch.inference_mode():
                logits = model(torch.from_numpy(crop)[None, None]).squeeze().numpy()
            prediction = np.zeros((256, 256), dtype=bool)
            prediction[y:y+h, x:x+w] = logits[oy:oy+h, ox:ox+w] > 0
            target = label == 2
            row[kind] = {
                **score(prediction, target),
                "reference_voxels_in_crop": int(target[y:y+h, x:x+w].sum()),
            }
            if kind == "saved":
                prepared = np.load(saved / f"{name}_stage2_mask.npy") > 0
                row[kind]["saved_target_matches_native_crop"] = bool(np.array_equal(
                    prepared[oy:oy+h, ox:ox+w], target[y:y+h, x:x+w]))
        rows.append(row)
    path = ROOT / "reports" / "stage2_crop_comparison.json"
    path.write_text(json.dumps({"case": 45, "slices": rows}, indent=2) + "\n")
    for kind in ("saved", "reconstructed"):
        records = [row[kind] for row in rows if row[kind] is not None]
        print(kind, len(records), "slices", sum(r["overlapping_voxels"] for r in records),
              "overlapping lesion voxels", sum(r["reference_voxels_in_crop"] for r in records),
              "reference voxels in crops")


if __name__ == "__main__":
    main()
