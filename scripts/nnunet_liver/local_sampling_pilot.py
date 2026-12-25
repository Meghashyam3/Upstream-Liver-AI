"""Two-patient GPU engineering pilot, NOT a model-quality training experiment."""
import gc
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'reports/nnunet_liver/sampling_pilot_local'


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    os.environ.update(nnUNet_raw=str(OUT/'raw'), nnUNet_preprocessed=str(OUT/'preprocessed'),
                      nnUNet_results=str(OUT/'results'), nnUNet_compile='false', nnUNet_n_proc_DA='0')
    import numpy as np
    import torch
    from nnunetv2.preprocessing.preprocessors.default_preprocessor import DefaultPreprocessor
    from nnunetv2.training.dataloading.nnunet_dataset import nnUNetDatasetBlosc2
    from nnunetv2.training.dataloading.data_loader import nnUNetDataLoader
    from nnUNetTrainerLesionBalanced import nnUNetTrainerLesionBalanced
    from lesion_sampling import LesionBalancedDataset

    torch.set_num_threads(2)
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA GPU required for this engineering check')
    np.random.seed(2026)
    torch.manual_seed(2026)
    model = next((ROOT/'reports/nnunet_liver/fold0_completed').rglob('plans.json')).parent
    plans = json.loads((model/'plans.json').read_text())
    dataset_json = json.loads((model/'dataset.json').read_text())
    split = json.loads((ROOT/'reports/nnunet_liver/splits_final.json').read_text())[0]
    keys = ['LITS_000', 'LITS_046']
    assert set(keys) <= set(split['train']) and not set(keys) & set(split['val'])
    prepared = OUT/'preprocessed'/plans['dataset_name']
    data_folder = prepared/plans['configurations']['3d_fullres']['data_identifier']
    data_folder.mkdir(parents=True, exist_ok=True)
    for name in ('plans.json', 'dataset.json'):
        shutil.copy2(model/name, prepared/('nnUNetPlans.json' if name == 'plans.json' else name))
    report = dict(scope='GPU engineering smoke test only; 2 Fold-0 train patients; no validation quality claim',
                  train_keys=keys, microbatch=1, original_global_batch=2, training_steps=20,
                  patch_size=plans['configurations']['3d_fullres']['patch_size'],
                  gpu=torch.cuda.get_device_name(0), torch_version=str(torch.__version__), status='preparing')
    path = OUT/'pilot_report.json'
    def save():
        path.write_text(json.dumps(report, indent=2))
    save()
    trainer = nnUNetTrainerLesionBalanced(plans, '3d_fullres', 0, dataset_json, torch.device('cuda'))
    with ZipFile(ROOT/'30GB_Dataset_Part1.zip') as archive:
        members = {Path(n).name:n for n in archive.namelist()}
        for key in keys:
            if (data_folder/(key+'.pkl')).exists() and (data_folder/(key+'_seg.b2nd')).exists() and (data_folder/(key+'.b2nd')).exists():
                continue
            with tempfile.TemporaryDirectory(prefix='sampling_pilot_') as tmp:
                paths = []
                for prefix in ('volume', 'segmentation'):
                    name = f'{prefix}-{int(key.split("_")[1])}.nii'
                    local = Path(tmp)/name
                    with archive.open(members[name]) as source, local.open('wb') as target:
                        shutil.copyfileobj(source, target)
                    paths.append(str(local))
                DefaultPreprocessor(verbose=False).run_case_save(str(data_folder/key), [paths[0]], paths[1],
                     trainer.plans_manager, trainer.configuration_manager, dataset_json)
            gc.collect()
            print('Prepared', key, flush=True)
    trainer.initialize()
    rotation, dummy, initial, mirrors = trainer.configure_rotation_dummyDA_mirroring_and_inital_patch_size()
    transforms = trainer.get_training_transforms(trainer.configuration_manager.patch_size, rotation,
        trainer._get_deep_supervision_scales(), mirrors, dummy, use_mask_for_norm=[False], foreground_labels=[1, 2])
    base = nnUNetDatasetBlosc2(str(data_folder), keys)
    balanced = LesionBalancedDataset(base)
    # Batch 1 is solely a 6GB hardware smoke test. Force foreground for exercised
    # sampler paths; do not interpret this as baseline-equivalent training.
    loader = nnUNetDataLoader(balanced, 1, initial, trainer.configuration_manager.patch_size,
          trainer.label_manager, oversample_foreground_percent=1, transforms=transforms)
    report.update(status='training', losses=[], step_seconds=[])
    save()
    trainer.network.train()
    torch.cuda.reset_peak_memory_stats()
    try:
        for step in range(20):
            start = time.monotonic()
            output = trainer.train_step(next(loader))
            torch.cuda.synchronize()
            loss = float(output['loss'])
            if not np.isfinite(loss):
                raise FloatingPointError('Non-finite training loss')
            report['losses'].append(loss)
            report['step_seconds'].append(time.monotonic()-start)
            save()
            print(f'Step {step+1}/20 loss={loss:.4f}', flush=True)
        report.update(status='passed', completed_steps=len(report['losses']),
            peak_gpu_allocated_mib=torch.cuda.max_memory_allocated()/2**20,
            peak_gpu_reserved_mib=torch.cuda.max_memory_reserved()/2**20,
            cached_sampling_cases=list(balanced.cache), weights_saved=False,
            next_step='Full-data Kaggle pilot with original batch 2; not proof of better detection')
    except Exception as exc:
        report.update(status='failed', error=repr(exc), completed_steps=len(report['losses']))
        raise
    finally:
        save()
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
