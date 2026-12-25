import os
import pydicom
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import UID
from pynetdicom import AE, debug_logger
import numpy as np
import datetime

def create_dummy_dicom(patient_id="PT-1001", filename="dummy_scan.dcm"):
    """Creates a minimal valid DICOM file for testing."""
    file_meta = FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = '1.2.840.10008.5.1.4.1.1.2' # CT Image Storage
    file_meta.MediaStorageSOPInstanceUID = pydicom.uid.generate_uid()
    file_meta.ImplementationClassUID = pydicom.uid.generate_uid()
    file_meta.TransferSyntaxUID = pydicom.uid.ImplicitVRLittleEndian
    
    ds = FileDataset(filename, {}, file_meta=file_meta, preamble=b"\0" * 128)
    ds.PatientID = patient_id
    ds.PatientName = "Test^Patient"
    ds.SOPClassUID = '1.2.840.10008.5.1.4.1.1.2'
    ds.SOPInstanceUID = pydicom.uid.generate_uid()
    ds.StudyInstanceUID = pydicom.uid.generate_uid()
    ds.SeriesInstanceUID = pydicom.uid.generate_uid()
    
    ds.Modality = "CT"
    ds.StudyDate = datetime.datetime.now().strftime('%Y%m%d')
    ds.is_little_endian = True
    ds.is_implicit_VR = True
    
    # Add dummy 512x512 pixel data
    ds.Rows = 512
    ds.Columns = 512
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.PixelRepresentation = 0
    ds.BitsAllocated = 16
    ds.BitsStored = 16
    ds.HighBit = 15
    ds.PixelData = np.zeros((512, 512), dtype=np.uint16).tobytes()
    
    ds.save_as(filename)
    return filename

def push_to_node(filename, ip="127.0.0.1", port=11112):
    """Pushes a DICOM file over the network using C-STORE."""
    print(f"🏥 Hospital PACS Simulator")
    print(f"📡 Establishing network connection to {ip}:{port}...")
    
    ae = AE()
    ae.add_requested_context('1.2.840.10008.5.1.4.1.1.2')
    
    # Request association with the listener
    assoc = ae.associate(ip, port)
    if assoc.is_established:
        print(f"✅ Connected to QURE.AI DICOM Node!")
        print(f"📤 Pushing scan data ({filename})...")
        
        dataset = pydicom.dcmread(filename)
        status = assoc.send_c_store(dataset)
        
        if status:
            print(f"✅ C-STORE Transfer successful! (Status: {status.Status:04x})")
        else:
            print("❌ Transfer failed.")
            
        assoc.release()
    else:
        print("❌ Failed to connect to the node. Is it running?")

if __name__ == "__main__":
    # You must change this to an actual MRN/PatientID that exists in your dashboard!
    target_mrn = input("Enter an existing Patient MRN to simulate pushing to (e.g., PT-001): ").strip()
    
    if not target_mrn:
        target_mrn = "UNKNOWN"
        
    dicom_file = create_dummy_dicom(patient_id=target_mrn)
    push_to_node(dicom_file)
    
    if os.path.exists(dicom_file):
        os.remove(dicom_file)
