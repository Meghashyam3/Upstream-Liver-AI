"""Retrieve a fixed patient subset from the WAW-TACE Part 2 ZIP with HTTP ranges."""
from concurrent.futures import ThreadPoolExecutor
import argparse
import csv
import io
import json
import shutil
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_STORED

import requests

URL = "https://zenodo.org/records/12741586/files/ct_scans_2_4_wawtace_09_05_24.zip?download=1"
BLOCK = 8 * 1024 * 1024
DEST = Path("data/external_validation/holdout_archives/waw_part2_first20_annotated.zip")


class RemoteZip(io.RawIOBase):
    def __init__(self, url):
        self.url = url
        self.session = requests.Session()
        self.size = int(self.session.head(url, allow_redirects=True, timeout=30).headers["Content-Length"])
        self.pos = 0
        self.cached = -1
        self.buffer = b""

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = {0: 0, 1: self.pos, 2: self.size}[whence] + offset
        return self.pos

    def read(self, size=-1):
        remaining = self.size - self.pos if size < 0 else min(size, self.size - self.pos)
        result = bytearray()
        while remaining > 0:
            start = self.pos // BLOCK * BLOCK
            if start != self.cached:
                stop = min(start + BLOCK, self.size) - 1
                for attempt in range(3):
                    response = self.session.get(self.url, headers={"Range": f"bytes={start}-{stop}"},
                                                stream=True, timeout=(15, 30))
                    try:
                        if response.status_code != 206 or response.headers.get("Content-Range") != f"bytes {start}-{stop}/{self.size}":
                            raise ValueError(f"Unexpected archive range response: {response.status_code}")
                        data = response.content
                        if len(data) == stop - start + 1:
                            break
                    finally:
                        response.close()
                else:
                    raise IOError("Incomplete archive range")
                self.buffer, self.cached = data, start
            offset = self.pos - start
            chunk = self.buffer[offset:offset + remaining]
            result.extend(chunk)
            self.pos += len(chunk)
            remaining -= len(chunk)
        return bytes(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip", type=int, default=0)
    parser.add_argument("--count", type=int, default=20)
    args = parser.parse_args()
    if args.skip < 0 or args.count < 1:
        parser.error("Expected nonnegative skip and positive count")
    dest = DEST if (args.skip, args.count) == (0, 20) else DEST.with_name(
        f"waw_part2_skip{args.skip}_take{args.count}.zip")
    if dest.exists():
        return
    prior = json.loads(Path("data/external_validation/waw_tace_part1/cohort.json").read_text())
    excluded = set(map(int, prior["included"].keys() | prior["excluded"].keys()))
    with (Path.home() / "Downloads/ct_hcc_metadata_v2.csv").open(newline="") as input_file:
        annotated = {(int(r["patient_id"]), int(r["ct_phase"]))
                     for r in csv.DictReader(input_file) if int(r["tumor_count"])}
    with ZipFile(RemoteZip(URL)) as source:
        by_patient = {}
        for member in source.namelist():
            match = re.fullmatch(r"(\d+)_(\d)_scan\.nii\.gz", Path(member).name)
            if match:
                patient, phase = map(int, match.groups())
                if patient not in excluded and (patient, phase) in annotated:
                    by_patient.setdefault(patient, {})[phase] = member
        ids = sorted(by_patient)[args.skip:args.skip + args.count]
        if len(ids) != args.count:
            raise ValueError("Insufficient annotated patients for this range")
        members = [next(by_patient[patient][phase] for phase in (2, 1, 3, 0)
                        if phase in by_patient[patient]) for patient in ids]
    cache = DEST.parent / "waw_part2_selected_ct"
    cache.mkdir(exist_ok=True)

    def fetch(member):
        path = cache / Path(member).name
        if not path.exists():
            pending = path.with_suffix(".pending")
            with ZipFile(RemoteZip(URL)) as source, source.open(member) as src, pending.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            pending.replace(path)
        print(f"Fetched {member}", flush=True)
        return path

    with ThreadPoolExecutor(max_workers=5) as executor:
        files = list(executor.map(fetch, members))
    pending = dest.with_suffix(".pending")
    with ZipFile(pending, "w", ZIP_STORED) as target:
        for member, path in zip(members, files):
            target.write(path, member)
    pending.replace(dest)



if __name__ == "__main__":
    main()
