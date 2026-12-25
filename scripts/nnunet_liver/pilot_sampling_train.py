"""Fresh, one-epoch full-data sampling pilot. No baseline checkpoint is loaded."""
import argparse
import hashlib
import json
import os
import random
import shutil
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PilotComplete(Exception):
    pass


def write_report(path, report):
    """Keep the previous complete report if serialization or writing fails."""
    pending = path.with_suffix('.json.pending')
    pending.write_text(json.dumps(report, indent=2, allow_nan=False))
    pending.replace(path)


def logged_losses(trainer, key):
    # nnU-Net logs numpy.float32 scalars; the standard JSON encoder rejects them.
    return [float(value) for value in trainer.logger.my_fantastic_logging[key]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', type=Path, default=Path('/kaggle/input'))
    parser.add_argument('--output', type=Path, default=Path('/kaggle/working/lesion_sampling_pilot'))
    parser.add_argument('--hours', type=float, default=1)
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--session-epochs', type=int, default=1)
    args = parser.parse_args()
    if args.hours <= 0 or args.session_epochs < 1:
        raise ValueError('Hours and session epochs must be positive')
    markers = list(args.inputs.rglob('audit_signature.json'))
    if len(markers) != 1:
        raise ValueError('Attach exactly one completed LiTS preparation output')
    prepared = markers[0].parent
    signature = json.loads(markers[0].read_text())
    if signature['audit'] != digest(HERE/'audit.json') or signature['splits'] != digest(HERE/'splits_final.json'):
        raise ValueError('Preparation cohort/split differs from the reviewed experiment')
    if digest(prepared/'splits_final.json') != signature['splits']:
        raise ValueError('Prepared patient split differs')
    if args.output.exists():
        raise ValueError('Use a fresh output directory; do not overwrite a completed pilot')
    os.environ.update(nnUNet_raw='/tmp/lits_unused_raw', nnUNet_preprocessed=str(prepared.parent),
                      nnUNet_results=str(args.output/'results'), nnUNet_compile='false', nnUNet_n_proc_DA='0')
    import numpy as np
    import torch
    import nnunetv2
    from importlib.metadata import version
    if version('nnunetv2') != '2.6.2':
        raise RuntimeError('Use pinned nnunetv2==2.6.2')
    if not torch.cuda.is_available():
        raise RuntimeError('Select a Kaggle GPU before running')
    # Register explicit custom trainer for both current training and later loading.
    destination = Path(nnunetv2.__file__).parent/'training/nnUNetTrainer'
    for name in ('lesion_sampling.py', 'nnUNetTrainerLesionBalanced.py'):
        shutil.copy2(HERE/name, destination/name)
    from nnunetv2.run.run_training import get_trainer_from_args
    random.seed(2026)
    np.random.seed(2026)
    torch.manual_seed(2026)
    torch.set_num_threads(2)
    args.output.mkdir(parents=True)
    trainer = get_trainer_from_args('Dataset501_LiTSLiver', '3d_fullres', 0,
                                    trainer_name='nnUNetTrainerLesionBalanced', device=torch.device('cuda'))
    source_names = ('lesion_sampling.py', 'nnUNetTrainerLesionBalanced.py')
    if args.resume:
        reports = list(args.inputs.rglob('pilot_report.json'))
        if len(reports) != 1:
            raise ValueError('Attach exactly one previous lesion-balanced run output')
        previous = json.loads(reports[0].read_text())
        if (previous['signature'] != signature or previous['plans_sha256'] != digest(prepared/'nnUNetPlans.json')
                or previous['torch_version'] != str(torch.__version__)
                or any(previous['source_hashes'][name] != digest(HERE/name) for name in source_names)):
            raise ValueError('Previous run has a different split, plan, sampler, or PyTorch version')
        relative = Path(trainer.output_folder).relative_to(args.output)
        checkpoint = reports[0].parent/relative/'checkpoint_latest.pth'
        trainer.load_checkpoint(str(checkpoint))
        if not 0 < trainer.current_epoch < trainer.num_epochs:
            raise ValueError('Expected a partially trained checkpoint')
        best = checkpoint.with_name('checkpoint_best.pth')
        if best.is_file():
            shutil.copy2(best, Path(trainer.output_folder)/best.name)
    start_epoch = trainer.current_epoch
    print(f'Starting at completed epoch {start_epoch}', flush=True)
    trainer.save_every = 1
    deadline = time.monotonic()+args.hours*3600
    original_save = trainer.save_checkpoint
    def atomic_save(filename):
        target = Path(filename)
        pending = target.with_suffix('.pending')
        original_save(str(pending))
        pending.replace(target)
    trainer.save_checkpoint = atomic_save
    original_finish = trainer.on_epoch_end
    def finish():
        original_finish()
        # Default num_epochs remains 1000: do not compress the LR schedule.
        if trainer.current_epoch < trainer.num_epochs and (
                trainer.current_epoch - start_epoch >= args.session_epochs or time.monotonic() >= deadline):
            raise PilotComplete
    trainer.on_epoch_end = finish
    report = dict(scope='Full-data Fold-0 lesion-balanced training', start_epoch=start_epoch,
                  trainer='nnUNetTrainerLesionBalanced', seed=2026, status='running',
                  schedule_epochs=trainer.num_epochs, batch_size=trainer.configuration_manager.batch_size,
                  plans_sha256=digest(prepared/'nnUNetPlans.json'), signature=signature,
                  torch_version=str(torch.__version__), gpu=torch.cuda.get_device_name(),
                  source_hashes={n:digest(HERE/n) for n in ('pilot_sampling_train.py', 'lesion_sampling.py', 'nnUNetTrainerLesionBalanced.py')},
                  baseline_checkpoint_loaded=False, full_volume_validation_performed=False)
    path = args.output/'pilot_report.json'
    write_report(path, report)
    start = time.monotonic()
    torch.cuda.reset_peak_memory_stats()
    try:
        try:
            trainer.run_training()
        except PilotComplete:
            pass
        report.update(status='passed', completed_epochs=trainer.current_epoch,
                      seconds=time.monotonic()-start, peak_gpu_reserved_mib=torch.cuda.max_memory_reserved()/2**20,
                      peak_gpu_allocated_mib=torch.cuda.max_memory_allocated()/2**20,
                      train_losses=logged_losses(trainer, 'train_losses'),
                      val_losses=logged_losses(trainer, 'val_losses'))
        if not all(np.isfinite(report[k]).all() for k in ('train_losses', 'val_losses')):
            report.pop('train_losses')
            report.pop('val_losses')
            report['status'] = 'failed_nonfinite_loss'
            raise FloatingPointError('Pilot produced non-finite losses')
    except Exception as exc:
        report.update(status='failed', error=repr(exc), seconds=time.monotonic()-start)
        raise
    finally:
        cleanup_errors = []
        for loader in (trainer.dataloader_train, trainer.dataloader_val):
            if hasattr(loader, '_finish'):
                try:
                    loader._finish()
                except Exception as exc:
                    cleanup_errors.append(repr(exc))
        if cleanup_errors:
            report['cleanup_errors'] = cleanup_errors
        write_report(path, report)
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    main()
