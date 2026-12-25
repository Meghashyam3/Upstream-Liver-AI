"""Test whether native pixels recover the two known misses with oracle-centered tiles."""
import json

import numpy as np
import torch

from fine_tune_stage2 import ROOT, WEIGHTS
from models.unet import AttentionUNet


def main():
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = AttentionUNet(in_channels=1, out_channels=1).to(device).eval()
    model.load_state_dict(torch.load(WEIGHTS / "unet_lesion_stage2_best.pth",
                                     weights_only=True, map_location=device))
    report = {}
    for case in (5, 45):
        rows = []
        for path in sorted((ROOT / "data/processed/val").glob(f"vol_{case:03d}_*_mask.npy")):
            target = np.load(path)
            if not (target == 2).any():
                continue
            image = np.load(path.with_name(path.name.replace("_mask", "_ct")))
            # Annotations supply both liver support and tile location. This is diagnostic only.
            image = image * (target > 0)
            ys, xs = np.nonzero(target == 2)
            y = int(np.clip((ys.min()+ys.max())//2 - 128, 0, image.shape[0]-256))
            x = int(np.clip((xs.min()+xs.max())//2 - 128, 0, image.shape[1]-256))
            tile = image[y:y+256, x:x+256]
            reference = target[y:y+256, x:x+256] == 2
            with torch.inference_mode():
                probs = model(torch.from_numpy(tile[None,None]).to(device)).sigmoid()[0,0].cpu().numpy()
            support = target[y:y+256, x:x+256] > 0
            center = np.median(tile[support])
            reflected = np.where(support, np.clip(2 * center - tile, 0, 1), 0)
            with torch.inference_mode():
                inv = model(torch.from_numpy(reflected[None,None]).to(device)).sigmoid()[0,0].cpu().numpy()
            rows.append(dict(slice=path.stem, reference=int(reference.sum()),
                             reflected_overlap=int(((inv > 0.5) & reference).sum()),
                             overlap=int(((probs > 0.5) & reference).sum()), peak=float(probs[reference].max())))
        report[case] = rows
        print(case, sum(r["overlap"] for r in rows), sum(r["reference"] for r in rows),
              max(r["peak"] for r in rows))
    (ROOT / "reports/stage2_context").mkdir(parents=True, exist_ok=True)
    (ROOT / "reports/stage2_context/native_tile_probe.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
