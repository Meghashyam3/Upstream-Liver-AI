"""Source-grid CT validation and reversible canonical display coordinates."""

import hashlib
import io

import nibabel as nib
import numpy as np
import pydicom
from PIL import Image
from scipy import ndimage

MAX_BYTES = 768 * 1024**2
MAX_VOXELS = 160_000_000


def require(ok, message):
    if not ok:
        raise ValueError(message)


def dicom_series(files, path):
    slices = [pydicom.dcmread(f.file) for f in files]
    require(all(str(getattr(s, "BurnedInAnnotation", "")).upper() != "YES"
                and str(getattr(s, "PatientIdentityRemoved", "")).upper() != "NO"
                for s in slices), "Unsupported CT with identifying information. De-identify first.")
    first = slices[0]
    iop = np.array(first.ImageOrientationPatient, float)
    row, col = iop.reshape(2, 3)
    normal = np.cross(row, col)
    spacing = np.array(first.PixelSpacing, float)
    require(
        len(slices) > 1
        and np.isclose(np.linalg.norm(normal), 1, atol=1e-4)
        and np.all(spacing > 0),
        "Select one complete CT series.",
    )
    require(first.Rows * first.Columns * len(slices) <= MAX_VOXELS, "Series too large.")
    for s in slices:
        require(
            s.Modality == "CT"
            and s.SeriesInstanceUID == first.SeriesInstanceUID
            and s.StudyInstanceUID == first.StudyInstanceUID
            and s.Rows == first.Rows
            and s.Columns == first.Columns
            and s.SamplesPerPixel == 1
            and int(getattr(s, "NumberOfFrames", 1)) == 1
            and np.allclose(s.ImageOrientationPatient, iop)
            and np.allclose(s.PixelSpacing, spacing),
            "Mixed or inconsistent DICOM series.",
        )
    slices.sort(key=lambda s: np.dot(s.ImagePositionPatient, normal))
    pos = np.array([s.ImagePositionPatient for s in slices], float)
    step = (pos[-1] - pos[0]) / (len(pos) - 1)
    require(
        step @ normal > 0
        and np.allclose(np.diff(pos, axis=0), step, atol=0.01)
        and np.linalg.norm(np.cross(step, normal)) < 0.01,
        "Missing, tilted or duplicate slices.",
    )
    affine = np.eye(4)
    affine[:3] = np.column_stack([row * spacing[1], col * spacing[0], step, pos[0]])
    data = np.empty((first.Columns, first.Rows, len(slices)), np.float32)
    for i, s in enumerate(slices):
        data[:, :, i] = s.pixel_array.T.astype(np.float32) * float(
            s.RescaleSlope
        ) + float(s.RescaleIntercept)
    img = nib.Nifti1Image(data, np.diag([-1, -1, 1, 1]) @ affine)
    img.header.set_xyzt_units("mm")
    nib.save(img, path)
    return ""


def inspect_volume(path):
    img = nib.load(path)
    require(
        len(img.shape) == 3
        and min(img.shape) > 1
        and max(img.shape) <= 4096
        and int(np.prod(img.shape)) <= MAX_VOXELS
        and img.get_data_dtype().kind in "iuf"
        and img.get_data_dtype().itemsize <= 4,
        "Unsupported CT shape or data type.",
    )
    require(
        np.isfinite(img.affine).all()
        and abs(np.linalg.det(img.affine)) > 1e-9
        and np.all(np.array(img.header.get_zooms()) > 0),
        "Invalid CT spacing.",
    )
    require(
        img.get_sform(coded=True)[1] or img.get_qform(coded=True)[1],
        "Invalid CT orientation. Missing NIfTI transform.",
    )
    data = img.get_fdata(dtype=np.float32)
    require(
        np.isfinite(data).all() and np.ptp(data) > 30,
        "This looks like a label mask. Select the original CT volume.",
    )
    canonical = nib.as_closest_canonical(nib.Nifti1Image(data, img.affine))
    thumb = png(np.asarray(canonical.dataobj)[:, :, canonical.shape[2] // 2])
    digest = hashlib.sha256(img.affine.tobytes() + str(data.shape).encode())
    for frame in np.moveaxis(data, -1, 0):
        digest.update(frame.tobytes())
    return digest.hexdigest(), thumb, img.shape


def png(frame, liver=None, lesion=None):
    gray = np.clip((frame + 160) * 0.6375, 0, 255).astype("uint8")
    rgb = np.repeat(gray[..., None], 3, axis=2)
    for mask, color in [(liver, [48, 143, 255]), (lesion, [255, 177, 37])]:
        if mask is not None:
            rgb[mask] = rgb[mask] * 0.35 + np.array(color) * 0.65
    stream = io.BytesIO()
    Image.fromarray(rgb.T.transpose(1, 2, 0)[::-1, ::-1]).save(stream, "PNG")
    return stream.getvalue()


def regions(mask, affine, unit):
    labels, count = ndimage.label(mask, structure=np.ones((3, 3, 3)))
    scale = {"mm": 1, "meter": 1000, "micron": 0.001}.get(unit)
    voxel = abs(np.linalg.det(affine[:3, :3])) * scale**3 if scale else None
    sizes = np.bincount(labels.ravel())
    result = []
    for i, box in enumerate(ndimage.find_objects(labels), 1):
        sub = labels[box] == i
        k = int(sub.sum(axis=(0, 1)).argmax())
        pixels = np.argwhere(sub[:, :, k])
        x, y = pixels[np.argmin(((pixels - pixels.mean(0)) ** 2).sum(1))]
        volume = float(voxel * sizes[i]) if voxel else None
        result.append(
            dict(
                id=i,
                point=[int(a.start + b) for a, b in zip(box, (x, y, k))],
                ml=volume / 1000 if volume else None,
                diameter=(6 * volume / np.pi) ** (1 / 3) if volume else None,
                voxels=int(sizes[i]),
                decision="Pending",
            )
        )
    return labels, result
