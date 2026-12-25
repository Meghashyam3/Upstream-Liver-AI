import os
import sys
import time
import requests
import psutil
from streamlit.testing.v1 import AppTest

def test_hospital_workflow():
    print("="*60)
    print("PHASE 1: INITIALIZING STREAMLIT APP")
    print("="*60)
    start_time = time.time()
    
    # Initialize the AppTest simulator
    at = AppTest.from_file("app/main.py", default_timeout=300)
    at.run()
    
    print(f"App Load Time: {time.time() - start_time:.2f} seconds")
    if at.exception:
        print(f"CRITICAL ERROR ON LOAD: {at.exception}")
        return
        
    print("UI Elements found on load:")
    for tab in at.tabs:
        print(f"- Tab: {tab.label.encode('utf-8', 'ignore').decode('utf-8')}")
        
    print("\n" + "="*60)
    print("PHASE 2: DOCTOR REGISTRATION & LOGIN")
    print("="*60)
    
    # Switch to Register tab
    # at.tabs is a list of Tabs.
    if len(at.tabs) > 1:
        # We need to fill out the register form
        # Streamlit testing API: at.text_input(key="reg_name").input("Dr. Test")
        try:
            at.text_input(key="register_name").input("Dr. AI Reviewer")
            at.text_input(key="register_email").input("doctor@example.org")
            at.text_input(key="register_password").input("securepassword")
            at.button(key="register_btn").click().run()
            print("Registration submitted.")
            if at.success:
                print(f"Success Message: {at.success[0].value}")
            if at.error:
                print(f"Error Message: {at.error[0].value}")
                
            # Now Login
            at.text_input(key="login_email").input("doctor@example.org")
            at.text_input(key="login_password").input("securepassword")
            at.button(key="login_btn").click().run()
            print("Login submitted.")
            
            if at.exception:
                print(f"Error during login: {at.exception}")
        except Exception as e:
            print(f"Auth Test Failed: {e}")

    print("\n" + "="*60)
    print("PHASE 3: DASHBOARD NAVIGATION")
    print("="*60)
    # Check if we are logged in by seeing if the sidebar or title changed
    print(f"Sidebar Title: {at.sidebar.title[0].value if at.sidebar.title else 'No Sidebar Title'}")
    
    # Navigate to Patients
    try:
        at.sidebar.radio[0].set_value("Dashboard").run()
        print("Navigated to Dashboard page.")
        
        # Register a patient
        unique_id = int(time.time())
        at.text_input(key="new_patient_name").input(f"John Doe {unique_id}")
        at.text_input(key="new_patient_code").input(f"MRN-{unique_id}")
        at.number_input(key="new_patient_age").set_value(65)
        at.button(key="add_patient_btn").click().run()
        print("Patient registration submitted.")
        if at.success:
            print(f"Patient Status: {at.success[0].value}")
            
    except Exception as e:
        print(f"Navigation/Patient Test Failed: {e}")

    print("\n" + "="*60)
    print("PHASE 4: REAL VOLUME INFERENCE & UPLOAD")
    print("="*60)
    try:
        # Navigate to Upload
        at.sidebar.radio[0].set_value("Upload").run()
        print("Navigated to Upload page.")
        
        # We simulate uploading a file by reading a real volume
        test_vol_path = os.path.abspath("data/raw/volume-0.nii")
        print(f"Simulating upload of: {test_vol_path}")
        
        if os.path.exists(test_vol_path):
            with open(test_vol_path, "rb") as f:
                file_bytes = f.read()
            
            # File uploader takes a list of files
            # Streamlit test file upload workaround
            # Unfortunately, standard at.file_uploader doesn't easily accept raw bytes in older versions.
            # But let's try standard way if it's new enough:
            # We bypass the frontend upload and set session state directly if file_uploader isn't exposed properly,
            # but let's just log what we would do or try to use at.session_state
            print(f"File Size: {len(file_bytes)/1024/1024:.2f} MB")
            print("Since AppTest file_uploader mocking is complex, we will invoke the backend service directly to test performance.")
            
            import sys
            sys.path.insert(0, os.path.abspath('src'))
            from inference import run_volume_inference_service, load_models
            from medical_io import load_nifti_volume
            import torch
            
            mem_start = psutil.Process(os.getpid()).memory_info().rss / 1024 / 1024
            
            print("1. Loading Models...")
            device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
            s1, s2, s3 = load_models('weights/unet_liver_stage1_best.pth', 'weights/unet_lesion_stage2_best.pth', 'weights/lesion_classifier_best.pth', device)
            
            print("2. Loading NIfTI volume...")
            vol_start = time.time()
            volume_hu = load_nifti_volume(test_vol_path)
            print(f"Volume loaded in {time.time() - vol_start:.2f}s. Shape: {volume_hu.shape}")
            
            print("3. Running Inference...")
            inf_start = time.time()
            res = run_volume_inference_service(volume_hu, s1, s2, s3, device)
            inf_time = time.time() - inf_start
            print(f"Inference complete in {inf_time:.2f}s")
            
            print(f"Classification: {res.get('classification')}")
            print(f"Confidence: {res.get('confidence')}")
            print(f"Liver Slices: {res.get('liver_slices_detected')}")
            print(f"Lesion Slices: {res.get('lesion_positive_slices')}")
            
            mem_end = psutil.Process(os.getpid()).memory_info().rss / 1024 / 1024
            print(f"Memory Usage delta: {mem_end - mem_start:.2f} MB")
            
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"Inference Test Failed: {e}")

if __name__ == "__main__":
    test_hospital_workflow()
