"""Run a small, seeded Stage 2 adaptation on previously scored WAW-TACE cases."""
import argparse
import gzip
import json
import shutil
from tempfile import TemporaryDirectory
from pathlib import Path

import numpy as np
import torch

from train_stage2_colab_tpu import AttentionUNet, ROOT, SEED, build_cache, DiceFocalLoss

WORK = ROOT / "reports/stage2_context"
COHORT = ROOT / "data/external_validation/waw_tace_part1"
SIZE_ML = 1
BRIGHT_HU = 30


def load_model(name, device):
    model = AttentionUNet(in_channels=1, out_channels=1)
    model.load_state_dict(torch.load(ROOT / "weights" / name, map_location="cpu", weights_only=True))
    return model.to(device).eval()


@torch.no_grad()
def select_tiles(path, model, device, rng, focused):
    with np.load(path) as sample:
        images, masks = sample["images"], sample["targets"]
    areas = masks.sum(axis=(1, 2))
    positives = np.flatnonzero(areas > 0)
    negatives = np.flatnonzero(areas == 0)
    selected = []
    if positives.size:
        probabilities = 1 / np.sqrt(areas[positives])
        probabilities /= probabilities.sum()
        selected.extend(rng.choice(positives, min(24 if focused else 12, positives.size),
                                   replace=False, p=probabilities))
    if negatives.size:
        options = rng.choice(negatives, min(64, negatives.size), replace=False)
        ranks = []
        for batch in np.array_split(options, (options.size + 3) // 4):
            x = torch.from_numpy(images[batch, None].astype(np.float32)).to(device)
            ranks.extend(model(x).sigmoid().flatten(1).amax(dim=1).cpu().tolist())
        selected.extend(options[np.argsort(ranks)[-min(12, options.size):]])
    return images[selected], masks[selected], selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--healthy-training-dir", type=Path,
                        help="Additional development cohort with verified empty lesion masks")
    args = parser.parse_args()
    torch.manual_seed(SEED)
    torch.set_num_threads(2)
    rng = np.random.default_rng(SEED)
    device = torch.device("cuda")
    liver = load_model("unet_liver_stage1_best.pth", device)
    model = load_model("stage2_tpu_candidate.pth", device)
    report = json.loads((WORK / "external_waw_tace_part1_stage2_tpu_candidate_full_scans.json").read_text())
    focused = {int(case) for case, row in report.items() if any(
        lesion["volume_ml"] < SIZE_ML or (lesion["contrast_windowed_hu"] or 0) >= BRIGHT_HU
        for lesion in row["lesions"])}
    others = sorted(set(map(int, report)) - focused)
    controls = set(rng.choice(others, 13, replace=False).tolist())
    cases = sorted(focused | controls)
    cache = WORK / "waw_part1_adaptation_tiles"
    cache.mkdir(exist_ok=True)
    volumes = {i: COHORT / f"volume-{i}.nii.gz" for i in cases}
    masks = {i: COHORT / f"segmentation-{i}.nii.gz" for i in cases}
    images, targets, manifest = [], [], {}
    if args.healthy_training_dir:
        donor_cache = cache / args.healthy_training_dir.name
        donor_cache.mkdir(exist_ok=True)
        donors = sorted(args.healthy_training_dir.glob("volume-*.nii.gz"))
        if not donors:
            parser.error("No donor scans found")
        import nibabel as nib
        for scan in donors:
            case = int(scan.name.split("-")[1].split(".")[0])
            mask = scan.with_name(f"segmentation-{case}.nii.gz")
            if np.any(np.asarray(nib.load(mask).dataobj)):
                raise ValueError(f"Nonempty donor reference: {mask}")
            with TemporaryDirectory() as directory:
                paths = []
                for source in (scan, mask):
                    dest = Path(directory) / source.stem
                    with gzip.open(source, "rb") as stream, dest.open("wb") as out:
                        shutil.copyfileobj(stream, out)
                    paths.append(dest)
                path = build_cache(case, {case: paths[0]}, {case: paths[1]}, liver, device,
                                   torch.cuda.synchronize, donor_cache, lesion_label=1)
            if path is None:
                raise ValueError(f"No usable tiles for donor {case}")
            x, y, indices = select_tiles(path, model, device, rng, False)
            images.append(x)
            targets.append(y)
            manifest[f"donor-{case}"] = [int(i) for i in indices]
            print(f"Prepared donor {case}", flush=True)
    for case in cases:
        # Materialize as uncompressed local NIfTI to avoid repeated gzip seeks.
        with TemporaryDirectory() as directory:
            files = []
            for entries in (volumes, masks):
                path = Path(directory) / entries[case].stem
                with gzip.open(entries[case], "rb") as source, path.open("wb") as destination:
                    shutil.copyfileobj(source, destination)
                files.append(path)
            path = build_cache(case, {case: files[0]}, {case: files[1]}, liver, device,
                               torch.cuda.synchronize, cache, lesion_label=1)
        if path is None:
            raise ValueError(f"No usable tiles for case {case}")
        x, y, indices = select_tiles(path, model, device, rng, case in focused)
        images.append(x)
        targets.append(y)
        manifest[str(case)] = [int(i) for i in indices]
        print(f"Case {case}: picked {len(y)} tiles", flush=True)
    del liver
    images, targets = np.concatenate(images), np.concatenate(targets)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-5)
    loss_fn = DiceFocalLoss()
    model.eval()  # Keep the original batch-normalization statistics.
    for batch_no, batch in enumerate(np.array_split(rng.permutation(len(images)),
                                                    (len(images) + 3) // 4), 1):
        x = torch.from_numpy(images[batch, None].astype(np.float32)).to(device)
        y = torch.from_numpy(targets[batch, None].astype(np.float32)).to(device)
        optimizer.zero_grad(set_to_none=True)
        loss = loss_fn(model(x), y)
        if not torch.isfinite(loss):
            raise RuntimeError("Non-finite adaptation loss")
        loss.backward()
        optimizer.step()
        if batch_no % 25 == 0:
            print(f"Adaptation batch {batch_no}", flush=True)
    name = "stage2_waw_donor" if args.healthy_training_dir else "stage2_waw_adapted"
    output = WORK / (name + ".pth")
    torch.save(model.cpu().state_dict(), output)
    manifest_name = "stage2_waw_donor_manifest.json" if args.healthy_training_dir else "stage2_waw_adaptation_manifest.json"
    (WORK / manifest_name).write_text(json.dumps({
        "focused_cases": sorted(focused), "sampled_cases": sorted(controls),
        "selected_tile_indices": manifest, "epochs": 1, "learning_rate": 1e-5,
    }, indent=2))
    print(f"Saved {output}", flush=True)


if __name__ == "__main__":
    main()
