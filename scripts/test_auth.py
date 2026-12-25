import sys
import os
sys.path.insert(0, os.path.abspath('src'))
import jwt
from auth import create_access_token, verify_token, SECRET_KEY, ALGORITHM

token = create_access_token({"sub": 1})
print("Test token created")

try:
    payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    print("Payload:", payload)
except Exception as e:
    print("Exception:", type(e), str(e))
