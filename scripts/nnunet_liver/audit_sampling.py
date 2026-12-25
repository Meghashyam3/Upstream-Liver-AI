"""Measure native-mask tumor-center allocation on Fold 0 TRAIN patients only.

This audits selection bias, not historical batches or post-augmentation visibility.
Original masks are used because the Kaggle preprocessed training input is not local.
"""
import gc
import json
import shutil
import tempfile
from pathlib import Path
from zipfile import ZipFile

import nibabel as nib
import numpy as np
from scipy.ndimage import find_objects, label

from lesion_sampling import balanced_tumor_locations

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'reports/nnunet_liver/sampling_audit.json'


def profile(mask, spacing):
    # Restrict component analysis to the tumor bounding box. This changes no
    # component sizes/probabilities, and avoids labeling huge empty CT borders.
    tumor = mask == 2
    if not tumor.any():
        return dict(regions=[], tumor_voxels=0)
    bounds = []
    for axis in range(3):
        present = np.flatnonzero(tumor.any(axis=tuple(i for i in range(3) if i != axis)))
        bounds.append(slice(int(present[0]), int(present[-1])+1))
    seg = np.array(mask[tuple(bounds)], dtype=np.uint8, order='C')[None]
    del tumor
    regions, n = label(seg[0] == 2)
    sizes = np.bincount(regions.ravel(), minlength=n + 1)[1:]
    if not n:
        return dict(regions=[], tumor_voxels=0)
    coords = np.argwhere(seg[0] == 2)
    rng = np.random.RandomState(1234)
    # Same class-coordinate budget as pinned nnU-Net; tumor class only.
    budget = max(min(10000, len(coords)), int(np.ceil(len(coords) * .01)))
    coords = coords[rng.choice(len(coords), budget, replace=False)]
    original = np.column_stack((np.zeros(len(coords), dtype=np.int64), coords))
    balanced = balanced_tumor_locations(seg, original)
    old_counts = np.bincount(regions[tuple(original[:, 1:].T)], minlength=n + 1)[1:]
    new_counts = np.bincount(regions[tuple(balanced[:, 1:].T)], minlength=n + 1)[1:]
    rows = []
    for i, size in enumerate(sizes):
        rows.append(dict(id=i+1, voxels=int(size), ml=float(size * np.prod(spacing) / 1000),
                         native_voxel_share=float(size / sizes.sum()),
                         default_center_share=float(old_counts[i] / len(original)),
                         balanced_center_share=float(new_counts[i] / len(balanced))))
    return dict(regions=rows, tumor_voxels=int(sizes.sum()))


def summarize(cases):
    groups = {'fragments_1_2_voxels': lambda r:r['voxels'] <= 2,
              'small_under_1ml_over_2voxels': lambda r:r['voxels'] > 2 and r['ml'] < 1,
              'at_least_1ml': lambda r:r['ml'] >= 1}
    positive = [c for c in cases.values() if c['tumor_voxels']]
    result = {}
    for name, accept in groups.items():
        selected = [r for c in positive for r in c['regions'] if accept(r)]
        result[name] = dict(regions=len(selected),
            mean_case_tumor_center_share_default=sum(sum(r['default_center_share'] for r in c['regions'] if accept(r)) for c in positive)/len(positive),
            mean_case_tumor_center_share_balanced=sum(sum(r['balanced_center_share'] for r in c['regions'] if accept(r)) for c in positive)/len(positive),
            mean_per_region_center_share_default=float(np.mean([r['default_center_share'] for r in selected])) if selected else None,
            mean_per_region_center_share_balanced=float(np.mean([r['balanced_center_share'] for r in selected])) if selected else None,
            regions_with_no_default_center=sum(r['default_center_share'] == 0 for r in selected),
            regions_with_no_balanced_center=sum(r['balanced_center_share'] == 0 for r in selected))
    return result


def main():
    split = json.loads((OUT.parent/'splits_final.json').read_text())[0]
    assert not set(split['train']) & set(split['val'])
    cases = json.loads(OUT.read_text())['cases'] if OUT.exists() else {}
    with ZipFile(ROOT/'30GB_Dataset_Part1.zip') as archive:
        members = {Path(n).name:n for n in archive.namelist() if Path(n).name.startswith('segmentation-') and n.endswith('.nii')}
        for key in split['train']:
            if key in cases:
                continue
            name = members[f'segmentation-{int(key.split("_")[1])}.nii']
            with tempfile.TemporaryDirectory(prefix='liver_sampling_') as tmp:
                path = Path(tmp)/'mask.nii'
                with archive.open(name) as source, path.open('wb') as target:
                    shutil.copyfileobj(source, target)
                image = nib.load(path)
                cases[key] = profile(np.asanyarray(image.dataobj), image.header.get_zooms()[:3])
                del image
            report = dict(scope='Fold 0 training patients; native-space masks; tumor-center selection only',
                          limitations=['Not historical batch counts', 'Not exact resampled Kaggle coordinates',
                                       'Not final patch or post-augmentation exposure; neighboring lesions may share patches'],
                          cases=cases)
            if len(cases) == len(split['train']):
                report['summary'] = summarize(cases)
            OUT.write_text(json.dumps(report, indent=2))
            print(f'{len(cases)}/{len(split["train"])} {key}: {len(cases[key]["regions"])} regions', flush=True)
            gc.collect()


if __name__ == '__main__':
    main()
