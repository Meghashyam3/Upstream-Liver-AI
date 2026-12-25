"""Offline adapter for a trained fold. Input is a raw-HU CT NIfTI with its original affine."""
import argparse
import json
from pathlib import Path
import tempfile

import nibabel as nib
import numpy as np

LEGACY_DICOM = b"Upstream DICOM stack in row-column order"


def validate_ct(path):
    ct = nib.load(path)
    if len(ct.shape) != 3 or min(ct.shape) < 2:
        raise ValueError("A complete 3D CT series is required")
    if ct.header["descrip"].item() == LEGACY_DICOM:
        raise ValueError("This legacy upload lost DICOM geometry and raw HU. Use an original CT NIfTI.")
    if not np.isfinite(ct.affine).all() or abs(np.linalg.det(ct.affine[:3,:3])) < 1e-8:
        raise ValueError("CT has invalid spatial geometry")
    return ct


def source_grid_masks(ct, segmentation):
    if ct.shape != segmentation.shape or not np.allclose(ct.affine, segmentation.affine, rtol=0, atol=1e-4):
        raise ValueError("Prediction and source CT grids differ")
    labels = np.asanyarray(segmentation.dataobj)
    if not np.isin(labels, (0,1,2)).all():
        raise ValueError("Unexpected segmentation labels")
    labels = np.moveaxis(labels, -1, 0)
    return {"liver_mask_volume": labels > 0, "lesion_mask_volume": labels == 2}


def predict(model_folder, ct_path, output, fold, device, checkpoint="checkpoint_final.pth"):
    import torch
    torch.set_num_threads(2)
    from nnunetv2.inference.predict_from_raw_data import nnUNetPredictor
    from nnunetv2.imageio.nibabel_reader_writer import NibabelIOWithReorient

    ct = validate_ct(ct_path)
    if output.exists():
        raise FileExistsError(output)
    metadata = json.loads((model_folder/"dataset.json").read_text())
    if metadata["labels"] != {"background":0,"liver":1,"tumor":2} or metadata.get("overwrite_image_reader_writer") != "NibabelIOWithReorient":
        raise ValueError("Model does not match the audited LiTS label and orientation contract")
    predictor=nnUNetPredictor(device=torch.device(device),perform_everything_on_device=device=="cuda",
                              allow_tqdm=False)
    predictor.initialize_from_trained_model_folder(str(model_folder),use_folds=(fold,),
                                                   checkpoint_name=checkpoint)
    reader=NibabelIOWithReorient()
    image, props=reader.read_images((str(ct_path),))
    if not np.isfinite(image).all():
        raise ValueError("Non-finite CT intensities")
    labels=predictor.predict_single_npy_array(image,props,None,None,False)
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        pending=Path(tmp)/output.name
        reader.write_seg(labels,str(pending),props)
        source_grid_masks(ct,nib.load(pending))
        pending.replace(output)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("model_folder",type=Path)
    p.add_argument("ct",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--fold",type=int,default=0)
    p.add_argument("--device",choices=["cpu","cuda"],default="cpu")
    p.add_argument("--checkpoint",choices=["checkpoint_final.pth","checkpoint_best.pth"],default="checkpoint_final.pth")
    args=p.parse_args()
    predict(args.model_folder,args.ct,args.output,args.fold,args.device,args.checkpoint)
