"""Score a trained fold's full-volume LiTS predictions on the original reference grids."""
import argparse
import json
from pathlib import Path

import nibabel as nib
import numpy as np
from scipy.ndimage import label
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_bipartite_matching


def measure(truth, prediction, voxel_ml=None):
    ref, nref = label(truth)
    pred, npred = label(prediction)
    overlap = truth & prediction
    matched = 0
    if overlap.any():
        edges = csr_matrix((np.ones(overlap.sum(),dtype=bool),
                           (ref[overlap]-1,pred[overlap]-1)),shape=(nref,npred))
        matched = int((maximum_bipartite_matching(edges,perm_type="column") >= 0).sum())
    denominator = int(truth.sum()+prediction.sum())
    overlapping_regions = int(np.unique(ref[overlap]).size) if overlap.any() else 0
    sizes = np.bincount(ref.ravel(), minlength=nref + 1)[1:]
    size_metrics = {}
    if voxel_ml is not None:
        small = sizes * voxel_ml < 1
        covered = np.unique(ref[overlap]) - 1
        size_metrics = dict(small_regions=int(small.sum()), small_regions_with_overlap=int(small[covered].sum()))
    return dict(reference_regions=nref,matched=matched,missed=nref-matched,false_positives=npred-matched,
                reference_regions_with_overlap=overlapping_regions,
                reference_regions_without_overlap=nref-overlapping_regions,
                overlapping_regions_unmatched=overlapping_regions-matched,
                reference_fragments_up_to_two_voxels=int(np.count_nonzero(sizes <= 2)),
                dice=2*int(overlap.sum())/denominator if denominator else None, **size_metrics)


def score_fold(prepared, prediction_dir, fold):
    keys=json.loads((prepared/"splits_final.json").read_text())[fold]["val"]
    rows={}
    for key in keys:
        truth=nib.load(prepared/"gt_segmentations"/(key+".nii.gz"))
        pred=nib.load(prediction_dir/(key+".nii.gz"))
        if truth.shape != pred.shape or not np.allclose(truth.affine,pred.affine,rtol=0,atol=1e-4):
            raise ValueError(f"Grid mismatch for {key}")
        voxel_ml = abs(np.linalg.det(truth.affine[:3, :3])) / 1000
        rows[key]=measure(np.asanyarray(truth.dataobj)==2,np.asanyarray(pred.dataobj)==2,voxel_ml)
    summary={k:sum(r[k] for r in rows.values()) for k in ("reference_regions","matched","missed","false_positives", "small_regions", "small_regions_with_overlap")}
    positive=[r["dice"] for r in rows.values() if r["reference_regions"]]
    summary.update(scans=len(rows),mean_positive_patient_dice=float(np.mean(positive)) if positive else None,
                   false_positives_per_scan=summary["false_positives"]/len(rows))
    result=dict(matching="6-connected regions, one-to-one, any voxel overlap",summary=summary,cases=rows)
    (prediction_dir/"lesion_metrics.json").write_text(json.dumps(result,indent=2))
    print(summary,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prepared",type=Path)
    parser.add_argument("prediction_dir",type=Path)
    parser.add_argument("fold",type=int,choices=range(5))
    args=parser.parse_args()
    score_fold(args.prepared,args.prediction_dir,args.fold)
