"""Compare deployed and 3D models on the same held-out patients and profile missed regions."""
import gc
import json
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

import cv2
import nibabel as nib
import numpy as np
import torch
from scipy.ndimage import label, find_objects

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts'),str(Path(__file__).parent)]
from inference import load_models,run_volume_inference_service
from medical_io import load_nifti_volume
from score_fold import measure

OUT=ROOT/'reports/nnunet_liver'
REPORT=OUT/'fold0_failure_analysis.json'


def main():
    torch.set_num_threads(2)
    device=torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    models=load_models(*(str(ROOT/'weights'/n) for n in (
        'unet_liver_stage1_best.pth','unet_lesion_stage2_best.pth','lesion_classifier_best.pth')),device)
    predictions=next((OUT/'fold0_completed').rglob('validation'))
    keys=json.loads((OUT/'splits_final.json').read_text())[0]['val']
    rows=json.loads(REPORT.read_text()) if REPORT.exists() else {}
    archives=[ZipFile(ROOT/n) for n in ['30GB_Dataset_Part1.zip','30GB_Dataset_Part2.zip']]
    members={Path(n).name:(z,n) for z in archives for n in z.namelist() if n.endswith('.nii')}
    for key in keys:
        if key in rows:continue
        case=int(key.split('_')[1])
        with tempfile.TemporaryDirectory() as tmp:
            paths=[]
            for prefix in ['volume','segmentation']:
                z,n=members[f'{prefix}-{case}.nii']
                z.extract(n,tmp)
                paths.append(Path(tmp)/n)
            ct,ref=map(nib.load,paths)
            pred=nib.load(predictions/(key+'.nii.gz'))
            assert ct.shape==ref.shape==pred.shape
            assert np.allclose(ct.affine,ref.affine) and np.allclose(ct.affine,pred.affine)
            truth=np.moveaxis(np.asarray(ref.dataobj,dtype=np.uint8)==2,-1,0)
            predicted=np.moveaxis(np.asarray(pred.dataobj,dtype=np.uint8)==2,-1,0)
            scan=load_nifti_volume(str(paths[0]))
            result=run_volume_inference_service(scan,*models,device,batch_size=2,transpose_slices=True)
            old=np.stack([cv2.resize(m,truth.shape[1:][::-1],interpolation=cv2.INTER_NEAREST)>0 for m in result['lesion_mask_volume']])
            row={'deployed':measure(truth,old),'nnunet':measure(truth,predicted)}
            regions,n=label(truth)
            spacing=np.asarray(ct.header.get_zooms())[[2,0,1]]
            profiles=[]
            for i,box in enumerate(find_objects(regions),1):
                mask=regions[box]==i
                size=int(mask.sum())
                profiles.append(dict(id=i,voxels=size,ml=float(size*spacing.prod()/1000),
                    z_slices=box[0].stop-box[0].start,
                    nnunet_overlap=int((predicted[box]&mask).sum()),
                    deployed_overlap=int((old[box]&mask).sum())))
            row['regions']=profiles
            rows[key]=row
            REPORT.write_text(json.dumps(rows,indent=2))
            print(key,row['deployed'],row['nnunet'],flush=True)
            del truth,predicted,scan,result,old,regions,ct,ref,pred
        gc.collect()


if __name__=='__main__':
    main()
