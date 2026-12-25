"""Evaluate automatic native-resolution liver tiles against the original Stage 2 service."""
import argparse
import json
import tempfile
from pathlib import Path

from lits_zip import archived_files, local_file

import cv2
import nibabel as nib
import numpy as np
import torch
from scipy.ndimage import distance_transform_edt, find_objects, label

from compare_stage2_context import CASES, DATA, OUTPUT, ROOT, WEIGHTS, native_counts
from fine_tune_stage2 import case_id
from models.unet import AttentionUNet
from trace_lesion_validation import load_models, load_nifti_volume, run_volume_inference_service


def tile_starts(coords, limit):
    lo = max(0, int(coords.min()) - 20)
    hi = min(limit, int(coords.max()) + 21)
    if hi - lo <= 256:
        return [int(np.clip((hi+lo-256)//2, 0, limit-256))]
    return np.linspace(lo, hi-256, 1 + int(np.ceil((hi-lo-256)/192))).round().astype(int)


@torch.inference_mode()
def native_predictions(scan, liver, model, device, *, reflect=False):
    if min(scan.shape[1:]) < 256:
        raise ValueError("Native tiles require at least 256 pixels on both in-plane axes")
    # The service returns masks in NIfTI X/Y order. Restore model Y/X for inference.
    result = np.zeros(scan.shape, dtype=np.float32)
    for z, (image, support) in enumerate(zip(scan, liver)):
        if not support.any():
            continue
        image = image.T
        support = cv2.resize(support.T, image.shape[::-1], interpolation=cv2.INTER_NEAREST)
        ys, xs = np.nonzero(support)
        coordinates = [(y,x) for y in tile_starts(ys, image.shape[0])
                       for x in tile_starts(xs, image.shape[1])]
        if reflect:
            image = np.clip(2 * np.median(image[support > 0]) - image, 0, 1)
        image = image * support
        for i in range(0, len(coordinates), 2):
            batch = coordinates[i:i+2]
            tiles = np.stack([image[y:y+256, x:x+256] for y,x in batch])
            scores = model(torch.from_numpy(tiles[:,None]).to(device)).sigmoid()[:,0].cpu().numpy()
            for (y,x), score in zip(batch, scores):
                region = result[z].T[y:y+256, x:x+256]
                np.maximum(region, score, out=region)
    return result


def persistent(mask, peak=None):
    ids, count = label(mask)
    keep = np.zeros(count+1, bool)
    for i, box in enumerate(find_objects(ids), 1):
        if box[0].stop - box[0].start >= 2:
            keep[i] = peak is None or peak[box][ids[box] == i].max() >= 0.99
    return keep[ids]


def lesion_profiles(reference, scan, liver, spacing, scores):
    """Measure size and contrast against nearby predicted liver on the native grid."""
    profiles = []
    margin = np.ceil(5 / spacing).astype(int)
    for lesion_id, box in enumerate(find_objects(reference), 1):
        bounds = tuple(slice(max(0, sl.start - pad), min(length, sl.stop + pad))
                       for sl, pad, length in zip(box, margin, scan.shape))
        region = reference[bounds] == lesion_id
        z, x, y = bounds
        context = np.stack([
            cv2.resize(sl, scan.shape[1:][::-1], interpolation=cv2.INTER_NEAREST)[x, y]
            for sl in liver[z]
        ])
        distances = distance_transform_edt(~region, sampling=spacing)
        ring = (distances > 0) & (distances <= 5) & (reference[bounds] == 0) & (context > 0)
        image = scan[bounds]
        contrast = float(300 * (np.median(image[region]) - np.median(image[ring]))) if ring.any() else None
        raw = scores[bounds][region]
        profiles.append(dict(reference_id=lesion_id, volume_ml=float(region.sum() * spacing.prod() / 1000),
                             contrast_windowed_hu=contrast, voxels=int(region.sum()),
                             liver_support_voxels=int(np.count_nonzero(context[region])),
                             raw_peak=float(raw.max()), raw_positive_voxels=int(np.count_nonzero(raw > 0.5))))
    return profiles


def save_report(path, result):
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(result, indent=2))
    pending.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    candidate = parser.add_mutually_exclusive_group()
    candidate.add_argument("--trained-native", action="store_true")
    candidate.add_argument("--native-checkpoint", type=Path,
                           help="Evaluate a named native-tile candidate on the development scans")
    parser.add_argument("--dataset", type=Path, default=ROOT / "30gb_dataset",
                        help="Root of the LiTS NIfTI volumes and segmentations")
    parser.add_argument("--unseen-lits", action="store_true",
                        help="Evaluate paired LiTS IDs absent from the local training and validation splits")
    parser.add_argument("--device", choices=("cpu", "cuda"),
                        default="cuda" if torch.cuda.is_available() else "cpu")
    parser.add_argument("--reflect", action="store_true", help="Evaluate reflected liver intensities in the native branch")
    parser.add_argument("--archive", type=Path, action="append", default=[],
                        help="LiTS ZIP archive (repeatable). Unseen runs default to both project-root ZIPs.")
    parser.add_argument("--diagnose-misses", action="store_true",
                        help="Save raw-score lesion diagnostics in a separate external cohort report")
    parser.add_argument("--external-cohort", action="store_true",
                        help="Score all matched cases in a separate labeled cohort")
    parser.add_argument("--lesion-label", type=int, default=2,
                        help="Integer lesion label in the reference mask (default: 2)")
    args = parser.parse_args()
    if args.external_cohort and (args.unseen_lits or not args.native_checkpoint
                                 or args.dataset.resolve() == (ROOT / "30gb_dataset").resolve()):
        parser.error("--external-cohort requires a separate --dataset and --native-checkpoint")
    if args.diagnose_misses and not args.external_cohort:
        parser.error("--diagnose-misses requires --external-cohort")
    if args.lesion_label <= 0:
        parser.error("--lesion-label must be positive")
    if args.native_checkpoint and args.unseen_lits:
        parser.error("A custom checkpoint requires a verified cohort outside its training data")

    def index(prefix):
        files = {}
        for p in args.dataset.rglob(prefix + "-*.nii*"):
            if not p.name.endswith((".nii", ".nii.gz")):
                continue
            identifier = int(p.name.removeprefix(prefix + "-").split(".")[0])
            if identifier in files:
                raise ValueError(f"Duplicate LiTS {prefix} ID {identifier}")
            files[identifier] = p
        return files
    images, masks = index("volume"), index("segmentation")
    archives = args.archive
    if args.unseen_lits and not archives and args.dataset == ROOT / "30gb_dataset":
        defaults = [ROOT / name for name in ("30GB_Dataset_Part1.zip", "30GB_Dataset_Part2.zip")]
        archives = [path for path in defaults if path.is_file()]
    archived_files(archives, "volume", images)
    archived_files(archives, "segmentation", masks)
    cases = CASES
    if args.external_cohort:
        if not images or images.keys() != masks.keys():
            parser.error("External cohort needs a matching CT and mask for every case")
        cases = sorted(images)
    if args.unseen_lits:
        seen = {case_id(p) for split in ("train", "val", "stage2_train", "stage2_val")
                for p in (DATA / split).glob("*_ct.npy")}
        cases = sorted((images.keys() & masks.keys()) - seen - set(CASES))
        if not seen or not cases:
            parser.error("No verifiable unseen LiTS scan/mask pairs available")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    filename = "trained_native_tiles.json" if args.trained_native else "native_tiles.json"
    if args.native_checkpoint:
        filename = f"{args.native_checkpoint.stem}_full_scans.json"
    if args.reflect:
        filename = "reflected_" + filename
    if args.unseen_lits:
        filename = "unseen_" + filename
    if args.external_cohort:
        filename = f"external_{args.dataset.name}_{filename}"
    if args.diagnose_misses:
        filename = "diagnostics_" + filename
    report_path = OUTPUT / filename
    result = json.loads(report_path.read_text()) if args.unseen_lits and report_path.exists() else {}
    pending_cases = [case for case in cases if str(case) not in result]
    if not pending_cases:
        scored = sum("baseline" in result[str(case)] for case in cases)
        print(f"Existing report covers {len(cases)} cases: {scored} scored, {len(cases) - scored} skipped.")
        print(report_path)
        return
    device = torch.device(args.device)
    torch.set_num_threads(2)
    liver, model, cls = load_models(*(str(WEIGHTS / name) for name in (
        "unet_liver_stage1_best.pth", "unet_lesion_stage2_best.pth", "lesion_classifier_best.pth")), device)
    tile_model = model
    if args.trained_native or args.native_checkpoint:
        weights = args.native_checkpoint or OUTPUT / "native_trained.pth"
        tile_model = AttentionUNet(in_channels=1, out_channels=1).to(device).eval()
        tile_model.load_state_dict(torch.load(weights, map_location=device, weights_only=True))
    for case in pending_cases:
        with tempfile.TemporaryDirectory(prefix="lits-stage2-") as directory:
            image_path = local_file(images[case], directory)
            annotation = nib.load(local_file(masks[case], directory))
            ct = nib.load(image_path)
            if ct.shape != annotation.shape or not np.allclose(ct.affine, annotation.affine):
                print(f"Skipping misaligned case {case}", flush=True)
                result[str(case)] = {"skipped": "geometry mismatch"}
                save_report(report_path, result)
                continue
            scan = load_nifti_volume(str(image_path))
            base = run_volume_inference_service(scan, liver, model, cls, device, batch_size=2, transpose_slices=True)
            scores = native_predictions(scan, base["liver_mask_volume"], tile_model, device, reflect=args.reflect)
            baseline = np.stack([cv2.resize(m, scan.shape[1:][::-1], interpolation=cv2.INTER_NEAREST) > 0
                                 for m in base["lesion_mask_volume"]])
            extra = persistent(scores > 0.5, scores)
            filter_stages = ()
            if args.diagnose_misses:
                raw = scores > 0.5
                filter_stages = (("raw_native", raw), ("two_slice_native", persistent(raw)))
            truth = np.moveaxis(np.asarray(annotation.dataobj) == args.lesion_label, -1, 0)
            reference, nref = label(truth)
            profiles = []
            if args.external_cohort:
                spacing = np.asarray(ct.header.get_zooms()[:3])[[2, 0, 1]]
                profiles = lesion_profiles(reference, scan, base["liver_mask_volume"], spacing, scores)
            del base, scan, scores
            rows = {}
            for name, binary in (("baseline", baseline), ("native", extra),
                                 ("combined", persistent(baseline) | extra), *filter_stages):
                counts = native_counts(binary, reference, nref)
                denominator = int(binary.sum() + truth.sum())
                overlap = int((binary & truth).sum())
                rows[name] = dict(**counts, overlap=overlap, reference_voxels=int(truth.sum()),
                                  dice=2*overlap/denominator if denominator else None)
                if args.external_cohort:
                    overlaps = np.bincount(reference[binary & truth], minlength=nref + 1)
                    for profile in profiles:
                        profile[name + "_overlap"] = int(overlaps[profile["reference_id"]])
            if args.external_cohort:
                rows["lesions"] = profiles
            del reference, truth, baseline, extra, binary
        result[str(case)] = rows
        print(case, rows, flush=True)
        save_report(report_path, result)


if __name__ == "__main__":
    main()
