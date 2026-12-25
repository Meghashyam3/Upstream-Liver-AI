"""Regression: serialize losses from the real nnU-Net epoch logger safely."""
import json
import tempfile
from pathlib import Path

import numpy as np
from nnunetv2.training.nnUNetTrainer.nnUNetTrainer import nnUNetTrainer
from nnunetv2.training.logging.nnunet_logger import nnUNetLogger

from pilot_sampling_train import logged_losses, write_report


def main():
    trainer = object.__new__(nnUNetTrainer)
    trainer.is_ddp = False
    trainer.current_epoch = 0
    trainer.logger = nnUNetLogger()
    trainer.on_train_epoch_end([{'loss':np.asarray(.8, dtype=np.float32)},
                                {'loss':np.asarray(.6, dtype=np.float32)}])
    trainer.logger.log('val_losses', np.float32(.75), 0)
    try:
        json.dumps(trainer.logger.my_fantastic_logging['train_losses'])
    except TypeError:
        reproduced_original_failure = True
    else:
        raise AssertionError('Expected the original float32 JSON failure')
    report = dict(status='passed', completed_epochs=1,
                  train_losses=logged_losses(trainer, 'train_losses'),
                  val_losses=logged_losses(trainer, 'val_losses'))
    with tempfile.TemporaryDirectory(prefix='pilot_report_check_') as tmp:
        path = Path(tmp)/'pilot_report.json'
        write_report(path, report)
        assert json.loads(path.read_text()) == report
        previous = path.read_bytes()
        try:
            write_report(path, {'loss':float('nan')})
        except ValueError:
            pass
        else:
            raise AssertionError('Non-finite report should fail')
        assert path.read_bytes() == previous
    print('PASS: original failure reproduced; real epoch losses serialize; failed writes preserve report.')


if __name__ == '__main__':
    main()
