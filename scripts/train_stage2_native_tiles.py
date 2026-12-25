"""Fine-tune the native-tile candidate on native CT pixels from training cases."""
import json
from collections import defaultdict

import cv2
import numpy as np
import torch

from compare_stage2_context import DATA, OUTPUT, SEED, WEIGHTS, train
from evaluate_stage2_native_tiles import tile_starts
from fine_tune_stage2 import case_id
from models.unet import AttentionUNet
from inference import get_largest_connected_component


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)
    device = torch.device("cuda")
    torch.manual_seed(SEED)
    torch.set_num_threads(2)
    liver, lesion = [AttentionUNet(in_channels=1, out_channels=1).to(device).eval() for _ in range(2)]
    for model, name in ((liver,"unet_liver_stage1_best"), (lesion,"unet_lesion_stage2_best")):
        model.load_state_dict(torch.load(WEIGHTS / (name + ".pth"), map_location=device, weights_only=True))
    groups = defaultdict(list)
    for path in sorted((DATA / "train").glob("*_mask.npy")):
        groups[case_id(path)].append(path)
    val_ids = {case_id(p) for p in (DATA / "val").glob("*_mask.npy")}
    if not groups or val_ids.intersection(groups):
        raise ValueError("Training cases missing or shared with validation")
    samples = []
    manifest = []
    # Sample equally by patient. Keep natural lesion prevalence within each liver ROI.
    for case, paths in sorted(groups.items()):
        for idx in rng.choice(len(paths), min(32, len(paths)), replace=False):
            path = paths[idx]
            mask = np.load(path) == 2
            image = np.load(path.with_name(path.name.replace("_mask", "_ct")))
            downsized = cv2.resize(image, (256,256), interpolation=cv2.INTER_AREA)
            with torch.inference_mode():
                logits = liver(torch.from_numpy(downsized[None,None]).to(device))
            support = get_largest_connected_component(logits[0,0].cpu().numpy() > 0)
            support = cv2.resize(support.astype(np.uint8), image.shape[::-1], interpolation=cv2.INTER_NEAREST)
            ys, xs = np.nonzero(support)
            if ys.size == 0:
                continue
            y = int(rng.choice(tile_starts(ys, image.shape[0])))
            x = int(rng.choice(tile_starts(xs, image.shape[1])))
            image = (image[y:y+256,x:x+256] * support[y:y+256,x:x+256]).copy()
            target = mask[y:y+256,x:x+256].astype(np.float32)
            samples.append((image[None], target[None]))
            manifest.append([path.name, y, x, int(target.sum())])
    print("Training on", len(samples), "native tiles", flush=True)
    train(lesion, samples, device)
    torch.save(lesion.cpu().state_dict(), OUTPUT / "native_trained.pth")
    (OUTPUT / "native_training.json").write_text(json.dumps(manifest))


if __name__ == "__main__":
    main()
