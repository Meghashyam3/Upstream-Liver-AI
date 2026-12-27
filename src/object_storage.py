"""Private object storage for uploads, visualizations and reports."""
import os
import shutil
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

@lru_cache
def client():
    if directory := os.getenv("UPSTREAM_LOCAL_DIR"):
        from app.local_storage import LocalStorage
        return LocalStorage(directory)
    endpoint = os.getenv("S3_ENDPOINT_URL") or None
    config = Config(
        s3={"addressing_style": "path" if endpoint else "auto"},
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
    )
    return boto3.client("s3", endpoint_url=endpoint, config=config)


def bucket():
    return os.environ["S3_BUCKET"]


def upload_key(filename):
    suffix = ".nii.gz" if filename.lower().endswith(".nii.gz") else Path(filename).suffix
    return f"uploads/{uuid4().hex}/scan{suffix.lower()}"


def cache_key(scan_id):
    return f"cache/scan_{scan_id}_visuals.npz"


def report_key(scan_id):
    return f"reports/scan_{scan_id}_report.pdf"


def put(key, file):
    client().upload_fileobj(file, bucket(), key)


def remove(key):
    client().delete_object(Bucket=bucket(), Key=key)


def open_object(key):
    try:
        response = client().get_object(Bucket=bucket(), Key=key)
        return response["Body"], response["ContentLength"]
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in {"NoSuchKey", "404", "NotFound"}:
            raise
        raise FileNotFoundError(key) from exc




@contextmanager
def local_copy(key):
    """Stage an object for libraries that need a seekable path."""
    with TemporaryDirectory() as directory:
        path = Path(directory) / Path(key).name
        body, _ = open_object(key)
        with body, path.open("wb") as target:
            shutil.copyfileobj(body, target)
        yield path
