"""Optional CPU checkpoint smoke test on a small artificial crop."""
import os,time,json,tempfile
from pathlib import Path
import numpy as np
import nibabel as nib
import torch
from totalseg_inference import load_predictor,predict_on_source_grid
model=Path(os.environ["TOTALSEG_LESION_MODEL_DIR"])
predictor=load_predictor(model,torch.device("cpu"),tuple(json.loads((model/"dataset.json").read_text())["labels"].items()))
predictor.use_mirroring=False
predictor.tile_step_size=.8
with tempfile.TemporaryDirectory() as root:
    p=Path(root)
    data=np.full((48,48,32),70,dtype=np.float32)
    data[13:24,13:24,10:20]=30
    image=nib.Nifti1Image(data,np.eye(4))
    nib.save(image,p/"scan.nii")
    for i in range(4):
        start=time.monotonic()
        mask=predict_on_source_grid(predictor,p/"scan.nii",image,p/"label.nii",p/"scores.npy" if i>1 else None)
        print("pass",i,round(time.monotonic()-start,3),flush=True)
        if i==0: baseline=mask
        assert np.array_equal(baseline,mask)
        if i>1:
            arr=np.load(p/"scores.npy")
            assert np.isfinite(arr).all() and np.allclose(arr>.5,np.moveaxis(mask,0,-1))
            if i==2: prev=arr
            else:
                diff=np.abs(prev-arr).max()
                print("max score difference",diff,"bytes",(p/"scores.npy").stat().st_size)
                assert diff<=.01

