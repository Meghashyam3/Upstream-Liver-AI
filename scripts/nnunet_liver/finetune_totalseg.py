"""Small, paired LiTS fine-tuning pilot for the released CT lesion model."""
import argparse
import hashlib
import json
import shutil
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

import nibabel as nib
import numpy as np
import torch
import torch.nn.functional as F
from scipy.ndimage import label, find_objects
from nnunetv2.inference.predict_from_raw_data import nnUNetPredictor
from nnunetv2.preprocessing.preprocessors.default_preprocessor import DefaultPreprocessor

from score_fold import measure

WEIGHTS_NAME = "Dataset591_ct_liver_lesions_842subj.zip"
WEIGHTS_URL = "https://github.com/wasserth/TotalSegmentator/releases/download/v2.5.0-weights/" + WEIGHTS_NAME
WEIGHTS_SHA256 = "b3bdd53de65dc64a46264edfdeb491b18e8f95973a691eeccfa530d1da1678a0"


def verified_weights(inputs, cache):
    matches = list(inputs.rglob(WEIGHTS_NAME))
    if len(matches) > 1:
        raise ValueError(f"Found multiple copies of {WEIGHTS_NAME}")
    weights = matches[0] if matches else cache / WEIGHTS_NAME
    if not matches and not weights.is_file():
        print("Weights ZIP not mounted; downloading the official GitHub release", flush=True)
        pending = weights.with_suffix(".partial")
        with urlopen(WEIGHTS_URL, timeout=120) as source, pending.open("wb") as target:
            shutil.copyfileobj(source, target, 4 << 20)
        with pending.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != WEIGHTS_SHA256:
                raise ValueError("Downloaded weights ZIP failed checksum verification")
        pending.replace(weights)
    with weights.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != WEIGHTS_SHA256:
            raise ValueError("Expected the verified official CT lesion weights")
    return weights


def crop(array, center, size):
    start = np.asarray(center) - size // 2
    end = start + size
    lower, upper = np.maximum(start, 0), np.minimum(end, array.shape[-3:])
    patch = array[..., *(slice(a, b) for a, b in zip(lower, upper))]
    return np.pad(patch, [(0, 0)] * (array.ndim - 3) + list(zip(lower - start, end - upper)))


