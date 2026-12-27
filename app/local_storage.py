"""File-backed subset of the workspace object store for Windows."""
import os
from contextlib import AbstractContextManager
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile


class LimitedReader(AbstractContextManager):
    def __exit__(self, *args):
        self.close()

    def __init__(self, path, start, end):
        self.stream = path.open("rb")
        self.stream.seek(start)
        self.remaining = end - start + 1

    def read(self, size=-1):
        data = self.stream.read(self.remaining if size < 0 else min(size, self.remaining))
        self.remaining -= len(data)
        return data

    def close(self):
        self.stream.close()


class LocalStorage:
    def __init__(self, directory):
        self.root = Path(directory).resolve()

    def path(self, key):
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root) or ":" in key:
            raise ValueError("Invalid key")
        return path

    def upload_fileobj(self, stream, bucket, key):
        path = self.path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = NamedTemporaryFile(dir=path.parent, delete=False)
        try:
            with tmp:
                shutil.copyfileobj(stream, tmp)
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)

    def delete_object(self, Bucket, Key):
        self.path(Key).unlink(missing_ok=True)

    def head_object(self, Bucket, Key):
        return {"ContentLength": self.path(Key).stat().st_size}

    def get_object(self, Bucket, Key, Range=None):
        path = self.path(Key)
        if Range:
            start, end = map(int, Range.removeprefix("bytes=").split("-"))
            return dict(Body=LimitedReader(path, start, end), ContentLength=end-start+1)
        return dict(ContentLength=path.stat().st_size, Body=path.open("rb"))
