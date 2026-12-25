"""Research comparison in the common canonical grid."""
import numpy as np
from scipy import ndimage


def compare(original, reviewed, affine, unit, dismissed):
    if original.shape != reviewed.shape:
        raise ValueError("Mismatched revision geometry")
    original, reviewed = (a.astype(bool, copy=False) for a in (original, reviewed))
    left, right = (int(a.sum()) for a in (original, reviewed))
    common = int(np.count_nonzero(original & reviewed))
    scale = {"meter":1000, "mm":1, "micron":0.001}.get(unit)
    labels, n = ndimage.label(reviewed, structure=np.ones((3,3,3)))
    matched = np.unique(labels[original])
    return dict(lesion_dice=round(2*common/(left+right),6) if left+right else 1.,
                volume_change_ml=round((right-left)*abs(float(np.linalg.det(affine[:3,:3])))*scale**3/1000,6) if scale else None,
                voxels_added=right-common, voxels_removed=left-common,
                candidates_added=int(n-np.count_nonzero(matched)), candidates_dismissed=dismissed)


def scores(labels, findings, probabilities):
    if labels.shape != probabilities.shape:
        raise ValueError("Invalid probability dimensions")
    for f, box in zip(findings, ndimage.find_objects(labels), strict=True):
        values=probabilities[box][labels[box]==f["id"]]
        if not np.isfinite(values).all() or values.min()<0 or values.max()>1:
            raise ValueError("Invalid model scores")
        f.update(model_mean=round(float(values.mean()),5),
                 model_p90=round(float(np.percentile(values,90)),5))
