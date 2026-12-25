"""Run a fixed-budget Stage 2 fine-tuning experiment with size-stratified sampling."""
import json
import sys
from pathlib import Path

import numpy as np
import torch
from scipy.ndimage import label
from torch.utils.data import DataLoader, Dataset

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from models.unet import AttentionUNet
from train_stage2 import DiceFocalLoss

SEED = 45
LR = 1e-5
QUOTAS = {"small": 256, "larger": 128, "negative": 128}
BATCH_SIZE = 2
WEIGHTS = ROOT / "weights"


def case_id(path):
    return int(path.name.split("_")[1])


def sample_training_slices():
    data = ROOT / "data" / "processed"
    paths = sorted((data / "stage2_train").glob("*_mask.npy"))
    validation_ids = {case_id(p) for p in (data / "stage2_val").glob("*_mask.npy")}
    assert {5, 45}.issubset(validation_ids)
    assert not ({case_id(p) for p in paths} & validation_ids)
    strata = {key: [] for key in QUOTAS}
    for path in paths:
        mask = np.load(path) > 0
        if not mask.any():
            strata["negative"].append(path)
            continue
        components, _ = label(mask, structure=np.ones((3, 3)))
        areas = np.bincount(components.ravel())[1:]
        group = "small" if areas.min() <= 64 else "larger"
        strata[group].append(path)
    rng = np.random.default_rng(SEED)
    selected = []
    for group, quota in QUOTAS.items():
        indices = rng.choice(len(strata[group]), size=quota, replace=False)
        selected.extend(strata[group][i] for i in indices)
    return selected, {key: len(paths) for key, paths in strata.items()}


class Crops(Dataset):
    def __init__(self, masks):
        self.masks = masks

    def __len__(self):
        return len(self.masks)

    def __getitem__(self, index):
        path = self.masks[index]
        image = np.load(path.with_name(path.name.replace("_mask.npy", "_ct.npy"))).astype(np.float32)
        mask = (np.load(path) > 0).astype(np.float32)
        return torch.from_numpy(image[None]), torch.from_numpy(mask[None])


def main():
    torch.manual_seed(SEED)
    torch.set_num_threads(2)
    device = torch.device("cuda")
    if not torch.cuda.is_available():
        raise RuntimeError("This fixed-budget experiment requires CUDA.")
    candidate = WEIGHTS / "unet_lesion_stage2_size_aware.pth"
    if candidate.exists():
        raise FileExistsError(candidate)
    selected, available = sample_training_slices()
    print(f"Sampled {len(selected)} slices from {available}", flush=True)
    loader = DataLoader(Crops(selected), batch_size=BATCH_SIZE, shuffle=True, pin_memory=True)
    model = AttentionUNet(in_channels=1, out_channels=1)
    baseline = WEIGHTS / "unet_lesion_stage2_best.pth"
    model.load_state_dict(torch.load(baseline, map_location="cpu", weights_only=True))
    model.to(device).train()
    # Preserve the checkpoint's BatchNorm statistics when using tiny batches.
    for layer in model.modules():
        if isinstance(layer, torch.nn.BatchNorm2d):
            layer.eval()
    criterion = DiceFocalLoss()
    optimizer = torch.optim.AdamW(model.parameters(), lr=LR)
    scaler = torch.amp.GradScaler("cuda")
    losses = []
    for step, (images, masks) in enumerate(loader, 1):
        images, masks = images.to(device, non_blocking=True), masks.to(device, non_blocking=True)
        optimizer.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.float16):
            predictions = model(images)
        loss = criterion(predictions.float(), masks)
        if not torch.isfinite(loss):
            raise RuntimeError(f"Non-finite loss at step {step}")
        scaler.scale(loss).backward()
        scaler.step(optimizer)
        scaler.update()
        losses.append(loss.item())
        if step % 32 == 0:
            print(f"Step {step}/{len(loader)} loss {np.mean(losses[-32:]):.4f}", flush=True)
    torch.save(model.cpu().state_dict(), candidate)
    report = {"seed": SEED, "learning_rate": LR, "batch_size": BATCH_SIZE, "epochs": 1,
              "baseline": baseline.name, "candidate": candidate.name,
              "available_slices": available, "sampled_slices": QUOTAS,
              "training_case_ids": sorted({case_id(p) for p in selected}),
              "mean_training_loss": float(np.mean(losses)), "torch_version": torch.__version__}
    (ROOT / "reports" / "stage2_size_aware_training.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Saved {candidate.name}", flush=True)


if __name__ == "__main__":
    main()
