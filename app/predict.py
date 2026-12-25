"""One CPU inference per process so cancellation cannot kill another scan."""

import os
import json
import sys
from pathlib import Path

import nibabel as nib
import numpy as np
import torch

from totalseg_inference import predict_masked_lesions


def run(root):
    source = next(root.glob("scan.nii*"))

    def progress(stage):
        (root / "stage").write_text(stage)

    result = predict_masked_lesions(
        str(source), nib.load(source), torch.device("cpu"), progress,
        root/"scores.npy" if os.getenv("MODEL_SCORES")=="1" else None
    )
    for key in ("liver", "lesion"):
        np.save(root / key, result.pop(key + "_mask_volume"))
    (root / "result.json").write_text(json.dumps(result))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
