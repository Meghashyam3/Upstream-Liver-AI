"""Experimental CPU benchmark. Inference never reads the annotation."""
import time
start=time.monotonic()
import json
from pathlib import Path
import numpy as np
import nibabel as nib
import torch
from scipy import ndimage
from models.unet import AttentionUNet
from totalseg_inference import load_predictor,predict_on_source_grid

def elapsed():
    return round(time.monotonic()-start,2)

def locate(img):
    net=AttentionUNet(in_channels=1,out_channels=1)
    net.load_state_dict(torch.load('/app/weights/unet_liver_stage1_best.pth',map_location='cpu',weights_only=True))
    net.eval()
    ct=np.asarray(img.dataobj)
    samples=np.arange(0,ct.shape[2],5)
    arr=np.ascontiguousarray(ct[:,:,samples].T,dtype=np.float32)
    x=torch.nn.functional.interpolate(torch.from_numpy(arr[:,None]),size=(256,256),mode='area')
    x=((x+100)/300).clamp(0,1)
    with torch.no_grad():
        scores=torch.cat([net(b).sigmoid() for b in x.split(4)])
        liver=torch.nn.functional.interpolate(scores.transpose(0,1)[None],size=ct.shape[::-1],mode='trilinear',align_corners=True)[0,0].numpy().T>.5
    labels,n=ndimage.label(liver)
    if not n: raise ValueError('Localization failed')
    liver=labels==(1+np.bincount(labels.ravel())[1:].argmax())
    box=ndimage.find_objects(liver.astype(np.uint8))[0]
    margin=np.ceil(15/np.array(img.header.get_zooms())).astype(int)
    crop=tuple(slice(max(0,b.start-m),min(size,b.stop+m)) for b,m,size in zip(box,margin,img.shape))
    return liver,crop

def main():
    root=Path('/case')
    img=nib.load(root/'volume-10.nii')
    liver,crop=locate(img)
    timings={'localized_s':elapsed()}
    cropped=img.slicer[crop]
    print('localized',elapsed(),cropped.shape,crop,flush=True)
    nib.save(nib.Nifti1Image(liver.astype('uint8'),img.affine),root/'locator.nii.gz')
    source=Path('/tmp/crop.nii')
    nib.save(cropped,source)
    predictor=load_predictor(Path('/models/totalseg'),torch.device('cpu'),(('background',0),('liver_lesion',1)))
    predictor.use_mirroring=False
    predictor.tile_step_size=.8
    predictor.allow_tqdm=True
    timings['prediction_start_s']=elapsed()
    print('predicting',elapsed(),flush=True)
    prediction=predict_on_source_grid(predictor,source,cropped,source.with_name('pred.nii'))
    lesions=np.zeros(img.shape,bool)
    lesions[crop]=np.moveaxis(prediction,0,-1)==1
    timings['prediction_end_s']=elapsed()
    print('predicted',elapsed(),flush=True)
    for key,mask in [('raw',lesions),('masked',lesions&liver)]:
        nib.save(nib.Nifti1Image(mask.astype('uint8'),img.affine),root/(key+'.nii.gz'))
    print('saved',elapsed(),flush=True)
    timings['saved_s']=elapsed()
    (root/'timings.json').write_text(json.dumps(timings,indent=2))

if __name__=='__main__': main()
