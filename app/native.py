"""Single-user loopback portal with one persistent SQLite job queue."""
import json
import logging
import msvcrt
import os
from pathlib import Path
import sys
import threading

import uvicorn

root = Path(__file__).resolve().parents[1]
home = root / ".upstream"


def main(port):
    with (home / "server.lock").open("a+b") as lock:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        serve(port)


def serve(port):
    os.environ.update(
        SECRET_KEY=json.loads((home / "settings.json").read_text())["secret"],
        DATABASE_URL="sqlite:///" + (home / "workspace.db").as_posix(),
        UPSTREAM_LOCAL_DIR=str(home / "objects"), S3_BUCKET="local",
        TOTALSEG_LIVER_MODEL_DIR=str(root / "weights/297"),
        TOTALSEG_LESION_MODEL_DIR=str(root / "weights/591"),
        OMP_NUM_THREADS="4", MKL_NUM_THREADS="4", nnUNet_compile="false",
        ALLOW_REGISTRATION="1", PYTHONPATH=os.pathsep.join(map(str, [root, root / "src"])),
        PYTHON_DOTENV_DISABLED="1", REDIS_URL="memory://",
    )
    from app.api import app
    from app.runner import analyze, recover_interrupted
    from app.records import Job
    from database import SessionLocal, engine
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA journal_mode=WAL")
    recover_interrupted()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False))
    done = threading.Event()

    def worker():
        while not done.wait(1):
            try:
                with SessionLocal() as db:
                    item = db.query(Job.id).filter_by(state="queued").order_by(Job.created).first()
                if item:
                    analyze.run(item[0])
            except Exception:
                logging.exception("Local worker error")

    def shutdown():
        while not done.wait(1):
            if (home / "stop").exists():
                server.should_exit = True
                return

    thread = threading.Thread(target=worker)
    thread.start()
    threading.Thread(target=shutdown, daemon=True).start()
    status = home / "running"
    try:
        status.write_text(str(port))
        server.run()
    finally:
        done.set()
        thread.join()
        status.unlink(missing_ok=True)


if __name__ == "__main__":
    main(int(sys.argv[1]))
