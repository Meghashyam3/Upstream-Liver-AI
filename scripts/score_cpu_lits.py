"""Evaluate CPU benchmark outputs separately from inference."""
import json
from pathlib import Path
import nibabel as nib
import numpy as np
from scipy.ndimage import label
from nnunet_liver.score_fold import measure

def score(root):
    truth=nib.load(root/'segmentation-10.nii')
    lesions=np.asarray(truth.dataobj)==2
    ml=abs(np.linalg.det(truth.affine[:3,:3]))/1000
    labels,count=label(lesions)
    report={}
    for name in ('locator','raw','masked'):
        path=root/(name+'.nii.gz')
        if not path.exists():continue
        image=nib.load(path)
        assert image.shape==truth.shape and np.allclose(image.affine,truth.affine)
        pred=np.asarray(image.dataobj)>0
        hits=np.bincount(labels[pred],minlength=count+1)
        sizes=np.bincount(labels.ravel())
        report[name]=dict(metrics=measure(lesions,pred,ml) if name!='locator' else {},
            regions=[dict(ml=round(float(sizes[i]*ml),4),overlap=int(hits[i])) for i in range(1,count+1)])
    (root/'scores.json').write_text(json.dumps(report,indent=2))
    print(report)

if __name__=='__main__':score(Path('reports/cpu10'))
