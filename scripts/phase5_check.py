"""Synthetic scores, overlap and reader orientation. Run in the CPU worker."""
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from pathlib import Path
import nibabel as nib
import numpy as np
from app.agreement import compare,scores
from totalseg_inference import predict_on_source_grid
from nnunetv2.imageio.nibabel_reader_writer import NibabelIOWithReorient

a=np.zeros((10,9,8),bool)
a[1:3,2,3]=True
b=a.copy()
b[1,2,3]=False
b[7:9,2,4]=True
assert compare(a,a,np.eye(4),"mm",0)["lesion_dice"]==1
assert compare(a,b,np.eye(4),"mm",0)==dict(lesion_dice=.4,volume_change_ml=.001,
    voxels_added=2,voxels_removed=1,candidates_added=1,candidates_dismissed=0)
values=np.zeros(a.shape,np.float32)
values[a]=[.6,.8]
f=[dict(id=1)]
scores(a.astype(int),f,values)
assert f[0]["model_mean"]==.7 and f[0]["model_p90"]==.78

class Fixture:
    plans_manager=SimpleNamespace(image_reader_writer_class=NibabelIOWithReorient)
    def predict_single_npy_array(self,image,*args):
        return (image[0]>.5).astype("uint8"), np.stack([1-image[0],image[0]])

with TemporaryDirectory() as tmp:
    p=Path(tmp)
    img=nib.Nifti1Image(values,np.array([[0,-1,0,12],[1,0,0,1],[0,0,-2,25],[0,0,0,1.]]))
    nib.save(img,p/"input.nii")
    mask=predict_on_source_grid(Fixture(),p/"input.nii",img,p/"mask.nii",p/"scores.npy")
    assert np.array_equal(np.moveaxis(mask,0,-1),a)
    assert np.allclose(np.load(p/"scores.npy"),values)
print("Agreement, mean, P90, rotated and flipped source grid passed")
