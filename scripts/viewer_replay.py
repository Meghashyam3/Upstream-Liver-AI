"""Run from the repository root with TEST_BUILD pointing to the previous static export."""
import os
import subprocess
from pathlib import Path

import nibabel as nib
import numpy as np


def read(filename):
    return nib.as_closest_canonical(nib.load(Path("reports/cpu10") / filename))


def main():
    original = os.environ["TEST_BUILD"]
    ct = read("volume-10.nii")
    mask = read("masked.nii.gz")
    if ct.shape != (512, 512, 501) or mask.shape != ct.shape or not np.allclose(ct.affine, mask.affine):
        raise ValueError("Expected a matching Volume-10 CT and saved mask")
    # Replay only the lesion footprint. Both overlay bits are set for those voxels.
    pixels = np.asarray(ct.dataobj, dtype="<i2").tobytes(order="F")
    layers = ((np.asarray(mask.dataobj) > 0).astype("u1") * 3).tobytes(order="F")
    payload = pixels + layers
    for build in (original, None, original):
        env = dict(os.environ, LITS_RAW="1")
        env.pop("TEST_BUILD")
        if build:
            env["TEST_BUILD"] = build
        print("Original" if build else "Preview", flush=True)
        subprocess.run(["node", "web/perf-test.mjs"], env=env, input=payload, check=True)


if __name__ == "__main__":
    main()
