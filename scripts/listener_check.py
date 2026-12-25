"""Check listener assembly with synthetic CT slices and no live storage."""
import os
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
from types import SimpleNamespace
from unittest.mock import MagicMock
import nibabel as nib
import numpy as np
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian
from app import dicom_listener as listener
from app import records, workspace

patient = SimpleNamespace(id=1, patient_code="QA", doctor_id=1)
db = MagicMock()
db.query.return_value.filter_by.return_value.limit.return_value.all.return_value = [patient]
db.get.side_effect = lambda model, key: patient if model is listener.Patient else None
listener.SessionLocal = MagicMock()
listener.SessionLocal.return_value.__enter__.return_value = db
workspace.role = lambda _: "Reviewer"
listener.enqueue_scan = MagicMock()

def check_put(key, source):
    scan = nib.load(source.name)
    assert scan.shape == (4, 3, 3)
    assert list(np.asarray(scan.dataobj)[0, 0]) == [0, 1, 2]

listener.put = MagicMock(side_effect=check_put)

def send(assoc, z, series="1.2.3"):
    d = Dataset()
    d.PatientID = "QA"
    d.Modality = "CT"
    d.BurnedInAnnotation = "NO"
    d.PatientIdentityRemoved = "YES"
    d.StudyInstanceUID = "1.2"
    d.SeriesInstanceUID = series
    d.SOPClassUID = CTImageStorage
    d.ImageOrientationPatient = [1,0,0,0,1,0]
    d.ImagePositionPatient = [0,0,z]
    d.PixelSpacing = [1,1]
    d.RescaleSlope, d.RescaleIntercept = 1, 0
    d.Rows, d.Columns = 3,4
    d.SamplesPerPixel = 1
    d.PhotometricInterpretation = "MONOCHROME2"
    d.BitsAllocated = d.BitsStored = 16
    d.HighBit, d.PixelRepresentation = 15, 1
    d.PixelData = np.full((3,4), z, dtype="<i2").tobytes()
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = CTImageStorage
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    return listener.handle_store(SimpleNamespace(assoc=assoc, dataset=d, file_meta=meta))

for mode in ("single","mixed","abort","complete"):
    assoc = SimpleNamespace()
    assert send(assoc, 1) == 0
    if mode != "single":
        assert send(assoc, 0) == 0
        assert send(assoc, 2, "1.2.4" if mode=="mixed" else "1.2.3") == (0xC000 if mode=="mixed" else 0)
    listener.finish_series(SimpleNamespace(assoc=assoc,event=listener.evt.EVT_ABORTED if mode=="abort" else listener.evt.EVT_RELEASED))
    assert not assoc._ct_files
    assert listener.enqueue_scan.call_count == int(mode=="complete")
listener.put.assert_called_once()
print("CT assembly, ordering, mixed series, aborted and single slice checks passed")