"""Run with python scripts/test_portal.py in the backend image with PYTHONPATH=/app:/app/src."""

import gzip
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import nibabel as nib
import numpy as np
import pydicom
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian

from app.imaging import dicom_series, inspect_volume, regions
from app.review import canonical, export, stroke_masks


def slice_file(i, series="1.2.3.4"):
    d = Dataset()
    d.file_meta = FileMetaDataset()
    d.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    d.Modality = "CT"
    d.SeriesInstanceUID = series
    d.StudyInstanceUID = "1.2.3"
    d.ImagePositionPatient = [10.0, 20.0, float(i * 4)]
    d.ImageOrientationPatient = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
    d.PixelSpacing = [0.5, 0.75]
    d.Rows = 4
    d.Columns = 6
    d.PhotometricInterpretation = "MONOCHROME2"
    d.SamplesPerPixel = 1
    d.BitsAllocated = d.BitsStored = 16
    d.HighBit = 15
    d.PixelRepresentation = 1
    d.RescaleSlope = 2
    d.RescaleIntercept = -100
    d.PixelData = (np.arange(24, dtype="<i2") + i).tobytes()
    d.preamble = bytes(128)
    f = io.BytesIO()
    pydicom.dcmwrite(f, d)
    f.seek(0)
    return SimpleNamespace(file=f)


class TestGeometry(unittest.TestCase):
    def test_series(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "scan.nii"
            dicom_series([slice_file(i) for i in (2, 0, 1)], path)
            self.assertEqual(inspect_volume(path)[2], (6, 4, 3))
            img = nib.load(path)
            np.testing.assert_allclose(
                img.affine @ np.array([1, 2, 1, 1]), [-10.75, -21, 4, 1]
            )
            self.assertEqual(img.get_fdata()[1, 2, 1], -72)
            with self.assertRaises(ValueError):
                dicom_series([slice_file(0), slice_file(1, "2.5.7")], path)
            with self.assertRaises(ValueError):
                dicom_series([slice_file(0), slice_file(0)], path)
            nib.save(nib.Nifti1Image(np.zeros((3, 4, 5), np.uint8), np.eye(4)), path)
            with self.assertRaises(ValueError):
                inspect_volume(path)

    def test_export(self):
        a = np.array([[0, 0, -2, 100], [0.5, 0, 0, 15], [0, -4, 0, 0], [0, 0, 0, 1.0]])
        native = np.zeros((8, 9, 10), np.uint8)
        native[1:3, 4:6, 6:9] = 1
        view = canonical(native, a)
        _, f = regions(view.dataobj, view.affine, "mm")
        self.assertAlmostEqual(f[0]["ml"], 0.048)
        self.assertIsNone(regions(view.dataobj, a, "unknown")[1][0]["ml"])
        decoded = nib.Nifti1Image.from_bytes(
            gzip.decompress(export(view.dataobj, a, "mm"))
        )
        np.testing.assert_array_equal(decoded.dataobj, native)
        np.testing.assert_allclose(decoded.affine, a)

    def test_edge(self):
        layer = np.zeros((5, 6, 7), bool)
        stroke = SimpleNamespace(layer="lesion", paint=True, radius=2, point=(0, 0, 6))
        stroke_masks(None, layer, [stroke])
        self.assertEqual(layer.sum(), 6)
        stroke.paint = False
        stroke_masks(None, layer, [stroke])
        self.assertFalse(layer.any())


if __name__ == "__main__":
    unittest.main()
