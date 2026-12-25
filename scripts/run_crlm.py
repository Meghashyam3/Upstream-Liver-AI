"""Run the website CPU pipeline against the fixed TCIA demo CT."""
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import nibabel as nib
import numpy as np
import torch
from app.imaging import dicom_series
from totalseg_inference import predict_masked_lesions

root = Path("/fixture")
source = root / "ct.nii"
with ZipFile(root / "CT.zip") as archive:
    dicom_series((SimpleNamespace(file=BytesIO(archive.read(name)))
                  for name in archive.namelist() if name.endswith(".dcm")), source)
scan = nib.load(source)
torch.set_num_threads(4)
result = predict_masked_lesions(source, scan, torch.device("cpu"), print)
out = root / "cpu-v2"
out.mkdir(exist_ok=True)
for name in ("liver", "lesion"):
    mask = np.moveaxis(result[name + "_mask_volume"], 0, -1)
    print(name, mask.sum())
    nib.save(nib.Nifti1Image(mask.astype("u1"), scan.affine), out / (name + ".nii.gz"))
print(result["configuration"])
