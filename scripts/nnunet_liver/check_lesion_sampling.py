"""Controlled checks against the pinned nnU-Net loader and augmentation pipeline."""
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import torch
from nnunetv2.training.dataloading.data_loader import nnUNetDataLoader
from nnunetv2.training.nnUNetTrainer.nnUNetTrainer import nnUNetTrainer
from nnunetv2.utilities.label_handling.label_handling import LabelManager

from lesion_sampling import LesionBalancedDataset, balanced_tumor_locations
from nnUNetTrainerLesionBalanced import nnUNetTrainerLesionBalanced


class ToyDataset:
    identifiers = ['training_case']

    def __init__(self):
        self.seg = np.zeros((1, 80, 80, 80), dtype=np.int16)
        self.seg[:, 10:13, 10:13, 10:13] = 2
        self.seg[:, 48:68, 48:68, 48:68] = 2
        # An extra channel tracks small-lesion survival through the SAME transforms.
        self.seg = np.concatenate((self.seg, np.zeros_like(self.seg)))
        self.seg[1, 10:13, 10:13, 10:13] = 1
        coords = np.argwhere(self.seg[0] == 2)
        self.properties = {'class_locations': {2: np.column_stack((np.zeros(len(coords), dtype=int), coords))}}
        self.data = np.zeros((1, 80, 80, 80), dtype=np.float32)

    def load_case(self, identifier):
        return self.data, self.seg, None, self.properties


def main():
    torch.set_num_threads(2)
    base = ToyDataset()
    original = base.properties['class_locations'][2].copy()
    mixed = balanced_tumor_locations(base.seg, original)
    assert np.array_equal(mixed, balanced_tumor_locations(base.seg, original))
    assert np.all(base.seg[0][tuple(mixed[:, 1:].T)] == 2)
    default_share = float(np.mean(original[:, 1] < 20))
    balanced_share = float(np.mean(mixed[:, 1] < 20))
    assert balanced_share > default_share * 20
    empty = np.empty((0, 4), dtype=int)
    assert balanced_tumor_locations(np.zeros_like(base.seg), empty).size == 0
    fragments = np.zeros((1, 8, 8, 8), dtype=np.int16)
    fragments[0, 1, 1, 1] = 2
    fragment_center = np.array([[0, 1, 1, 1]])
    assert np.array_equal(balanced_tumor_locations(fragments, fragment_center), fragment_center)
    wrapped = LesionBalancedDataset(base)
    _ = wrapped.load_case('training_case')
    assert np.array_equal(base.properties['class_locations'][2], original)
    assert issubclass(nnUNetTrainerLesionBalanced, nnUNetTrainer)
    manager = LabelManager({'background': 0, 'liver': 1, 'tumor': 2}, None)
    trainer = object.__new__(nnUNetTrainerLesionBalanced)
    trainer.label_manager = manager
    validation = ToyDataset()
    with patch.object(nnUNetTrainer, 'get_tr_and_val_datasets', return_value=(base, validation)):
        train_dataset, validation_dataset = trainer.get_tr_and_val_datasets()
    assert isinstance(train_dataset, LesionBalancedDataset)
    assert validation_dataset is validation
    output = {}
    for name, dataset in [('default', base), ('balanced', wrapped)]:
        np.random.seed(2026)
        torch.manual_seed(2026)
        transforms = nnUNetTrainer.get_training_transforms(
            (32, 32, 32), (-np.pi/6, np.pi/6), None, (0, 1, 2), False,
            use_mask_for_norm=[False], foreground_labels=[1, 2])
        loader = nnUNetDataLoader(dataset, 1, (56, 56, 56), (32, 32, 32), manager,
                                 oversample_foreground_percent=1, transforms=transforms)
        visible = 0
        for _ in range(256):
            batch = next(loader)
            visible += bool((batch['target'][0, 1] > 0).any())
            assert torch.isfinite(batch['data']).all()
        output[name] = dict(draws=256, small_lesion_visible_after_augmentation=visible)
    assert output['balanced']['small_lesion_visible_after_augmentation'] > output['default']['small_lesion_visible_after_augmentation']
    output['center_share'] = dict(default=default_share, balanced=balanced_share)
    output['scope'] = 'Synthetic 27-voxel and 8000-voxel tumors; tumor-forced patches only. Not patient recall.'
    path = Path(__file__).resolve().parents[2]/'reports/nnunet_liver/sampling_checks.json'
    path.write_text(json.dumps(output, indent=2))
    print(json.dumps(output, indent=2))


if __name__ == '__main__':
    main()
