import os
os.environ["DATABASE_URL"]="sqlite:///:memory:"
import numpy as np
import nibabel as nib
from io import BytesIO
from zipfile import ZipFile
from app.imaging import regions
from app.measurements import measure,included
from app.interchange import dicom_package
from app.surfaces import append_surface
from app.review import export
import highdicom as hd
import pydicom,gzip
aff=np.diag([1.,1.,1.,1.])
x,y,z=np.ogrid[:48,:40,:36]
sphere=(x-15)**2+(y-19)**2+(z-17)**2<=100
small=(x-33)**2+(y-18)**2+(z-17)**2<=4
mask=sphere|small
hu=np.where(sphere,66,-40).astype('int16')
labels,fs=regions(mask,aff,'mm')
measure(labels,fs,hu,aff,'mm')
f=fs[0]
assert all(abs(f[k]-20)<=1.001 for k in ("long_mm","short_mm","max3d_mm"))
assert abs(f['ml']/(4*np.pi/3)-1)<.02 and f["mean_hu"]==66
fs[1]['decision']='Dismissed'
kept=included(mask,fs)
assert np.array_equal(kept,sphere)
assert np.array_equal(nib.Nifti1Image.from_bytes(gzip.decompress(export(kept,aff,'mm'))).get_fdata(),sphere)
append_surface(BytesIO(),1,small,[0,0,0],1)
with dicom_package(nib.Nifti1Image(hu,aff),'mm',mask,kept,"SUB-000001","demo",True) as file,ZipFile(file) as package:
    seg=hd.seg.segread(BytesIO(package.read("SEG.dcm")))
    images=[pydicom.dcmread(BytesIO(package.read(f"CT/{i:04d}.dcm"))) for i in range(36)]
    data=seg.get_pixels_by_source_instance([d.SOPInstanceUID for d in images])
    assert np.array_equal(data[...,1],sphere.T)
    assert np.array_equal(data[...,0],mask.T)
print("Geometry, surfaces, dismissal and paired DICOM checks passed")
