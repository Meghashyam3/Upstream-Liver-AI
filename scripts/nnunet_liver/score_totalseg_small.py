"""Exploratory comparison on three LiTS validation scans with small lesions."""
import json
import shutil
import tempfile
from contextlib import ExitStack
from pathlib import Path
from zipfile import ZipFile

import nibabel as nib
import numpy as np
import torch
from nnunetv2.imageio.nibabel_reader_writer import NibabelIOWithReorient
from nnunetv2.inference.predict_from_raw_data import nnUNetPredictor

from score_fold import measure


def main():
    root = Path(__file__).resolve().parents[2]
    reports = root / "reports/nnunet_liver"
    model = next((reports / "totalseg_smoke").rglob("plans.json")).parent
    baseline = next((reports / "fold0_completed").rglob("validation"))
    output = reports / "totalseg_small"
    output.mkdir(exist_ok=True)
    torch.set_num_threads(2)
    reader = NibabelIOWithReorient()
    predictor = nnUNetPredictor(device=torch.device("cuda"), perform_everything_on_device=True, allow_tqdm=False)
    predictor.initialize_from_trained_model_folder(str(model), use_folds=(0,))
    report = output / "comparison.json"
    rows = json.loads(report.read_text()) if report.exists() else {}
    with ExitStack() as stack:
        archives = [stack.enter_context(ZipFile(root / f"30GB_Dataset_Part{i}.zip")) for i in (1, 2)]
        members = {Path(name).name: (archive, name) for archive in archives for name in archive.namelist()}
        for index in (25, 16, 109):
            key = f"LITS_{index:03d}"
            if key in rows:
                continue
            print(f"Scoring {key}", flush=True)
            with tempfile.TemporaryDirectory(dir=output) as scratch:
                paths = []
                for prefix in ("volume", "segmentation"):
                    name = f"{prefix}-{index}.nii"
                    archive, member = members[name]
                    path = Path(scratch) / name
                    with archive.open(member) as source, path.open("wb") as target:
                        shutil.copyfileobj(source, target)
                    paths.append(path)
                prediction = output / f"{key}.nii.gz"
                image, props = reader.read_images((str(paths[0]),))
                labels = predictor.predict_single_npy_array(image, props, None, None, False)
                reader.write_seg(labels, str(prediction), props)
                del image, labels
                truth = nib.load(paths[1])
                mask = np.asanyarray(truth.dataobj) == 2
                voxel_ml = abs(np.linalg.det(truth.affine[:3, :3])) / 1000
                scores = {}
                for name, path, tumor_label in (
                    ("totalsegmentator", prediction, 1),
                    ("original_fold0", baseline / prediction.name, 2),
                ):
                    candidate = nib.load(path)
                    if candidate.shape != truth.shape or not np.allclose(candidate.affine, truth.affine, atol=1e-4, rtol=0):
                        raise ValueError(f"Grid mismatch for {key}: {name}")
                    scores[name] = measure(mask, np.asanyarray(candidate.dataobj) == tumor_label, voxel_ml)
                rows[key] = scores
                pending = report.with_suffix(".tmp")
                pending.write_text(json.dumps(rows, indent=2))
                pending.replace(report)
                print(key, scores, flush=True)


if __name__ == "__main__":
    main()
