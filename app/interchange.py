"""Paired derived CT and DICOM segmentation with fresh identifiers."""
from io import BytesIO
from zipfile import ZipFile,ZIP_DEFLATED
from tempfile import TemporaryFile
import numpy as np
from fastapi import HTTPException
from pydicom.dataset import Dataset,FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, CTImageStorage, generate_uid
from pydicom.sr.codedict import codes
from pydicom.sr.coding import Code
import highdicom as hd


def dicom_package(view,unit,liver,lesion,code,digest,reviewed):
    scale={"meter":1000,"mm":1,"micron":0.001}.get(unit)
    if not scale:
        raise HTTPException(422,"DICOM requires known physical units. Use NIfTI.")
    matrix=np.diag([-scale,-scale,scale,1])@view.affine
    spacing=np.linalg.norm(matrix[:3,:3],axis=0)
    axes=matrix[:3,:3]/spacing
    if not np.allclose(axes.T@axes,np.eye(3),atol=1e-5) or np.linalg.det(axes)<0:
        raise HTTPException(422,"Unsupported oblique shear. Use NIfTI.")
    study,series,frame=[generate_uid() for _ in range(3)]
    sources=[]
    file=TemporaryFile()
    with ZipFile(file,"w",ZIP_DEFLATED,compresslevel=1) as archive:
        for z in range(view.shape[2]):
            d=Dataset()
            d.file_meta=FileMetaDataset()
            d.file_meta.TransferSyntaxUID=ExplicitVRLittleEndian
            d.SOPClassUID=CTImageStorage
            d.SOPInstanceUID=generate_uid()
            d.StudyInstanceUID,d.SeriesInstanceUID,d.FrameOfReferenceUID=study,series,frame
            d.PatientID=code
            d.PatientName=d.PatientBirthDate=d.PatientSex=d.StudyDate=d.StudyTime=""
            d.ReferringPhysicianName=d.AccessionNumber=d.StudyID=d.PositionReferenceIndicator=""
            d.KVP=d.AcquisitionNumber=d.PatientPosition=""
            d.Modality="CT"
            d.Manufacturer="Upstream"
            d.ImageType=["DERIVED","SECONDARY","AXIAL"]
            d.SeriesDescription="Research CT - derived"
            d.SeriesNumber=1
            d.InstanceNumber=z+1
            d.PixelSpacing=spacing[[1,0]].tolist()
            d.SliceThickness=float(spacing[2])
            d.ImageOrientationPatient=axes[:,:2].T.flatten().tolist()
            d.ImagePositionPatient=(matrix[:3,3]+matrix[:3,2]*z).tolist()
            d.Columns,d.Rows=view.shape[:2]
            d.SamplesPerPixel=d.PixelRepresentation=d.RescaleSlope=1
            d.RescaleIntercept=0
            d.RescaleType="HU"
            d.PhotometricInterpretation="MONOCHROME2"
            d.BitsAllocated=d.BitsStored=16
            d.HighBit=15
            d.PixelData=np.clip(np.rint(view.dataobj[:,:,z].T),-32768,32767).astype("<i2").tobytes()
            buf=BytesIO()
            d.save_as(buf,enforce_file_format=True)
            archive.writestr(f"CT/{z:04d}.dcm",buf.getvalue())
            del d.PixelData
            sources.append(d)
        alg=hd.AlgorithmIdentificationSequence(name="Upstream",version="3",family=codes.cid7162.ArtificialIntelligence)
        labels=[("Liver",codes.SCT.AnatomicalStructure,codes.SCT.Liver),
                ("Candidate",Code("49755003","SCT","Morphologically abnormal structure"),Code("52988006","SCT","Lesion"))]
        desc=[hd.seg.SegmentDescription(segment_number=i,segment_label=name,segmented_property_category=cat,
              segmented_property_type=kind,algorithm_type="SEMIAUTOMATIC" if reviewed else "AUTOMATIC",algorithm_identification=alg)
              for i,(name,cat,kind) in enumerate(labels,1)]
        seg=hd.seg.Segmentation(source_images=sources,pixel_array=np.stack([liver.T,lesion.T],axis=-1),
             segmentation_type="BINARY",segment_descriptions=desc,series_instance_uid=generate_uid(),
             series_number=2,sop_instance_uid=generate_uid(),instance_number=1,manufacturer="Upstream",
             manufacturer_model_name="Research",software_versions="3",device_serial_number="0",
             omit_empty_frames=False)
        buf=BytesIO()
        seg.save_as(buf,enforce_file_format=True)
        archive.writestr("SEG.dcm",buf.getvalue())
        archive.writestr("manifest.sha256",digest or "unavailable")
    file.seek(0)
    return file
