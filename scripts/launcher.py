"""Local Windows installation, invoked by setup.bat from the clone root."""
import argparse
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess as sp
import sys
import time
from urllib.request import urlopen

ROOT = Path.cwd()
HOME = ROOT / ".upstream"
PY = sys.executable


def run(*args, **kw):
    sp.run(args, check=True, **kw)


def available():
    try:
        return (sp.check_output(["docker", "info", "--format", "{{.OSType}}"],
                                timeout=15, stderr=sp.DEVNULL).strip() == b"linux"
                and sp.call(["docker", "compose", "version"], stdout=sp.DEVNULL,
                            stderr=sp.DEVNULL, timeout=10) == 0)
    except (OSError, sp.SubprocessError):
        return False


def free_port(start):
    for port in range(start, start + 100):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No available local port")


def prepare_web():
    web = Path("web")
    digest = hashlib.sha256()
    for base, dirs, files in os.walk(web):
        dirs[:] = sorted(d for d in dirs if d not in {"node_modules", ".next", "out"})
        for name in sorted(files):
            path = Path(base) / name
            if name.endswith(".tsbuildinfo") or name == "next-env.d.ts":
                continue
            digest.update(str(path).encode())
            digest.update(path.read_bytes())
    marker = HOME / "web.sha256"
    if (web / "out/index.html").exists() and marker.exists() and marker.read_text() == digest.hexdigest():
        return
    npm = shutil.which("npm.cmd")
    run(npm, "--prefix", "web", "ci", "--legacy-peer-deps")
    run(npm, "--prefix", "web", "run", "build")
    marker.write_text(digest.hexdigest())


def native_deps():
    uv = HOME / "uv.exe"
    run(uv, "pip", "install", "--python", PY, "--torch-backend", "cpu",
        "-r", "requirements.backend.lock", "fakeredis==2.42.0")
    run(uv, "pip", "check", "--python", PY)
    for file in (HOME / "env/Lib/site-packages/PIL").glob("_imagingmath*.pyd"):
        file.unlink()
    run(PY, "-c", "import torch, torchvision, nnunetv2; assert not torch.version.cuda")


def compose(conf, *args):
    name = conf["project"]
    override = HOME / "compose.json"
    override.write_text(json.dumps({"services": {
        service: {"image": name + ("-frontend" if service == "frontend" else "-backend")}
        for service in ("frontend", "backend", "dicom", "worker")
    }}))
    env = dict(os.environ, **conf["docker"], POSTGRES_VOLUME=name+"-db",
               OBJECT_STORAGE_VOLUME=name+"-objects", ALLOW_REGISTRATION="1",
               TOTALSEG_MODEL_PATH="./weights/591", TOTALSEG_LIVER_MODEL_PATH="./weights/297",
               S3_BUCKET="upstream-research")
    empty = HOME / "empty.env"
    empty.write_text("")
    run("docker", "compose", "--env-file", empty, "-p", name, "-f", "docker-compose.yml",
        "-f", override, *args, env=env)


def native_running():
    # Windows releases the lock even if a crash leaves a stale port file.
    with (HOME / "server.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return True
        return False


def alive(url):
    try:
        with urlopen(url, timeout=2) as response:
            return response.status == 200
    except OSError:
        return False


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--docker", action="store_true")
    modes.add_argument("--native", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--stop", action="store_true")
    opts = parser.parse_args()
    path = HOME / "settings.json"
    if not path.exists():
        if opts.stop:
            return
        path.write_text(json.dumps(dict(project="upstream-"+secrets.token_hex(6),
                                        secret=secrets.token_hex(32))))
    conf = json.loads(path.read_text())
    mode = "native" if opts.native else "docker" if opts.docker else conf.get("last")
    stop = HOME / "stop"
    status = HOME / "running"
    if opts.stop:
        if not opts.docker and native_running():
            stop.touch()
            for _ in range(60):
                if not native_running():
                    break
                time.sleep(1)
            else:
                raise RuntimeError("Check native.log for shutdown status")
        if (opts.docker or not opts.native) and "docker" in conf:
            compose(conf, "stop")
        return
    if not mode:
        mode = "docker" if available() else "native"
    print("Starting Upstream in", mode, "mode", flush=True)
    if mode == "docker" and not available():
        raise RuntimeError("Start Docker Desktop with Linux containers or choose --native for separate data.")
    run(PY, "-B", "scripts/setup_models.py")
    prepare_web()
    proc = None
    if mode == "docker":
        if "docker" not in conf:
            conf["docker"] = {k: secrets.token_hex(16) for k in
                              ("POSTGRES_PASSWORD", "SECRET_KEY", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY")}
            for k, port in dict(PORTAL=3000, BACKEND=8000, DICOM=11112, FRONTEND=8501).items():
                conf["docker"][k+"_PORT"] = str(free_port(port))
            path.write_text(json.dumps(conf))
        port = conf["docker"]["PORTAL_PORT"]
        compose(conf, "up", "-d", "--build", "--wait")
        compose(conf, "exec", "-T", "worker", "python", "-m", "app.monitor")
    elif native_running():
        port = int(status.read_text())
    else:
        native_deps()
        port = free_port(3000)
        stop.unlink(missing_ok=True)
        with (HOME / "native.log").open("ab") as log:
            proc = sp.Popen([PY, "-B", "-m", "app.native", str(port)], stdin=sp.DEVNULL,
                            stdout=log, stderr=sp.STDOUT, creationflags=sp.CREATE_NO_WINDOW)
    url = f"http://127.0.0.1:{port}/portal/"
    for _ in range(120):
        if proc and proc.poll() is not None:
            raise RuntimeError("Native service failed. See .upstream/native.log")
        if alive(url):
            conf["last"] = mode
            path.write_text(json.dumps(conf))
            print("Upstream ready", url)
            if not opts.no_browser:
                os.startfile(url)
            return
        time.sleep(1)
    raise RuntimeError("Timed out waiting for " + url)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, sp.SubprocessError) as error:
        sys.exit(str(error))
