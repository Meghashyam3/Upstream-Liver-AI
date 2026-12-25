"""Paired Stage 2 crop experiment using identical slices, weights and minibatches."""
import json
from hashlib import sha256

import cv2
import nibabel as nib
import numpy as np
import torch
from scipy.ndimage import label
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_bipartite_matching
from torch.utils.data import DataLoader

from fine_tune_stage2 import ROOT, SEED, LR, BATCH_SIZE, WEIGHTS, sample_training_slices, case_id
from extract_roi import extract_and_pad_roi
from train_stage2 import DiceFocalLoss
from sweep_stage2_thresholds import CASES, evaluate, aggregate
from trace_lesion_validation import load_models, load_nifti_volume, run_volume_inference_service

MODES = ("masked", "context")
OUTPUT = ROOT / "reports" / "stage2_context"
DATA = ROOT / "data" / "processed"


def training_pairs(liver, device):
    paths, _ = sample_training_slices()
    samples = {mode: [] for mode in MODES}
    audit = {"selected": len(paths), "missing_roi": 0, "label_pixels": 0,
             "outside_crop": 0, "outside_liver_inside_crop": 0}
    for path in paths:
        prefix = path.name.removesuffix("_stage2_mask.npy")
        image = cv2.resize(np.load(DATA / "train" / (prefix + "_ct.npy")), (256, 256),
                           interpolation=cv2.INTER_AREA).astype(np.float32)
        target = cv2.resize(np.load(DATA / "train" / (prefix + "_mask.npy")), (256, 256),
                            interpolation=cv2.INTER_NEAREST)
        with torch.no_grad():
            pred = (liver(torch.from_numpy(image[None, None]).to(device)) > 0)[0, 0].cpu().numpy()
        audit["label_pixels"] += int((target == 2).sum())
        metadata = {}
        masked, mask = extract_and_pad_roi(image, target, pred, metadata, prefix)
        if masked is None:
            audit["missing_roi"] += 1
            audit["outside_crop"] += int((target == 2).sum())
            continue
        context, _ = extract_and_pad_roi(image, target, pred, metadata, prefix, preserve_context=True)
        support, _ = extract_and_pad_roi(np.ones_like(image), target, pred, metadata, prefix)
        audit["outside_liver_inside_crop"] += int(((mask > 0) & (support == 0)).sum())
        audit["outside_crop"] += int((target == 2).sum() - mask.sum())
        for mode, array in zip(MODES, (masked, context)):
            samples[mode].append((array[None], mask[None]))
    audit["case_ids"] = sorted({case_id(path) for path in paths})
    return samples, audit


def train(model, samples, device):
    optimizer = torch.optim.AdamW(model.parameters(), lr=LR)
    criterion = DiceFocalLoss()
    scaler = torch.amp.GradScaler("cuda")
    model.train()
    for layer in model.modules():
        if isinstance(layer, torch.nn.BatchNorm2d):
            layer.eval()
    loader = DataLoader(samples, batch_size=BATCH_SIZE, shuffle=True,
                        generator=torch.Generator().manual_seed(SEED))
    for image, mask in loader:
        optimizer.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.float16):
            logits = model(image.to(device))
        loss = criterion(logits.float(), mask.to(device))
        if not torch.isfinite(loss):
            raise ValueError("Non-finite training loss")
        scaler.scale(loss).backward()
        scaler.step(optimizer)
        scaler.update()
    model.eval()


def native_counts(mask, reference, nref):
    # Restore each binary mask to the original CT grid before 3D component matching.
    native = mask
    if mask.shape != reference.shape:
        native = np.stack([cv2.resize(m.astype(np.uint8), reference.shape[1:][::-1],
                                      interpolation=cv2.INTER_NEAREST) for m in mask])
    predicted, npred = label(native)
    overlap = (reference > 0) & (predicted > 0)
    matched = 0
    if overlap.any():
        edges = csr_matrix((np.ones(int(overlap.sum()), dtype=bool),
                            (reference[overlap]-1, predicted[overlap]-1)), shape=(nref, npred))
        matched = int((maximum_bipartite_matching(edges, perm_type="column") >= 0).sum())
    return dict(matched=matched, missed=nref-matched, false_positives=npred-matched)


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    device = torch.device("cuda")
    torch.set_num_threads(2)
    original = WEIGHTS / "unet_lesion_stage2_best.pth"
    liver, model, classifier = load_models(str(WEIGHTS / "unet_liver_stage1_best.pth"),
                                            str(original), str(WEIGHTS / "lesion_classifier_best.pth"), device)
    samples, audit = training_pairs(liver, device)
    print(audit, flush=True)
    checkpoints = {"baseline": original}
    for mode in MODES:
        torch.manual_seed(SEED)
        model.load_state_dict(torch.load(original, weights_only=True, map_location=device))
        train(model, samples[mode], device)
        checkpoints[mode] = OUTPUT / (mode + ".pth")
        torch.save(model.state_dict(), checkpoints[mode])
        print("Trained", mode, flush=True)
    audit["checkpoint_sha256"] = {name: sha256(path.read_bytes()).hexdigest()
                                  for name, path in checkpoints.items()}
    del samples
    rows = {mode: {} for mode in checkpoints}
    for case in CASES:
        dataset = ROOT / "30gb_dataset"
        ct_path = next(dataset.rglob(f"volume-{case}.nii"))
        ct = nib.load(ct_path)
        mask = nib.load(next(dataset.rglob(f"segmentation-{case}.nii")))
        if ct.shape != mask.shape or not np.allclose(ct.affine, mask.affine):
            raise ValueError(f"Misaligned case {case}")
        raw = np.moveaxis(np.asarray(mask.dataobj) == 2, -1, 0)
        native, nref = label(raw)
        lesion = np.stack([cv2.resize(m.astype(np.uint8), (256,256), interpolation=cv2.INTER_NEAREST)
                           for m in raw]).astype(bool)
        annotated, count = label(lesion)
        volume = load_nifti_volume(str(ct_path))
        for mode, checkpoint in checkpoints.items():
            model.load_state_dict(torch.load(checkpoint, weights_only=True, map_location=device))
            prediction = run_volume_inference_service(volume, liver, model, classifier, device, batch_size=2,
                transpose_slices=True, preserve_stage2_context=(mode == "context"))
            binary = prediction["lesion_mask_volume"]
            row = evaluate(binary, lesion, annotated, count, 0.5)
            row["native"] = native_counts(binary, native, nref)
            rows[mode][case] = row
            del prediction, binary
        print("Validated", case, flush=True)
        (OUTPUT / "comparison.json").write_text(json.dumps(dict(audit=audit, rows=rows), indent=2))
    for mode, cases in rows.items():
        print(mode, aggregate(list(cases.values())), flush=True)


if __name__ == "__main__":
    main()
