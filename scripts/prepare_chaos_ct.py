"""Prepare CHAOS donor CT series with empty lesion masks for false-positive testing."""
import argparse
import io
from collections import defaultdict
from pathlib import Path
from zipfile import ZipFile

import nibabel as nib
import numpy as np
import pydicom


def stack(slices):
    geometry = np.asarray(slices[0].ImageOrientationPatient, dtype=float).reshape(2, 3)
    row, column = geometry
    normal = np.cross(row, column)
    ordered = sorted(slices, key=lambda s: np.dot(s.ImagePositionPatient, normal))
    origins = np.asarray([s.ImagePositionPatient for s in ordered], dtype=float)
    spacing = np.asarray(ordered[0].PixelSpacing, dtype=float)
    step = np.median(np.diff(origins, axis=0), axis=0)
    if (np.dot(step, normal) <= 0 or not np.allclose(np.diff(origins, axis=0), step, atol=0.05, rtol=0)
            or any(not np.allclose(np.asarray(s.ImageOrientationPatient).reshape(2, 3), geometry)
                   or not np.allclose(s.PixelSpacing, spacing) for s in ordered)):
        raise ValueError("Inconsistent slice geometry")
    affine = np.eye(4)
    affine[:3, 0], affine[:3, 1], affine[:3, 2] = column * spacing[0], row * spacing[1], step
    affine[:3, 3] = origins[0]
    affine = np.diag([-1, -1, 1, 1]) @ affine
    hu = np.stack([s.pixel_array.astype(np.float32) * float(s.RescaleSlope) + float(s.RescaleIntercept)
                   for s in ordered], axis=-1)
    target = nib.orientations.axcodes2ornt(("L", "A", "S"))
    orientation = nib.orientations.ornt_transform(nib.orientations.io_orientation(affine), target)
    return nib.Nifti1Image(hu, affine).as_reoriented(orientation)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.archive) as source:
        groups = defaultdict(list)
        for name in source.namelist():
            parts = Path(name).parts
            if "CT" in parts and name.lower().endswith(".dcm"):
                groups[int(parts[parts.index("CT") + 1])].append(name)
        if not groups:
            raise ValueError("No CHAOS CT DICOM found")
        for patient, names in sorted(groups.items()):
            slices = [pydicom.dcmread(io.BytesIO(source.read(name))) for name in names]
            if len({s.SeriesInstanceUID for s in slices}) != 1 or len(slices) < 2:
                raise ValueError(f"Expected one CT series for donor {patient}")
            ct = stack(slices)
            nib.save(ct, args.output / f"volume-{patient}.nii.gz")
            mask = nib.Nifti1Image(np.zeros(ct.shape, dtype=np.uint8), ct.affine)
            nib.save(mask, args.output / f"segmentation-{patient}.nii.gz")
            print(f"Prepared donor {patient}", flush=True)


if __name__ == "__main__":
    main()
