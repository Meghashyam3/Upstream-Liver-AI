"""Compare the downloaded continuation with the completed baseline."""
import json
import shutil
import tempfile
from contextlib import ExitStack
from pathlib import Path
from zipfile import ZipFile

import nibabel as nib
import nnunetv2.training.nnUNetTrainer as trainer_package
import numpy as np

from predict_volume import predict
from score_fold import measure


def main():
    root = Path(__file__).resolve().parents[2]
    reports = root / "reports/nnunet_liver"
    output = reports / "epoch6_validation"
    output.mkdir(exist_ok=True)
    package = Path(next(iter(trainer_package.__path__)))
    for name in ("lesion_sampling.py", "nnUNetTrainerLesionBalanced.py"):
        shutil.copyfile(Path(__file__).with_name(name), package / name)
    keys = json.loads((reports / "splits_final.json").read_text())[0]["val"]
    keys.sort(key=lambda key: (int(key.rsplit("_", 1)[1]) != 25, key))
    baseline = next((reports / "fold0_completed").rglob("validation"))
    report = output / "comparison.json"
    rows = json.loads(report.read_text()) if report.exists() else {}
    with ExitStack() as stack:
        archives = [stack.enter_context(ZipFile(root / f"30GB_Dataset_Part{i}.zip")) for i in (1, 2)]
        members = {Path(name).name: (archive, name) for archive in archives for name in archive.namelist()}
        bundle = stack.enter_context(ZipFile(Path.home() / "Downloads/results.zip"))
        run = json.loads(bundle.read("lesion_sampling_pilot/pilot_report.json"))
        assert run["completed_epochs"] == 6 and run["status"] == "passed"
        model = output / "model"
        (model / "fold_0").mkdir(parents=True, exist_ok=True)
        for relative in ("dataset.json", "plans.json", "fold_0/checkpoint_latest.pth"):
            member = "lesion_sampling_pilot/results/Dataset501_LiTSLiver/nnUNetTrainerLesionBalanced__nnUNetPlans__3d_fullres/" + relative
            with bundle.open(member) as source, (model / relative).open("wb") as target:
                shutil.copyfileobj(source, target)
        for key in keys:
            if key in rows:
                continue
            index = int(key.rsplit("_", 1)[1])
            with tempfile.TemporaryDirectory(dir=output) as scratch:
                paths = []
                for prefix in ("volume", "segmentation"):
                    name = f"{prefix}-{index}.nii"
                    archive, member = members[name]
                    path = Path(scratch) / name
                    with archive.open(member) as source, path.open("wb") as target:
                        shutil.copyfileobj(source, target)
                    paths.append(path)
                prediction = output / (key + ".nii.gz")
                if not prediction.exists():
                    print("Predicting", key, flush=True)
                    predict(model, paths[0], prediction, 0, "cuda", "checkpoint_latest.pth")
                truth = nib.load(paths[1])
                mask = np.asanyarray(truth.dataobj) == 2
                voxel_ml = abs(np.linalg.det(truth.affine[:3, :3])) / 1000
                rows[key] = {}
                for name, path in (("baseline", baseline / prediction.name), ("epoch6", prediction)):
                    image = nib.load(path)
                    if image.shape != truth.shape or not np.allclose(image.affine, truth.affine, atol=1e-4, rtol=0):
                        raise ValueError(f"Grid mismatch for {key}: {name}")
                    rows[key][name] = measure(mask, np.asanyarray(image.dataobj) == 2, voxel_ml)
                pending = report.with_suffix(".tmp")
                pending.write_text(json.dumps(rows, indent=2))
                pending.replace(report)
                print(key, rows[key], flush=True)


if __name__ == "__main__":
    main()
