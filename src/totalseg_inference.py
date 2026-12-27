"""Pretrained CT lesion inference with a strict predicted liver mask."""

import json
import os
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

import nibabel as nib
import numpy as np
import torch


@lru_cache(maxsize=2)
def load_predictor(folder, device, expected_labels):
    from nnunetv2.inference.predict_from_raw_data import nnUNetPredictor

    dataset = folder / "dataset.json"
    checkpoint = folder / "fold_0" / "checkpoint_final.pth"
    if not dataset.is_file() or not checkpoint.is_file():
        raise RuntimeError("The segmentation model files are missing. Check the worker model mounts.")
    if json.loads(dataset.read_text(encoding="utf-8"))["labels"] != dict(expected_labels):
        raise ValueError("The segmentation model has unexpected labels.")
    predictor = nnUNetPredictor(
        device=device, perform_everything_on_device=False, allow_tqdm=False,
    )
    predictor.initialize_from_trained_model_folder(str(folder), use_folds=(0,))
    return predictor


def predict_on_source_grid(predictor, source, scan, output, score_path=None):
    reader = predictor.plans_manager.image_reader_writer_class()
    image, properties = reader.read_images((str(source),))
    if not np.isfinite(image).all():
        raise ValueError("CT contains non-finite intensities.")
    labels = predictor.predict_single_npy_array(image, properties, None, None, score_path is not None)
    if score_path is not None:
        labels, channels = labels
        if type(reader).__name__ != "NibabelIOWithReorient":
            raise ValueError("Scoring requires the verified reorienting reader")
        canonical = nib.as_closest_canonical(scan)
        values = np.asarray(channels[1]).transpose(2,1,0)
        if values.shape != canonical.shape:
            raise ValueError("Score shape mismatch")
        native = nib.orientations.apply_orientation(values,nib.orientations.ornt_transform(
            nib.orientations.io_orientation(canonical.affine),nib.orientations.io_orientation(scan.affine)))
        np.save(score_path,native.astype(np.float32))
    reader.write_seg(labels, str(output), properties)
    prediction = nib.load(output, mmap=False)
    if prediction.shape != scan.shape or not np.allclose(
        prediction.affine, scan.affine, rtol=0, atol=1e-4,
    ):
        raise ValueError("Prediction and uploaded CT use different voxel grids.")
    return np.moveaxis(np.asarray(prediction.dataobj), -1, 0)


def locate_liver(scan):
    """Run Dataset297 on a centered 3 mm grid and return the native mask and crop."""
    from scipy import ndimage
    from nnunetv2.training.nnUNetTrainer.variants.data_augmentation.nnUNetTrainerNoMirroring import nnUNetTrainerNoMirroring
    from unittest.mock import patch

    folder = Path(os.environ["TOTALSEG_LIVER_MODEL_DIR"])
    labels = json.loads((folder / "dataset.json").read_text(encoding="utf8"))["labels"]
    if labels.get("liver") != 5:
        raise ValueError("Unexpected Dataset297 liver label.")

    # Scope discovery to the official trainer. Generic discovery imports unrelated
    # training extensions that require torchvision operators absent in the CPU image.
    def resolve(folder, name, module):
        if name != nnUNetTrainerNoMirroring.__name__:
            raise ValueError("Unexpected Dataset297 trainer.")
        return nnUNetTrainerNoMirroring

    with patch("nnunetv2.inference.predict_from_raw_data.recursive_find_python_class", resolve):
        net = load_predictor(folder, torch.device("cpu"), tuple(labels.items()))
    net.use_mirroring = False
    net.tile_step_size = 0.5
    spacing = np.asarray(scan.header.get_zooms())
    if not np.isfinite(spacing).all() or (spacing <= 0).any():
        raise ValueError("Invalid CT spacing.")
    step = 3.0 / spacing
    shape = np.rint((np.asarray(scan.shape) - 1) / step).astype(int) + 1
    if shape.min() < 2 or shape.prod() > 16000000:
        raise ValueError("Unsupported physical extent for a 3D CT scan.")
    offset = (np.asarray(scan.shape) - 1 - step * (shape - 1)) / 2
    transform = np.eye(4)
    transform[:3, :3] = np.diag(step)
    transform[:3, 3] = offset
    small = ndimage.affine_transform(
        np.asarray(scan.dataobj), np.diag(step), offset,
        output_shape=tuple(shape), order=1, mode="nearest", output=np.float32,
    )
    image = nib.Nifti1Image(small, scan.affine @ transform)
    with TemporaryDirectory() as tmp:
        src = Path(tmp) / "3mm.nii"
        nib.save(image, src)
        ids = predict_on_source_grid(net, src, image, Path(tmp) / "mask.nii")
    load_predictor.cache_clear()
    mask = np.moveaxis(ids, 0, -1) == labels["liver"]
    if not mask.any():
        raise ValueError("Unable to localize the liver in this CT.")
    liver = ndimage.affine_transform(
        mask.astype("f"), np.diag(1 / step), -offset / step,
        output_shape=scan.shape, order=1, mode="nearest",
    ) >= 0.5
    if not liver.any():
        raise ValueError("No liver mask on the CT grid.")
    box = ndimage.find_objects(liver.astype("u1"))[0]
    margin = np.ceil(15 / spacing).astype(int)
    crop = tuple(
        slice(max(0, a.start - pad), min(size, a.stop + pad))
        for a, pad, size in zip(box, margin, scan.shape)
    )
    return liver, crop


