import requests
import os
import time

# Wait a moment for server to be ready
time.sleep(2)

# Test 1: Health check endpoint
print("=" * 60)
print("TEST 1: Health Check Endpoint")
print("=" * 60)
try:
    response = requests.get("http://127.0.0.1:8000/health", timeout=5)
    print(f"✅ Status Code: {response.status_code}")
    print(f"✅ Response: {response.json()}")
except Exception as e:
    print(f"❌ Error: {e}")

# Test 2: Root endpoint
print("\n" + "=" * 60)
print("TEST 2: Root Endpoint")
print("=" * 60)
try:
    response = requests.get("http://127.0.0.1:8000/", timeout=5)
    print(f"✅ Status Code: {response.status_code}")
    print(f"✅ Response: {response.json()}")
except Exception as e:
    print(f"❌ Error: {e}")

# Test 3: Upload a dummy NIFTI file to /analyze
print("\n" + "=" * 60)
print("TEST 3: Analyze Endpoint (Dummy File)")
print("=" * 60)

# Create a dummy NIfTI-like file
dummy_file_path = "test_dummy.nii"
try:
    with open(dummy_file_path, "wb") as f:
        # Write some dummy binary data to simulate a NIfTI file
        f.write(b"dummy NIfTI data" * 100)
    
    print(f"✅ Created dummy file: {dummy_file_path}")
    
    # Post to /analyze
    with open(dummy_file_path, "rb") as f:
        files = {"file": ("test_dummy.nii", f)}
        response = requests.post("http://127.0.0.1:8000/analyze", files=files, timeout=30)
    
    print(f"✅ Status Code: {response.status_code}")
    print(f"✅ Response Type: {response.headers.get('content-type')}")
    
    if response.status_code == 200:
        print("✅ SUCCESS! API processed the file without 500 errors")
        print(f"✅ Response JSON: {response.json()}")
    elif response.status_code == 500:
        print(f"❌ FAILED! Got 500 error: {response.text}")
    else:
        print(f"⚠️  Got status {response.status_code}: {response.text}")
    
except Exception as e:
    print(f"❌ Error during upload: {e}")
    
finally:
    # Clean up
    if os.path.exists(dummy_file_path):
        os.remove(dummy_file_path)
        print(f"\n✅ Cleaned up: {dummy_file_path}")

print("\n" + "=" * 60)
print("TESTING COMPLETE")
print("=" * 60)
