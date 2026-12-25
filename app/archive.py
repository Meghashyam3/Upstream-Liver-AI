"""Back up private objects or restore into an empty bucket only, with the API and worker stopped."""

import argparse
import shutil
import zipfile
from pathlib import Path
from object_storage import bucket, client, open_object, put


def archive(path, restore=False):
    storage = client()
    name = bucket()
    if restore:
        if storage.list_objects_v2(Bucket=name, MaxKeys=1).get("Contents"):
            raise SystemExit("Use a new empty bucket for restoration")
        with zipfile.ZipFile(path) as z:
            if z.testzip() is not None:
                raise SystemExit("Archive checksum failure")
            for key in z.namelist():
                with z.open(key) as stream:
                    put(key, stream)
        return
    with zipfile.ZipFile(path, "x") as z:
        for page in storage.get_paginator("list_objects_v2").paginate(Bucket=name):
            for item in page.get("Contents", []):
                key = item["Key"]
                body, size = open_object(key)
                with body, z.open(key, "w", force_zip64=True) as f:
                    shutil.copyfileobj(body, f, 1024**2)
                if z.getinfo(key).file_size != size:
                    raise IOError("Backup size mismatch")
    with zipfile.ZipFile(path) as z:
        if z.testzip() is not None:
            raise SystemExit("Archive checksum failure")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("file", type=Path)
    p.add_argument("--restore", action="store_true")
    args = p.parse_args()
    archive(args.file, args.restore)
