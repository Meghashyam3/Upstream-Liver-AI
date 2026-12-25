"""Experimental nnU-Net 2.6.2 trainer: change tumor centers only.

Not enabled by existing notebooks. Use a separate experiment/output identifier;
do not silently resume a completed baseline with a changed sampling policy.
Install lesion_sampling.py alongside this file when registering this trainer.
"""
from nnunetv2.training.nnUNetTrainer.nnUNetTrainer import nnUNetTrainer
try:
    from .lesion_sampling import LesionBalancedDataset
except ImportError:
    # Direct import from the project during local diagnostic checks.
    from lesion_sampling import LesionBalancedDataset


class nnUNetTrainerLesionBalanced(nnUNetTrainer):
    def get_tr_and_val_datasets(self):
        train, validation = super().get_tr_and_val_datasets()
        if self.label_manager.has_regions or self.label_manager.has_ignore_label:
            raise ValueError('This sampler requires mutually exclusive 0/1/2 labels without ignore regions')
        return LesionBalancedDataset(train), validation
