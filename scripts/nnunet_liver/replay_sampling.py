"""Replay tumor-forced spatial augmentation on one real TRAIN patient.

Uses exact saved plans, official reader/preprocessor/class locations and official
spatial transform. Counts union visibility of >2-voxel, <1mL reference regions.
Not a historical-batch replay or a model-quality evaluation.
"""
import gc
import json
import shutil
import tempfile
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import torch
from acvl_utils.cropping_and_padding.bounding_boxes import crop_and_pad_nd
from scipy.ndimage import label
from nnunetv2.preprocessing.preprocessors.default_preprocessor import DefaultPreprocessor
from nnunetv2.training.dataloading.data_loader import nnUNetDataLoader
from nnunetv2.training.nnUNetTrainer.nnUNetTrainer import nnUNetTrainer
from nnunetv2.utilities.plans_handling.plans_handler import PlansManager

from lesion_sampling import balanced_tumor_locations

ROOT = Path(__file__).resolve().parents[2]


def main():
    torch.set_num_threads(2)
    out = ROOT/'reports/nnunet_liver'
    key = 'LITS_046'
    split = json.loads((out/'splits_final.json').read_text())[0]
    assert key in split['train'] and key not in split['val']
    model = next((out/'fold0_completed').rglob('plans.json')).parent
    pm = PlansManager(str(model/'plans.json'))
    cm = pm.get_configuration('3d_fullres')
    dataset = json.loads((model/'dataset.json').read_text())
    with tempfile.TemporaryDirectory(prefix='sampling_replay_') as tmp:
        paths = []
        with ZipFile(ROOT/'30GB_Dataset_Part1.zip') as archive:
            members = {Path(n).name:n for n in archive.namelist()}
            for prefix in ('volume', 'segmentation'):
                name = f'{prefix}-46.nii'
                path = Path(tmp)/name
                with archive.open(members[name]) as source, path.open('wb') as target:
                    shutil.copyfileobj(source, target)
                paths.append(str(path))
        data, seg, properties = DefaultPreprocessor(verbose=False).run_case(
            [paths[0]], paths[1], pm, cm, dataset)
        print('Exact preprocessing complete', seg.shape, flush=True)
        del data
        gc.collect()
    regions, n = label(seg[0] == 2)
    sizes = np.bincount(regions.ravel(), minlength=n+1)
    small_ids = np.flatnonzero((sizes > 2) & (sizes*np.prod(cm.spacing)/1000 < 1))
    small_ids = small_ids[small_ids > 0]
    small = np.where(np.isin(regions, small_ids), regions, 0).astype(np.int16)
    del regions
    original = properties['class_locations'][2]
    mixed = balanced_tumor_locations(seg, original)
    # Get the exact trainer's augmentation patch and spatial settings, no network.
    trainer = object.__new__(nnUNetTrainer)
    trainer.configuration_manager = cm
    trainer.print_to_log_file = lambda *args, **kwargs:None
    rotation, dummy, initial, mirrors = trainer.configure_rotation_dummyDA_mirroring_and_inital_patch_size()
    transform = trainer.get_training_transforms(tuple(cm.patch_size), rotation, None, mirrors, dummy,
                                               use_mask_for_norm=[False], foreground_labels=[1, 2]).transforms[0]
    loader = object.__new__(nnUNetDataLoader)
    loader.need_to_pad = np.asarray(initial)-np.asarray(cm.patch_size)
    loader.patch_size = np.asarray(initial)
    loader.has_ignore = False
    loader.annotated_classes_key = (-1, 0, 1, 2)
    target = np.stack((seg[0], small))
    result = dict(case=key, scope='Exact preprocessing; tumor-forced patches; spatial augmentation only',
                  small_regions=len(small_ids), postprocessed_regions=n,
                  draws_per_policy=64, native_replay_not_historical=True)
    for name, centers in [('default', original), ('balanced', mixed)]:
        np.random.seed(2026)
        torch.manual_seed(2026)
        before = after = 0
        initial_hits = np.zeros(n+1, dtype=int)
        augmented_hits = np.zeros(n+1, dtype=int)
        for _ in range(64):
            lower, upper = loader.get_bbox(seg.shape[1:], True, {2: centers})
            bbox = [[a, b] for a, b in zip(lower, upper)]
            crop = crop_and_pad_nd(target, bbox, -1)
            before += bool((crop[1] > 0).any())
            initial_hits[np.unique(crop[1][crop[1] > 0])] += 1
            transformed = transform(image=torch.zeros((1, *initial), dtype=torch.float32),
                                    segmentation=torch.from_numpy(crop))
            after += bool((transformed['segmentation'][1] > 0).any())
            ids = torch.unique(transformed['segmentation'][1]).cpu().numpy().astype(int)
            augmented_hits[ids[ids > 0]] += 1
        result[name] = dict(small_present_in_initial_patch=before, small_present_after_spatial_augmentation=after,
                            per_small_region_initial_hits={str(i):int(initial_hits[i]) for i in small_ids},
                            per_small_region_augmented_hits={str(i):int(augmented_hits[i]) for i in small_ids},
                            total_small_region_augmented_hits=int(augmented_hits.sum()))
        print(name, result[name], flush=True)
    (out/'sampling_real_replay.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