def predict_masked_lesions(source, scan, device, progress, score_path=None):
    if len(scan.shape) != 3 or min(scan.shape) < 2:
        raise ValueError("Upload a complete three-dimensional CT volume.")
    if not np.isfinite(scan.affine).all() or abs(np.linalg.det(scan.affine[:3, :3])) < 1e-8:
        raise ValueError("The uploaded CT has invalid spatial geometry.")

    progress("Locating the liver with TotalSegmentator 297...")
    liver, crop = locate_liver(scan)
    with TemporaryDirectory() as directory:
        progress("Preparing the liver crop with a 15 mm margin...")
        cropped = scan.slicer[crop]
        path = Path(directory) / "crop.nii"
        nib.save(cropped, path)
        progress("Detecting lesions in the liver region...")
        predictor = load_predictor(
            Path(os.environ["TOTALSEG_LESION_MODEL_DIR"]), torch.device("cpu"),
            (("background", 0), ("liver_lesion", 1)),
        )
        predictor.use_mirroring = False
        predictor.tile_step_size = 0.8
        prediction = predict_on_source_grid(predictor, path, cropped, path.with_name("pred.nii"),score_path)
        progress("Applying the liver mask...")
        lesions = np.zeros(scan.shape, dtype=bool)
        lesions[crop] = np.moveaxis(prediction, 0, -1) == 1
        lesions &= liver
        liver = np.moveaxis(liver, -1, 0)
        lesions = np.moveaxis(lesions, -1, 0)

    liver_count = int(liver.any(axis=(1, 2)).sum())
    slices = np.flatnonzero(lesions.any(axis=(1, 2))).tolist()
    if not liver_count:
        classification = "Unable to assess lesions: liver not detected"
    elif slices:
        classification = "Liver lesion candidates for review"
    else:
        classification = "No candidates marked by AI"
    return {
        "classification": classification,
        "confidence": None,
        "liver_slices_detected": liver_count,
        "lesion_positive_slices": len(slices),
        "suspicious_slices": slices,
        "slice_confidences": dict.fromkeys(slices),
        "liver_mask_volume": liver,
        "lesion_mask_volume": lesions,
        "model": "TotalSegmentator 297 + 591 | CPU v2 | nnU-Net 2.6.2",
        "configuration": {
            "device": "cpu", "threads": torch.get_num_threads(), "fold": 0,
            "tile_step": predictor.tile_step_size, "mirroring": predictor.use_mirroring,
            "margin_mm": 15, "locator_spacing_mm": 3, "locator_tile_step": 0.5,
            "crop": [[int(axis.start), int(axis.stop)] for axis in crop],
        },
    }
