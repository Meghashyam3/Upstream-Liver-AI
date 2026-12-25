"""CPU pilot using independent LiTS training cases and balanced patches."""
import json
from pathlib import Path
from zipfile import ZipFile

import nibabel as nib
import numpy as np
from scipy import ndimage


def prepare():
    rng = np.random.default_rng(42)
    cases = json.loads(Path("reports/nnunet_liver/splits_final.json").read_text())[0]["train"]
    patches = []
    with ZipFile("30GB_Dataset_Part1.zip") as archive:
        for case in cases:
            number = int(case.split("_")[1])
            if number == 10:
                continue
            filename = f"30GB_Dataset/volume_pt1/volume-{number}.nii"
            if filename not in archive.namelist():
                continue
            ref = nib.Nifti1Image.from_bytes(archive.read(
                f"30GB_Dataset/segmentations/segmentation-{number}.nii"))
            mask = np.asarray(ref.dataobj)
            spacing = np.array(ref.header.get_zooms())
            labels, _ = ndimage.label(mask == 2)
            sizes = np.bincount(labels.ravel())[1:] * spacing.prod()
            small = np.flatnonzero((sizes > 30) & (sizes < 1000)) + 1
            if not len(small):
                continue
            ct = nib.Nifti1Image.from_bytes(archive.read(filename))
            assert np.allclose(ct.affine, ref.affine) and ct.shape == ref.shape
            points = list(ndimage.center_of_mass(mask == 2, labels, rng.choice(small, 3)))
            liver = np.argwhere(mask[::4, ::4, ::2] == 1)
            points.extend(liver[rng.choice(len(liver), 2)] * [4, 4, 2])
            orientation = np.sign(np.diag(ct.affine)[:3])
            for point in points:
                center = point + rng.uniform(-6, 6, 3) / spacing
                scale = orientation * [.75, .75, 1] / spacing
                shape = (64, 64, 48)
                offset = center - scale * (np.array(shape) / 2)
                def sample(data, order):
                    return ndimage.affine_transform(data, np.diag(scale), offset,
                        output_shape=shape, order=order, output=np.float32).T
                patches.append((sample(np.asarray(ct.dataobj), 1), sample(mask, 0) == 2))
            print(case, len(patches), flush=True)
            del mask, labels, ct, ref
            if len(patches) >= 30:
                break
    x, y = zip(*patches)
    np.savez("reports/cpu10/train.npz", x=x, y=y)


if __name__ == "__main__":
    prepare()
