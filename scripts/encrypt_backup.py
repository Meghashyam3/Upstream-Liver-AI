"""Encrypt a consistent backup directory with the operator's public key."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tarfile

def encrypt(root, output, recipient):
    root=root.resolve(strict=True)
    if not root.is_dir() or output.resolve().is_relative_to(root):
        raise ValueError("Use a backup directory and a separate destination")
    gpg=shutil.which("gpg") or r"C:\Program Files\Git\usr\bin\gpg.exe"
    with output.open("xb") as dest:
        try:
            with subprocess.Popen([gpg,"--batch","--encrypt","--recipient",recipient,
                                   "--output","-"],stdin=subprocess.PIPE,stdout=dest) as child:
                with child.stdin as pipe, tarfile.open(fileobj=pipe,mode="w|") as archive:
                    archive.add(root,arcname="backup")
                if child.wait():
                    raise RuntimeError("Encryption failed")
        except BaseException:
            dest.close()
            output.unlink(missing_ok=True)
            raise

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("directory",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("fingerprint")
    args=parser.parse_args()
    encrypt(args.directory,args.output,args.fingerprint)
