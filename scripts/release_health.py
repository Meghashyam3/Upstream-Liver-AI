"""One-shot local alert for a scheduler. No identifiers or network notifications."""
import argparse
import json
import subprocess
import sys

def compose(*args):
    return subprocess.check_output(["docker","compose",*args],text=True,timeout=20,stderr=subprocess.DEVNULL)

def check(private=False):
    services={"backend","worker","db","storage","redis"}
    if private:
        services.add("gateway")
    rows=compose("ps","--format","json").strip()
    rows=json.loads(rows) if rows.startswith("[") else [json.loads(line) for line in rows.splitlines()]
    ok={r["Service"] for r in rows if r["State"]=="running" and r.get("Health","") in ("","healthy")}
    issues=["Service unavailable: "+s for s in sorted(services-ok)]
    if "worker" in ok:
        compose("exec","-T","worker","python","-m","app.monitor")
        free=int(compose("exec","-T","worker","python","-c","import shutil;print(shutil.disk_usage('/tmp').free)"))
        if free<5*1024**3:
            issues.append("Less than 5 GiB of worker scratch space")
    if "db" in ok:
        failed=int(compose("exec","-T","db","psql","-U","oncology","-d","oncology_db","-Atc",
               "SELECT count(*) FROM analysis_jobs WHERE state='failed' AND updated > (now() AT TIME ZONE 'UTC') - interval '15 minutes'"))
        if failed:
            issues.append(f"{failed} recent failed job(s). Check Activity.")
    return issues

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--private",action="store_true")
    try:
        alerts=check(parser.parse_args().private)
    except (ValueError, OSError, subprocess.SubprocessError):
        alerts=["Health probe failed. Check Docker, database and worker dependencies."]
    if alerts:
        print("ALERT",*alerts,sep="\n",file=sys.stderr)
        sys.exit(1)
    print("Services, worker, recent jobs and scratch space passed")
