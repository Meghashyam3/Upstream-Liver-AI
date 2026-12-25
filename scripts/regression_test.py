import requests
import time
import concurrent.futures
import psutil
import os
import random

API_URL = "http://127.0.0.1:8000"
TEST_FILE = "data/raw/volume-0.nii"

def print_header(title):
    print(f"\n{'='*60}\n{title}\n{'='*60}")

def run_tests():
    print_header("1. INFRASTRUCTURE & STABILITY CHECK")
    try:
        resp = requests.get(f"{API_URL}/")
        print(f"API Online Check: {resp.status_code} - {resp.json()}")
    except requests.exceptions.ConnectionError:
        print("CRITICAL: FastAPI backend is not running on port 8000.")
        return
        
    print_header("2. SECURITY & JWT VALIDATION")
    
    unique_num = int(time.time())
    doc_email = f"dr.test{unique_num}@example.org"
    doc_pass = "secure123"
    
    # 2a. Registration
    print("Testing Registration...")
    resp = requests.post(f"{API_URL}/auth/register", json={
        "full_name": f"Test Doctor {unique_num}",
        "email": doc_email,
        "password": doc_pass
    })
    print(f"Register: {resp.status_code} - {resp.json()}")
    
    # 2b. Login
    print("\nTesting Login...")
    start_time = time.time()
    resp = requests.post(f"{API_URL}/auth/login", json={
        "email": doc_email,
        "password": doc_pass
    })
    login_time = (time.time() - start_time) * 1000
    print(f"Login Time: {login_time:.2f} ms")
    
    if resp.status_code != 200:
        print("Login Failed. Aborting remaining tests.")
        return
        
    token = resp.json()["access_token"]
    valid_headers = {"Authorization": f"Bearer {token}"}
    invalid_headers = {"Authorization": f"Bearer invalid.fake.token"}
    
    # 2c. Protected Routes
    print("\nTesting Protected Routes...")
    resp_no_token = requests.get(f"{API_URL}/patients")
    print(f"No Token Response: {resp_no_token.status_code} (Expected 401)")
    
    resp_bad_token = requests.get(f"{API_URL}/patients", headers=invalid_headers)
    print(f"Bad Token Response: {resp_bad_token.status_code} (Expected 401)")
    
    resp_good_token = requests.get(f"{API_URL}/patients", headers=valid_headers)
    print(f"Valid Token Response: {resp_good_token.status_code} (Expected 200)")

    print_header("3. DATABASE INTEGRITY & REGISTRATION")
    patient_code = f"MRN-{unique_num}"
    payload = {
        "patient_name": f"Test Patient {unique_num}",
        "patient_code": patient_code,
        "age": 45,
        "modality": "CT"
    }
    
    resp = requests.post(f"{API_URL}/patients", json=payload, headers=valid_headers)
    print(f"Create Patient: {resp.status_code}")
    patient_id = resp.json().get("id")
    
    if patient_id is None:
        print("Failed to get patient ID. Aborting concurrency tests.")
        return
        
    resp_dup = requests.post(f"{API_URL}/patients", json=payload, headers=valid_headers)
    print(f"Duplicate Patient Prevention: {resp_dup.status_code} (Expected 400)")

    print_header("4. CONCURRENCY & QUEUE LATENCY TEST")
    if not os.path.exists(TEST_FILE):
        print(f"Warning: Test file {TEST_FILE} not found. Skipping file upload concurrency tests.")
        return
        
    print(f"Simulating 3 concurrent doctor uploads to FastAPI/Celery Queue...")
    
    def upload_scan(req_id):
        try:
            with open(TEST_FILE, "rb") as f:
                start_time = time.time()
                resp = requests.post(
                    f"{API_URL}/analyze", 
                    headers=valid_headers,
                    data={"patient_id": patient_id},
                    files={"file": (f"scan_{req_id}.nii", f)}
                )
                latency = (time.time() - start_time) * 1000
                return {"id": req_id, "status": resp.status_code, "latency": latency, "task_id": resp.json().get("task_id")}
        except Exception as e:
            return {"id": req_id, "error": str(e)}

    # Submit 3 concurrent uploads
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(upload_scan, i) for i in range(1, 4)]
        for future in concurrent.futures.as_completed(futures):
            results.append(future.result())
            
    for res in results:
        if "error" in res:
            print(f"Upload {res['id']} failed locally: {res['error']}")
        else:
            print(f"Upload {res['id']} - API Latency: {res['latency']:.2f} ms - Status: {res['status']} - Task ID: {res['task_id']}")
            
    print("\nNote: Tasks have been offloaded to Redis/Celery successfully if Status is 200.")
    print("Run `celery -A app.worker.celery_app worker` in another terminal to process the queues.")

if __name__ == "__main__":
    run_tests()
