"""Prepare only the fixed TCIA CRLM-CT-1072 result in a disposable container."""
from pathlib import Path
import json
import gzip
from unittest.mock import patch

import nibabel as nib
import numpy as np
from app import surfaces
from app.imaging import regions
from app.measurements import measure

root = Path("/fixture")
out = Path("/example")
out.mkdir(exist_ok=True)
img = nib.as_closest_canonical(nib.load(root / "ct.nii"))
assert img.shape == (512, 512, 240)
spacing = np.asarray(img.header.get_zooms(), dtype=float)
unit = img.header.get_xyzt_units()[0]


def load_mask(name):
    image = nib.as_closest_canonical(nib.load(root / "cpu-v2" / name))
    assert image.shape == img.shape and np.allclose(image.affine, img.affine)
    return np.asarray(image.dataobj) > 0


liver = load_mask("liver.nii.gz")
lesion = load_mask("lesion.nii.gz")
assert liver.any() and not (lesion & ~liver).any()
ct = np.asarray(img.dataobj, dtype="<i2")
labels, findings = regions(lesion, img.affine, unit)
measure(labels, findings, ct, img.affine, unit)
del labels
with patch.object(surfaces, "masks", return_value=(liver, lesion)):
    (out / "surfaces.bin").write_bytes(surfaces.generate(None, spacing))
for name, data in (("ct",ct), ("layers",liver.astype("u1") + lesion.astype("u1") * 2)):
    with gzip.open(out / (name + ".bin"), "wb", compresslevel=3) as stream:
        stream.write(data.tobytes(order="F"))
info = dict(dim=img.shape, spacing=spacing.tolist(), physical=unit=="mm", findings=findings)
(out / "info.json").write_text(json.dumps(info, allow_nan=False, default=lambda x:x.item()))
print(unit, len(findings), [f["point"] for f in findings])
