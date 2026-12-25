"""Fine-tune the Stage 2 Attention U-Net on a TPU or CUDA device."""
import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import nibabel as nib
import numpy as np
import torch
from scipy.ndimage import label

from lits_zip import archived_files, local_file

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from models.unet import AttentionUNet
from train_stage2 import DiceFocalLoss

VAL_IDS = {5, 6, 7, 8, 9, 45, 46, 47}
SEED = 2026


def starts(coordinates, limit):
    low = max(0, int(coordinates.min()) - 20)
    high = min(limit, int(coordinates.max()) + 21)
    if high - low <= 256:
        return [int(np.clip((high + low - 256) // 2, 0, limit - 256))]
    return np.linspace(low, high - 256, 1 + int(np.ceil((high - low - 256) / 192))).round().astype(int)


def build_cache(case, volumes, masks, liver, device, sync, cache, *, lesion_label=2):
    path = cache / f"{case}.npz"
    if path.exists():
        return path
    with TemporaryDirectory() as directory:
        ct = nib.load(local_file(volumes[case], directory))
        mask = nib.load(local_file(masks[case], directory))
        if ct.shape != mask.shape or not np.allclose(ct.affine, mask.affine):
            print(f"Skipping {case}: mismatched CT and mask geometry", flush=True)
            return None
        images, targets = [], []
        for z in range(ct.shape[2]):
            image = np.clip((np.asarray(ct.dataobj[:, :, z], dtype=np.float32).T + 100) / 300, 0, 1)
            target = np.asarray(mask.dataobj[:, :, z]).T == lesion_label
            if not target.any() and case not in VAL_IDS and z % 4:
                continue
            reduced = cv2.resize(image, (256, 256), interpolation=cv2.INTER_AREA)
            with torch.no_grad():
                prediction = liver(torch.from_numpy(reduced[None, None]).to(device))
                sync()
                foreground = prediction[0, 0].cpu().numpy() > 0
            components, count = label(foreground, structure=np.ones((3, 3)))
            if not count:
                continue
            largest = np.bincount(components.ravel())[1:].argmax() + 1
            support = cv2.resize(np.uint8(components == largest), image.shape[::-1],
                                 interpolation=cv2.INTER_NEAREST)
            ys, xs = support.nonzero()
            for y in starts(ys, image.shape[0]):
                for x in starts(xs, image.shape[1]):
                    region = np.s_[y:y+256, x:x+256]
                    images.append((image[region] * support[region]).astype(np.float16))
                    targets.append(target[region])
        del ct, mask
    if not images:
        return None
    pending = path.with_suffix(".pending")
    with pending.open("wb") as output:
        np.savez_compressed(output, images=np.stack(images), targets=np.stack(targets))
    pending.replace(path)
    return path


def batches(paths, epoch, size, training):
    rng = np.random.default_rng(SEED + epoch)
    for path in rng.permutation(paths):
        with np.load(path) as file:
            images, targets = file["images"], file["targets"]
        indices = rng.permutation(len(images))
        if training:
            positive = targets.any(axis=(1, 2))
            indices = rng.permutation(np.concatenate([indices, np.flatnonzero(positive)]))
        for start in range(0, len(indices), size):
            ids = indices[start:start+size]
            valid = len(ids)
            if valid < size:
                ids = np.pad(ids, (0, size-valid), mode="edge")
            yield torch.from_numpy(images[ids, None].astype(np.float32)), torch.from_numpy(
                targets[ids, None].astype(np.float32)), valid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, action="append", default=[])
    parser.add_argument("--data-root", type=Path, action="append", default=[])
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--device", choices=("tpu", "cuda"), default="tpu")
    parser.add_argument("--hours", type=float, help="Save and exit after this many hours of training")
    parser.add_argument("--run-dir", type=Path, required=True, help="Persistent checkpoint directory")
    parser.add_argument("--epochs", type=int, default=12)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--save-every", type=int, default=100)
    args = parser.parse_args()
    if min(args.epochs, args.batch_size, args.save_every) < 1:
        parser.error("epochs, batch size and save interval must be positive")
    if not args.archive and not args.data_root:
        parser.error("Provide --archive or --data-root")
    if args.hours is not None and args.hours <= 0:
        parser.error("--hours must be positive")
    deadline = time.monotonic() + args.hours * 3600 if args.hours else float("inf")
    if args.device == "tpu":
        os.environ["PJRT_DEVICE"] = "TPU"
        import torch_xla
        import torch_xla.core.xla_model as xm

        device = torch_xla.device()
        sync = torch_xla.sync
        save_checkpoint = xm.save
    else:
        if not torch.cuda.is_available():
            raise RuntimeError("Enable a GPU accelerator in Kaggle")
        device = torch.device("cuda:0")
        sync = torch.cuda.synchronize
        save_checkpoint = torch.save
    torch.manual_seed(SEED)
    args.run_dir.mkdir(parents=True, exist_ok=True)

    def save(value, path):
        pending = path.with_suffix(".pending")
        save_checkpoint(value, str(pending))
        pending.replace(path)

    weights = ROOT / "weights"
    liver_path = weights / "unet_liver_stage1_best.pth"
    initial_path = weights / "unet_lesion_stage2_best.pth"
    config = dict(batch_size=args.batch_size, validation=sorted(VAL_IDS),
                  archives=[[p.name, p.stat().st_size] for p in args.archive],
                  **({"data_roots": [str(p) for p in args.data_root]} if args.data_root else {}),
                  weights=[hashlib.sha256(p.read_bytes()).hexdigest() for p in (liver_path, initial_path)],
                  recipe=1)
    manifest = args.run_dir / "run.json"
    if manifest.exists() and json.loads(manifest.read_text()) != config:
        parser.error("Run settings changed. Use the original settings or a new run directory.")
    manifest.write_text(json.dumps(config, indent=2))
    cache = args.cache_dir or args.run_dir / "tile_cache"
    if args.cache_dir:
        cache = cache / hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:16]
    cache.mkdir(parents=True, exist_ok=True)
    liver = AttentionUNet(in_channels=1, out_channels=1)
    liver.load_state_dict(torch.load(liver_path, map_location="cpu", weights_only=True))
    liver.to(device).eval()
    volumes, masks = {}, {}
    for data_root in args.data_root:
        if not data_root.is_dir():
            raise FileNotFoundError(data_root)
        for prefix, entries in (("volume", volumes), ("segmentation", masks)):
            for path in data_root.rglob(prefix + "-*.nii*"):
                if path.is_file() and path.name.endswith((".nii", ".nii.gz")):
                    case = int(path.name.split("-", 1)[1].split(".")[0])
                    if case in entries:
                        raise ValueError(f"Duplicate {prefix} for case {case}")
                    entries[case] = path
    archived_files(args.archive, "volume", volumes)
    archived_files(args.archive, "segmentation", masks)
    train, val = [], []
    for case in sorted(volumes.keys() & masks.keys()):
        path = build_cache(case, volumes, masks, liver, device, sync, cache)
        if path is not None:
            (val if case in VAL_IDS else train).append(str(path))
        print(f"Prepared case {case}", flush=True)
    if not train or {int(Path(path).stem) for path in val} != VAL_IDS:
        raise ValueError("Training data or required validation cases are missing")
    del liver
    model = AttentionUNet(in_channels=1, out_channels=1)
    latest = args.run_dir / "resume.pth"
    best_path = args.run_dir / "stage2_tpu_candidate.pth"
    checkpoint = torch.load(latest, map_location="cpu", weights_only=True) if latest.exists() else None
    state = checkpoint["model"] if checkpoint else torch.load(initial_path, map_location="cpu", weights_only=True)
    model.load_state_dict(state)
    model.to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-5)
    if checkpoint:
        optimizer.load_state_dict(checkpoint["optimizer"])
    epoch, offset, best = (checkpoint["epoch"], checkpoint["offset"], checkpoint["best"]) if checkpoint else (0, 0, -1)
    del checkpoint, state
    criterion = DiceFocalLoss()

    def save_progress(next_epoch, next_batch):
        save(dict(model=model.state_dict(), optimizer=optimizer.state_dict(),
                  epoch=next_epoch, offset=next_batch, best=best), latest)

    while epoch < args.epochs:
        model.train()
        for layer in model.modules():
            if isinstance(layer, torch.nn.BatchNorm2d):
                layer.eval()
        for step, (images, masks, valid) in enumerate(batches(train, epoch, args.batch_size, True)):
            if step < offset:
                continue
            optimizer.zero_grad(set_to_none=True)
            # Padding keeps accelerator batches static. Only real tiles contribute to loss.
            logits = model(images.to(device))
            loss = criterion(logits[:valid], masks[:valid].to(device))
            loss.backward()
            optimizer.step()
            sync()
            time_limit = time.monotonic() >= deadline
            if time_limit or (step + 1) % args.save_every == 0:
                if not torch.isfinite(loss.detach().cpu()):
                    raise RuntimeError("Non-finite training loss")
                save_progress(epoch, step + 1)
                print(f"Saved epoch {epoch + 1} batch {step + 1}", flush=True)
                if time_limit:
                    print("Time limit reached. Resume this run from the saved output.", flush=True)
                    return
        model.eval()
        intersection, total = 0, 0
        with torch.no_grad():
            for images, masks, valid in batches(val, epoch, args.batch_size, False):
                predicted = model(images.to(device)) > 0
                expected = masks.to(device) > 0.5
                intersection += int((predicted[:valid] & expected[:valid]).sum().cpu())
                total += int(predicted[:valid].sum().cpu()) + int(expected[:valid].sum().cpu())
        dice = 2 * intersection / total if total else 0.0
        if dice > best:
            save(model.state_dict(), best_path)
            best = dice
        epoch += 1
        offset = 0
        save_progress(epoch, offset)
        print(f"Epoch {epoch}: validation tile Dice {dice:.4f}; best {best:.4f}", flush=True)
    print(f"Candidate weights: {best_path}", flush=True)


if __name__ == "__main__":
    main()
