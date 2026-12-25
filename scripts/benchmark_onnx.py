"""Export and compare segmentation runtimes on synthetic and cached, windowed CT volumes.

Install onnx, onnxruntime and psutil in the project venv. Run from the project root:
python scripts/benchmark_onnx.py data/cache/scan_2_visuals.npz data/cache/scan_3_visuals.npz data/cache/scan_13_visuals.npz
"""
import argparse
import json
import multiprocessing as mp
import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
WEIGHTS = ROOT / "weights"
STAGES = ("unet_liver_stage1_best", "unet_lesion_stage2_best")


def segmenter(name):
    import torch
    from models.unet import AttentionUNet
    model = AttentionUNet(in_channels=1, out_channels=1).eval()
    model.load_state_dict(torch.load(WEIGHTS / f"{name}.pth", map_location="cpu", weights_only=True))
    return model


def export():
    import torch
    import onnx
    torch.set_num_threads(2)
    for name in STAGES:
        target = WEIGHTS / f"{name}.onnx"
        with tempfile.TemporaryDirectory(dir=WEIGHTS) as folder:
            path = Path(folder) / target.name
            torch.onnx.export(segmenter(name), torch.zeros(1, 1, 256, 256), str(path),
                              input_names=["image"], output_names=["logits"], opset_version=17,
                              dynamic_axes={"image": {0: "batch"}, "logits": {0: "batch"}},
                              dynamo=False, external_data=False)
            onnx.checker.check_model(str(path))
            os.replace(path, target)
        print("Exported", target.name, flush=True)


class OnnxSegmenter:
    def __init__(self, name):
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(WEIGHTS / f"{name}.onnx"), options,
                                            providers=["CPUExecutionProvider"])

    def __call__(self, tensor):
        import torch
        logits, = self.session.run(["logits"], {"image": tensor.numpy()})
        return torch.from_numpy(logits)


def run(runtime, source, folder):
    import psutil
    import torch
    from classifier import LesionClassifier
    from inference import run_volume_inference_service
    torch.set_num_threads(2)
    build = segmenter if runtime == "torch" else OnnxSegmenter
    models = [build(name) for name in STAGES]
    classifier = LesionClassifier().eval()
    classifier.load_state_dict(torch.load(WEIGHTS / "lesion_classifier_best.pth", map_location="cpu", weights_only=True))
    if source:
        with np.load(source) as cache:
            volume = cache["volume_hu"].astype(np.float32, copy=False)
    else:
        volume = np.random.default_rng(42).random((3, 256, 256), dtype=np.float32)
    device = torch.device("cpu")
    run_volume_inference_service(volume[:1], *models, classifier, device, batch_size=2)
    start = time.perf_counter()
    cpu_start = time.process_time()
    result = run_volume_inference_service(volume, *models, classifier, device, batch_size=2)
    metrics = dict(seconds=time.perf_counter()-start, cpu_seconds=time.process_time()-cpu_start,
                   slices=len(volume), suspicious_slices=result["suspicious_slices"],
                   classification=result["classification"], confidence=result["confidence"])
    metrics["peak_process_mib"] = psutil.Process().memory_info().peak_wset / 2**20
    for key in ("liver", "lesion"):
        np.save(folder / f"{runtime}_{key}.npy", result[f"{key}_mask_volume"].astype(bool))
    (folder / f"{runtime}.json").write_text(json.dumps(metrics))
    print(runtime, Path(source).name if source else "synthetic", round(metrics["seconds"], 2), flush=True)


def main():
    from scipy.ndimage import label
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("caches", nargs="*", type=Path)
    args = parser.parse_args()
    export()
    report = {"threads": 2, "batch_size": 2, "runs_per_runtime_per_case": 1, "cases": []}
    for source in [None, *args.caches]:
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            row = {"input": str(source) if source else "synthetic"}
            for runtime in ("torch", "onnx"):
                proc = mp.Process(target=run, args=(runtime, source, folder))
                proc.start()
                proc.join()
                if proc.exitcode:
                    raise RuntimeError(f"{runtime} failed with exit code {proc.exitcode}")
                row[runtime] = json.loads((folder / f"{runtime}.json").read_text())
            for key in ("liver", "lesion"):
                a, b = (np.load(folder / f"{rt}_{key}.npy") for rt in ("torch", "onnx"))
                total = int(a.sum() + b.sum())
                row[key] = {"dice": 2 * int((a & b).sum()) / total if total else 1.,
                            "different_voxels": int(np.count_nonzero(a != b))}
                if key == "lesion":
                    row[key]["components_6_connected"] = [int(label(mask)[1]) for mask in (a,b)]
            report["cases"].append(row)
            path = ROOT / "reports" / "onnx_cpu_benchmark.json"
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
