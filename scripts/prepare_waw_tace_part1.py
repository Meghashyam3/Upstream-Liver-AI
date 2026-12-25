"""Prepare the first WAW-TACE archive as a paired NIfTI evaluation cohort."""
import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import nibabel as nib
import nrrd
import numpy as np
from nibabel.processing import resample_from_to

from lits_zip import local_file

DOWNLOADS = Path.home() / "Downloads"
ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data/external_validation/waw_tace_part1"
SOURCE = DOWNLOADS / "ct_scans_1_4_wawtace_09_05_24.zip"
MASKS = DOWNLOADS / "tumor_masks_wawtace_v1_08_05_2024.zip"
PHASE_ORDER = (2, 1, 3, 0)
TO_RAS = {
    "left-posterior-superior": np.diag([-1, -1, 1, 1]),
    "right-anterior-superior": np.eye(4),
}


def aligned_mask(path, ct):
    values, header = nrrd.read(path)
    transform = np.eye(4)
    transform[:3, :3] = header["space directions"].T
    transform[:3, 3] = header["space origin"]
    affine = TO_RAS[header["space"]] @ transform
    expected = values > 0
    if not expected.any():
        raise ValueError("Empty tumor mask")
    if expected.shape == ct.shape and np.allclose(affine, ct.affine, atol=0.01, rtol=0):
        return expected
    # Permit axis flips and integer offsets on the same voxel lattice only.
    mapping = np.linalg.solve(ct.affine, affine)
    axes = np.abs(mapping[:3, :3].round())
    if (not np.allclose(mapping, mapping.round(), atol=0.01, rtol=0)
            or not np.all(axes.sum(axis=0) == 1) or not np.all(axes.sum(axis=1) == 1)):
        raise ValueError("Tumor mask and CT use different voxel lattices")
    aligned = resample_from_to(nib.Nifti1Image(expected.astype("uint8"), affine), ct, order=0)
    result = np.asarray(aligned.dataobj) != 0
    if result.sum() != expected.sum():
        raise ValueError("Mask extends beyond CT coverage")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ct-archive", type=Path, default=SOURCE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--exclude-cohort", type=Path)
    args = parser.parse_args()
    if args.output == OUTPUT and args.ct_archive != SOURCE:
        parser.error("Provide a separate --output when using another CT archive")
    excluded = set()
    if args.exclude_cohort:
        previous = json.loads(args.exclude_cohort.read_text())
        excluded = set(map(int, previous["included"].keys() | previous["excluded"].keys()))
    args.output.mkdir(parents=True, exist_ok=True)
    with (DOWNLOADS / "ct_hcc_metadata_v2.csv").open(newline="") as source:
        metadata = {(int(row["patient_id"]), int(row["ct_phase"])): int(row["tumor_count"])
                    for row in csv.DictReader(source)}
    with ZipFile(args.ct_archive) as ct_zip, ZipFile(MASKS) as mask_zip:
        scans = {}
        for name in ct_zip.namelist():
            if match := re.fullmatch(r"(\d+)_(\d)_scan\.nii\.gz", Path(name).name):
                scans[tuple(map(int, match.groups()))] = name
        masks = defaultdict(list)
        for name in mask_zip.namelist():
            if match := re.fullmatch(r"(\d+)_(\d)_\d+_tumor_seg\.nrrd", Path(name).name):
                masks[tuple(map(int, match.groups()))].append(name)
    selected, skipped = {}, {}
    for patient in sorted({patient for patient, _ in scans} - excluded):
        phases = [phase for phase in PHASE_ORDER if (patient, phase) in scans
                  and metadata.get((patient, phase), 0) > 0]
        if not phases:
            skipped[patient] = "No annotated phase"
            continue
        key = patient, phases[0]
        target_ct = args.output / f"volume-{patient}.nii.gz"
        target_seg = args.output / f"segmentation-{patient}.nii.gz"
        if len(masks[key]) != metadata[key]:
            skipped[patient] = "Tumor count differs from metadata"
            continue
        try:
            with TemporaryDirectory() as directory:
                ct_path = local_file((args.ct_archive, scans[key]), directory)
                ct = nib.load(ct_path)
                if len(ct.shape) != 3 or min(ct.shape[:2]) < 256 or nib.aff2axcodes(ct.affine)[2] not in ("S", "I"):
                    raise ValueError("Unsupported CT geometry")
                merged = np.zeros(ct.shape, dtype=bool)
                for member in masks[key]:
                    merged |= aligned_mask(local_file((MASKS, member), directory), ct)
                nib.save(nib.Nifti1Image(merged.astype("uint8"), ct.affine), target_seg)
                ct_path.replace(target_ct)
        except ValueError as exc:
            skipped[patient] = str(exc)
            print(f"Excluded {patient}: {exc}", flush=True)
            continue
        selected[patient] = {"phase": key[1], "ct": scans[key], "tumors": masks[key]}
        print(f"Prepared {patient}, phase {key[1]}", flush=True)
    (args.output / "cohort.json").write_text(json.dumps({"included": selected, "excluded": skipped}, indent=2))
    print(f"{len(selected)} included; {len(skipped)} excluded")


if __name__ == "__main__":
    main()
