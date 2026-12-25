"""Round-trip a synthetic object with a disposable GPG home, never the operator's keys."""
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
from encrypt_backup import encrypt

gpg=shutil.which("gpg") or r"C:\Program Files\Git\usr\bin\gpg.exe"
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    home=root/"keys"
    home.mkdir(mode=0o700)
    def absolute(file):
        cyg=Path(gpg).with_name("cygpath.exe")
        if cyg.exists():
            return subprocess.check_output([str(cyg),"-u",str(file)],text=True).strip()
        return str(file)
    os.environ["GNUPGHOME"]=absolute(home)
    def run(*args):
        return subprocess.check_output([gpg,"--batch",*args])
    try:
        run("--pinentry-mode","loopback","--passphrase","","--quick-generate-key",
            "Synthetic Backup <test@example.invalid>","rsa2048","encr","1d")
        fingerprint=next(line.split(":")[9] for line in run("--with-colons","--list-keys").decode().splitlines() if line.startswith("fpr:"))
        data=root/"fixture"
        data.mkdir()
        sample=os.urandom(8192)
        (data/"mask.bin").write_bytes(sample)
        archive=root/"sample.gpg"
        encrypt(data,archive,fingerprint)
        with tarfile.open(fileobj=BytesIO(run("--decrypt",absolute(archive)))) as restored:
            assert restored.extractfile("backup/mask.bin").read()==sample
        print("Synthetic encrypted backup and byte comparison passed")
    finally:
        control=Path(gpg).with_name("gpgconf.exe" if os.name=="nt" else "gpgconf")
        if control.exists():
            subprocess.run([str(control),"--kill","gpg-agent"],check=False)
