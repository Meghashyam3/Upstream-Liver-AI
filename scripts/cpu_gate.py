"""Run in a Linux worker container with three read-only CT paths."""
import json, os, resource, subprocess, sys, tempfile, time
from pathlib import Path
import numpy as np

def run(path, count, dest):
    env=dict(os.environ, OMP_NUM_THREADS=str(count), MKL_NUM_THREADS=str(count))
    dest.mkdir()
    (dest/"scan.nii.gz").symlink_to(path)
    start=time.monotonic()
    subprocess.run([sys.executable,"-m","app.predict",str(dest)],env=env,check=True,timeout=900)
    return round(time.monotonic()-start,2)

def dice(a,b):
    a,b=[np.load(p,mmap_mode="r") for p in [a,b]]
    assert a.shape==b.shape
    n=int(a.sum()+b.sum())
    return round(2*int((a&b).sum())/n,6) if n else 1

if __name__=="__main__":
    assert len(sys.argv)==4
    passed=True
    print(next(l.strip() for l in Path("/proc/cpuinfo").read_text().splitlines() if "model name" in l))
    for index,path in enumerate(sys.argv[1:],1):
        with tempfile.TemporaryDirectory() as root:
            a,b=Path(root)/"base",Path(root)/"candidate"
            left=run(path,4,a)
            right=run(path,3,b)
            scores=[dice(a/name,b/name) for name in ("liver.npy","lesion.npy")]
            ram=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1048576
            print("CASE",index,left,right,scores,round(ram,2),flush=True)
            passed &= min(scores)>=.98 and right<left and right<=600 and ram<12
    print("Gate passed",passed)
    sys.exit(0 if passed else 1)
