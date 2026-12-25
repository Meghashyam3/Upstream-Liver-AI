"""Compare model regions to the TCIA tumor on the native DICOM grid."""
from pathlib import Path
from io import BytesIO
from zipfile import ZipFile
import json
import pydicom
import nibabel as nib
import numpy as np
from scipy import ndimage

root = Path("reports/crlm-demo")
with ZipFile(root / "SEG.zip") as archive:
    seg = pydicom.dcmread(BytesIO(archive.read(next(n for n in archive.namelist() if n.endswith(".dcm")))))
with ZipFile(root / "CT.zip") as archive:
    slices = [pydicom.dcmread(BytesIO(archive.read(n)), stop_before_pixels=True)
              for n in archive.namelist() if n.endswith(".dcm")]
ct = nib.load(root / "ct.nii")
shared = seg.SharedFunctionalGroupsSequence[0]
indices = {}
for frame in slices:
    assert frame.SeriesInstanceUID == seg.ReferencedSeriesSequence[0].SeriesInstanceUID
    assert np.allclose(frame.ImageOrientationPatient, shared.PlaneOrientationSequence[0].ImageOrientationPatient)
    assert np.allclose(frame.PixelSpacing, shared.PixelMeasuresSequence[0].PixelSpacing)
    xyz = np.asarray(frame.ImagePositionPatient) * [-1,-1,1]
    ijk = nib.affines.apply_affine(np.linalg.inv(ct.affine), xyz)
    k = round(ijk[2])
    assert np.allclose(ijk, [0,0,k], atol=.01)
    indices[frame.SOPInstanceUID] = (k, frame.ImagePositionPatient)
assert {v[0] for v in indices.values()} == set(range(240))
truth = np.zeros(ct.shape, bool)
tumors = {s.SegmentNumber for s in seg.SegmentSequence if s.SegmentLabel.startswith("Tumor_")}
for pixels, meta in zip(seg.pixel_array, seg.PerFrameFunctionalGroupsSequence):
    if meta.SegmentIdentificationSequence[0].ReferencedSegmentNumber in tumors:
        uid = meta.DerivationImageSequence[0].SourceImageSequence[0].ReferencedSOPInstanceUID
        k, pos = indices[uid]
        assert np.allclose(pos,meta.PlanePositionSequence[0].ImagePositionPatient,atol=.01)
        truth[:,:,k] |= pixels.T.astype(bool)
assert truth.sum() == 3785 and len(tumors)==1
print("Reference checked", truth.sum(),flush=True)
pred = nib.load(root / "cpu-v2/lesion.nii.gz")
assert pred.shape == ct.shape and np.allclose(pred.affine, ct.affine)
mask = np.asarray(pred.dataobj)>0
labels, count = ndimage.label(mask,np.ones((3,3,3)))
matched = set(np.unique(labels[truth])) - {0}
intersection = int(mask[truth].sum())
canonical = nib.as_closest_canonical(nib.Nifti1Image(truth.astype("u1"), ct.affine))
display = nib.as_closest_canonical(pred)
display_labels, _ = ndimage.label(np.asarray(display.dataobj)>0, np.ones((3,3,3)))
overlaps = np.bincount(display_labels[np.asarray(canonical.dataobj)>0], minlength=count+1)[1:]
stats = dict(viewer_overlap_voxels=overlaps.tolist(), reference_voxels=int(truth.sum()), predicted_voxels=int(mask.sum()),
             overlap=intersection, candidates=count, detected=bool(matched),
             false_alarms=count-len(matched), dice=2*intersection/int(mask.sum()+truth.sum()))
print(stats)
(root / "cpu-v2/comparison.json").write_text(json.dumps(stats,indent=2))
