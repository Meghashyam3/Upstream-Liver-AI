"""Compare liver-lesion contrast and size on the same 2D grid used for training."""
import json

import cv2
import numpy as np

from fine_tune_stage2 import ROOT, case_id

KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17))


def main():
    rows = []
    for split in ("train", "val"):
        for path in sorted((ROOT / "data/processed" / split).glob("*_mask.npy")):
            case = case_id(path)
            if split == "val" and case not in (5,45):
                continue
            mask = np.load(path)
            if not np.any(mask == 2):
                continue
            image = cv2.resize(np.load(path.with_name(path.name.replace("_mask", "_ct"))), (256,256),
                               interpolation=cv2.INTER_AREA)
            reduced = cv2.resize(mask, (256,256), interpolation=cv2.INTER_NEAREST)
            count, components, stats, _ = cv2.connectedComponentsWithStats(
                np.uint8(reduced == 2), connectivity=8)
            for index in range(1,count):
                component = components == index
                ring = (cv2.dilate(component.astype(np.uint8), KERNEL) > 0) & (reduced == 1)
                if not ring.any():
                    continue
                contrast = 300 * (float(np.median(image[component])) - float(np.median(image[ring])))
                rows.append(dict(split=split, case=case, slice=path.stem, area=int(stats[index,4]),
                                 contrast_windowed_hu=contrast))
    directory = ROOT / "reports/stage2_context"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "training_contrast.json").write_text(json.dumps(rows))
    for name, group in (("train", [r for r in rows if r["split"]=="train"]),
                        *((str(i), [r for r in rows if r["case"]==i]) for i in (5,45))):
        print(name, len(group), "slice components; contrast quartiles",
              np.percentile([r["contrast_windowed_hu"] for r in group], [25,50,75]), flush=True)


if __name__ == "__main__":
    main()