def training_centers(seg, spacing, rng):
    tumor = seg == 2
    regions, _ = label(tumor)
    boxes = find_objects(regions)
    small = []
    other = []
    for index, box in enumerate(boxes, 1):
        locations = np.argwhere(regions[box] == index)
        if len(locations) <= 2:
            continue
        center = locations[rng.integers(len(locations))] + [axis.start for axis in box]
        (small if len(locations) * np.prod(spacing) < 1000 else other).append(center)
    # Keep tumor-free liver in the training mix to penalize false alarms.
    liver = np.argwhere(seg[::4, ::4, ::4] == 1) * 4
    rng.shuffle(small)
    rng.shuffle(other)
    negatives = [liver[i] for i in rng.choice(len(liver), min(3, len(liver)), replace=False)]
    return small[:4] + other[:2] + negatives


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("/kaggle/input"))
    parser.add_argument("--output", type=Path, default=Path("/kaggle/working/totalseg_finetune"))
    parser.add_argument("--train-cases", type=int, default=12)
    parser.add_argument("--passes", type=int, default=1)
    args = parser.parse_args()
    if args.passes < 1 or args.train_cases < 1:
        parser.error("Training passes and case count must be positive")
    torch.manual_seed(2026)
    torch.set_num_threads(2)
    rng = np.random.default_rng(2026)
    if not torch.cuda.is_available():
        raise RuntimeError("Enable a GPU for the pilot")
    weights = verified_weights(args.input, Path(__file__).parent)
    args.output.mkdir(parents=True)
    model = args.output / "model"
    (model / "fold_0").mkdir(parents=True)
    prefix = "Dataset591_ct_liver_lesions_842subj/nnUNetTrainer__nnUNetPlans__3d_fullres_high/"
    with ZipFile(weights) as bundle:
        for name in ("dataset.json", "plans.json", "fold_0/checkpoint_final.pth"):
            with bundle.open(prefix + name) as source, (model / name).open("wb") as target:
                shutil.copyfileobj(source, target)
    split = json.loads(Path(__file__).with_name("splits_final.json").read_text())[0]
    audit = {row["id"]: row for row in json.loads(Path(__file__).with_name("audit.json").read_text())}
    train = rng.permutation(split["train"]).tolist()[:args.train_cases]
    validation = ["LITS_025", "LITS_016", "LITS_109"]
    if not set(validation) <= set(split["val"]) or set(train) & set(validation):
        raise ValueError("Patient split mismatch")
    files = {}
    for prefix in ("volume", "segmentation"):
        for path in args.input.rglob(prefix + "-*.nii"):
            files.setdefault(path.name, []).append(path)

    def pair(key):
        index = int(key.rsplit("_", 1)[1])
        paths = []
        for prefix in ("volume", "segmentation"):
            path, = files[f"{prefix}-{index}.nii"]
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != audit[index][prefix + "_sha256"]:
                    raise ValueError(f"Scan or reference differs from the audit for {key}")
            paths.append(path)
        return paths

    predictor = nnUNetPredictor(device=torch.device("cuda"), perform_everything_on_device=True, allow_tqdm=False)
    predictor.initialize_from_trained_model_folder(str(model), use_folds=(0,))
    network = predictor.network.cuda()
    network.load_state_dict(predictor.list_of_parameters[0])
    reader = predictor.plans_manager.image_reader_writer_class()
    config = predictor.configuration_manager
    preprocessor = DefaultPreprocessor(verbose=False)
    patch_size = np.asarray(config.patch_size)
    report = {"train_cases": train, "validation_cases": validation, "steps": 0, "cases": {},
              "scope": "Exploratory paired pilot; public checkpoint training overlap unverified"}

    def save_report():
        pending = args.output / "comparison.tmp"
        pending.write_text(json.dumps(report, indent=2, allow_nan=False))
        pending.replace(args.output / "comparison.json")

    def evaluate(stage):
        destination = args.output / stage
        destination.mkdir()
        for key in validation:
            ct, ref = pair(key)
            image, props = reader.read_images((str(ct),))
            prediction = predictor.predict_single_npy_array(image, props, None, None, False)
            path = destination / (key + ".nii.gz")
            reader.write_seg(prediction, str(path), props)
            del image, prediction
            truth, pred = nib.load(ref), nib.load(path)
            if pred.shape != truth.shape or not np.allclose(pred.affine, truth.affine, atol=1e-4, rtol=0):
                raise ValueError(f"Prediction grid mismatch for {key}")
            voxel_ml = abs(np.linalg.det(truth.affine[:3, :3])) / 1000
            metrics = measure(np.asanyarray(truth.dataobj) == 2, np.asanyarray(pred.dataobj) == 1, voxel_ml)
            report["cases"].setdefault(key, {})[stage] = metrics
            save_report()
            print(key, stage, metrics, flush=True)

    evaluate("pretrained")
    network.load_state_dict(predictor.list_of_parameters[0])
    network.train()
    optimizer = torch.optim.AdamW(network.parameters(), lr=1e-5)
    scaler = torch.amp.GradScaler("cuda")
    for _ in range(args.passes):
        for key in rng.permutation(train):
            ct, ref = pair(key)
            data, seg, _ = preprocessor.run_case(
                [str(ct)], str(ref), predictor.plans_manager, config, predictor.dataset_json)
            centers = training_centers(seg[0], config.spacing, rng)
            rng.shuffle(centers)
            for center in centers:
                x = torch.from_numpy(crop(data, center, patch_size)[None]).float().cuda()
                y = torch.from_numpy((crop(seg[0], center, patch_size) == 2)[None]).long().cuda()
                optimizer.zero_grad(set_to_none=True)
                with torch.autocast("cuda"):
                    logits = network(x)
                    prob = logits.float().softmax(1)[:, 1]
                    y_float = y.float()
                    dice = (2 * (prob * y_float).sum() + 1) / (prob.sum() + y_float.sum() + 1)
                    loss = F.cross_entropy(logits, y) + 1 - dice
                if not torch.isfinite(loss):
                    raise FloatingPointError(f"Non-finite loss on {key}")
                scaler.scale(loss).backward()
                scaler.step(optimizer)
                scaler.update()
                report["steps"] += 1
            print(key, "optimizer steps so far", report["steps"], flush=True)
            del data, seg
    if report["steps"] == 0:
        raise RuntimeError("No training patches were produced")
    network.eval()
    predictor.list_of_parameters = [{key: value.detach().cpu() for key, value in network.state_dict().items()}]
    # Write an inference-compatible copy with the released model's metadata.
    checkpoint_path = model / "fold_0" / "checkpoint_final.pth"
    original = torch.load(checkpoint_path, map_location="cpu", weights_only=False)
    torch.save({key: original[key] for key in ("trainer_name", "init_args", "inference_allowed_mirroring_axes")}
               | {"network_weights": predictor.list_of_parameters[0]}, checkpoint_path.with_name("checkpoint_finetuned.pth"))
    save_report()
    evaluate("finetuned")
    report["summary"] = {
        stage: {metric: sum(row[stage][metric] for row in report["cases"].values())
                for metric in ("small_regions", "small_regions_with_overlap", "false_positives")}
        for stage in ("pretrained", "finetuned")
    }
    for totals in report["summary"].values():
        totals["false_positives_per_scan"] = totals["false_positives"] / len(validation)
    before, after = (report["summary"][stage] for stage in ("pretrained", "finetuned"))
    report["pilot_target_met"] = (after["small_regions_with_overlap"] > before["small_regions_with_overlap"]
                                  and after["false_positives"] <= before["false_positives"])
    save_report()
    print(json.dumps(report["summary"], indent=2), flush=True)


if __name__ == "__main__":
    main()
