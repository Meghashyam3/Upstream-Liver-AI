"""Screen native Stage 2 component filters on the eight development scans."""
from itertools import product
import json
from tempfile import TemporaryDirectory

import cv2
import nibabel as nib
import numpy as np
import torch
from scipy.ndimage import find_objects, label

from evaluate_stage2_native_tiles import (
    CASES, OUTPUT, ROOT, WEIGHTS, load_models, load_nifti_volume,
    archived_files, local_file, native_counts, native_predictions, persistent, run_volume_inference_service,
)


def component_features(scores):
    ids, count = label(scores > 0.5)
    features = np.zeros((count + 1, 3))
    for i, box in enumerate(find_objects(ids), 1):
        region = ids[box] == i
        values = scores[box][region]
        features[i] = (
            box[0].stop - box[0].start,
            values.max(),
            np.count_nonzero(values >= 0.9),
        )
    return ids, features


def main():
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    torch.set_num_threads(2)
    paths = [str(WEIGHTS / name) for name in (
        "unet_liver_stage1_best.pth", "unet_lesion_stage2_best.pth", "lesion_classifier_best.pth")]
    liver, model, classifier = load_models(*paths, device)
    settings = list(product((2, 3, 4), (0.99, 0.995), (0, 12, 32)))
    results = {}
    volumes, masks = {}, {}
    archive = ROOT / "30GB_Dataset_Part1.zip"
    archived_files([archive], "volume", volumes)
    archived_files([archive], "segmentation", masks)
    for case in CASES:
        with TemporaryDirectory(prefix="lits-sweep-") as directory:
            ct = local_file(volumes[case], directory)
            mask = nib.load(local_file(masks[case], directory))
            header = nib.load(ct)
            if header.shape != mask.shape or not np.allclose(header.affine, mask.affine):
                raise ValueError(f"Geometry mismatch for case {case}")
            scan = load_nifti_volume(str(ct))
            truth = np.moveaxis(np.asarray(mask.dataobj) == 2, -1, 0)
        result = run_volume_inference_service(scan, liver, model, classifier, device,
                                              batch_size=2, transpose_slices=True)
        scores = native_predictions(scan, result["liver_mask_volume"], model, device)
        baseline = np.stack([cv2.resize(m, scan.shape[1:][::-1], interpolation=cv2.INTER_NEAREST) > 0
                             for m in result["lesion_mask_volume"]])
        ids, features = component_features(scores)
        del scores, scan, result
        reference, count = label(truth)
        rows = {}
        persistent_base = persistent(baseline)
        for name, prediction in (("baseline", baseline), ("persistence_only", persistent_base)):
            rows[name] = measure(prediction, truth, reference, count)
        del baseline
        for slices, peak, strong in settings:
            keep = (features[:, 0] >= slices) & (features[:, 1] >= peak) & (features[:, 2] >= strong)
            prediction = persistent_base | keep[ids]
            rows[f"{slices}/{peak}/{strong}"] = measure(prediction, truth, reference, count)
        results[case] = rows
        print(f"Scored development scan {case}", flush=True)
        del ids, reference, truth, persistent_base, prediction
    path = OUTPUT / "development_filter_sweep.json"
    path.write_text(json.dumps(results, indent=2) + "\n")


def measure(prediction, truth, reference, count):
    counts = native_counts(prediction, reference, count)
    overlap = int((prediction & truth).sum())
    total = int(prediction.sum() + truth.sum())
    return dict(**counts, overlap=overlap, truth=int(truth.sum()),
                dice=2 * overlap / total if total else None)


if __name__ == "__main__":
    main()

