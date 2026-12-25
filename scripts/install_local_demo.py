"""Package the precomputed CRLM-CT-1072 predictions for the next portal build."""
import subprocess
from pathlib import Path
from uuid import uuid4

root = Path(__file__).resolve().parents[1]
assets = root / "web/public/crlm-1072"
assets.mkdir(exist_ok=True)
subprocess.run([
    "docker", "run", "--rm", "--network", "none",
    "-e", "PYTHONPATH=/app:/app/src", "-e", "DATABASE_URL=sqlite:///:memory:",
    "-e", "SECRET_KEY=" + uuid4().hex,
    "-v", str(root / "reports/crlm-demo") + ":/fixture:ro",
    "-v", str(root / "scripts/prepare_local_demo.py") + ":/prepare.py:ro",
    "-v", str(assets) + ":/example",
    "upstream-clinical-backend", "python", "/prepare.py",
], check=True)
