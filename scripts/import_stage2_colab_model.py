"""Verify and import the model downloaded from the Colab Drive run."""
import argparse
import hashlib
from pathlib import Path
import shutil
import sys

import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from models.unet import AttentionUNet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path, help="Downloaded stage2_tpu_candidate.pth")
    args = parser.parse_args()
    state = torch.load(args.checkpoint, map_location="cpu", weights_only=True)
    model = AttentionUNet(in_channels=1, out_channels=1)
    model.load_state_dict(state, strict=True)
    if any(not torch.isfinite(tensor).all() for tensor in state.values()):
        raise ValueError("Checkpoint contains non-finite weights")
    destination = ROOT / "weights" / "stage2_tpu_candidate.pth"
    with args.checkpoint.open("rb") as source, destination.open("xb") as target:
        shutil.copyfileobj(source, target)
    print(f"Imported {destination}")
    print(f"SHA-256 {hashlib.sha256(destination.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
