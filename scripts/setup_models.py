"""Install the pinned CPU inference models. Requires Python 3.11+."""
import argparse
import os
from pathlib import Path
import shutil
import sys
import tempfile
from urllib.parse import urlsplit
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from model_files import MODELS, verify

BASE = "https://github.com/wasserth/TotalSegmentator/releases/download"


def download(url, path, limit):
    if urlsplit(url).scheme != "https":
        raise ValueError("Only HTTPS model downloads are allowed.")
    try:
        with urlopen(url, timeout=90) as response, path.open("xb") as out:
            if urlsplit(response.url).scheme != "https":
                raise ValueError()
            while block := response.read(1024 * 1024):
                if out.tell() + len(block) > limit:
                    raise ValueError()
                out.write(block)
    except Exception:
        raise RuntimeError(f"Download failed for {path.name}. Check access or supply a local file.") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--liver-archive", type=Path, help="Official Dataset297 ZIP")
    parser.add_argument("--archive", "--lesion-archive", type=Path, help="Official Dataset591 ZIP")
    parser.add_argument("--check", action="store_true", help="Verify files without installing")
    args = parser.parse_args()
    for number, local in (("297", args.liver_archive), ("591", args.archive)):
        tag, dataset, trainer, size, digest, files = MODELS[number]
        dest = ROOT / "weights" / number
        missing = []
        for name, expected in files.items():
            if (dest / name).exists():
                verify(dest / name, expected)
            else:
                missing.append(name)
        if missing and args.check:
            raise ValueError(f"Missing Dataset{number} files: {missing}")
        if missing:
            dest.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=dest) as work:
                tmp = Path(work)
                archive = local or tmp / "release.zip"
                if local is None:
                    print(f"Downloading TotalSegmentator {number}...", flush=True)
                    download(f"{BASE}/{tag}/{dataset}.zip", archive, size)
                verify(archive, digest)
                with ZipFile(archive) as z:
                    for name in missing:
                        staged = tmp / Path(name).name
                        with z.open(f"{dataset}/{trainer}/{name}") as src, staged.open("xb") as out:
                            shutil.copyfileobj(src, out)
                        verify(staged, files[name])
                for name in missing:
                    target = dest / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.link(tmp / target.name, target)
        print(f"Dataset{number} verified in {dest}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError) as exc:
        sys.exit(str(exc))
