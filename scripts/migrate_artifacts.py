"""Copy existing scan artifacts to the configured private S3 bucket."""
import re
import sys
from pathlib import Path

from dotenv import load_dotenv
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from object_storage import bucket, client, put

DATA_DIR = ROOT / 'data'


def migrate():
    load_dotenv(ROOT / ".env")
    copied = 0
    for prefix, pattern in (
        ("cache", r"scan_\d+_visuals\.npz"),
        ("reports", r"scan_\d+_report\.pdf"),
    ):
        for path in (DATA_DIR / prefix).glob("scan_*"):
            if not path.is_file() or not re.fullmatch(pattern, path.name):
                continue
            key = f"{prefix}/{path.name}"
            try:
                client().head_object(Bucket=bucket(), Key=key)
            except ClientError as exc:
                if exc.response["Error"]["Code"] not in {"404", "NoSuchKey", "NotFound"}:
                    raise
                with path.open("rb") as source:
                    put(key, source)
                copied += 1
    print(f"Copied {copied} scan artifacts.")


if __name__ == "__main__":
    migrate()
