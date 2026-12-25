"""Audit the two original, uncompressed-NIfTI LiTS ZIP releases case by case."""
import hashlib
import json
import re
import sys
import tempfile
import zipfile
from pathlib import Path

import nibabel as nib
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "reports/nnunet_liver"


def extract(src, dst):
    digest = hashlib.sha256()
    with dst.open("wb") as out:
        while chunk := src.read(4 << 20):
            out.write(chunk)
            digest.update(chunk)
    return digest.hexdigest()


def inspect(paths):
    ct, mask = [nib.load(p) for p in paths]
    counts = np.zeros(3, dtype=np.int64)
    row = dict(shape=list(ct.shape), spacing=list(map(float, ct.header.get_zooms()[:3])),
               orientation="".join(nib.aff2axcodes(ct.affine)), mask_shape=list(mask.shape))
    if len(ct.shape) != 3 or ct.shape != mask.shape or not np.allclose(ct.affine, mask.affine, atol=.01, rtol=0):
        return dict(row, exclusion="CT/mask geometry mismatch")
    if not np.isfinite(ct.affine).all() or abs(np.linalg.det(ct.affine[:3,:3])) < 1e-8:
        return dict(row, exclusion="Invalid geometry")
    peak, chosen = -1, 0
    low, high = np.inf, -np.inf
    for start in range(0, ct.shape[2], 8):
        sl = np.s_[:, :, start:start+8]
        image, labels = np.asarray(ct.dataobj[sl]), np.asarray(mask.dataobj[sl])
        if not np.isfinite(image).all() or not np.isin(labels, [0,1,2]).all():
            return dict(row, exclusion="Invalid intensity or mask label")
        low, high = min(low, image.min()), max(high, image.max())
        counts += np.bincount(labels.astype(np.uint8).ravel(), minlength=3)
        areas = (labels == 2).sum(axis=(0,1))
        i = int(areas.argmax())
        if areas[i] > peak:
            peak, chosen = areas[i], start + i
    if not counts[1] or low == high:
        return dict(row, exclusion="Empty liver or constant CT")
    if peak == 0:
        chosen = ct.shape[2]//2
    image = np.asarray(ct.dataobj[:,:,chosen],dtype=np.float32).T
    labels = np.asarray(mask.dataobj[:,:,chosen]).T
    rgb = np.repeat((np.clip((image+100)/300,0,1)*255).astype(np.uint8)[:,:,None],3,axis=2)
    for lab,color in [(1,[40,200,70]),(2,[255,40,30])]:
        region = labels==lab
        rgb[region] = .65*rgb[region] + .35*np.asarray(color)
    return dict(row, hu_range=[float(low),float(high)], label_voxels=counts.tolist(),
                tumor_ml=round(float(counts[2]*np.prod(row["spacing"])/1000),3)), Image.fromarray(rgb).resize((240,240))


def main():
    OUT.mkdir(exist_ok=True,parents=True)
    index = {}
    for archive in sys.argv[1:]:
        with zipfile.ZipFile(archive) as z:
            for name in z.namelist():
                match=re.fullmatch(r"(volume|segmentation)-(\d+)\.nii",Path(name).name)
                if match:
                    key=(match[1],int(match[2]))
                    if key in index:
                        raise ValueError(f"Duplicate {key}")
                    index[key]=(archive,name)
    ids=sorted({i for _,i in index})
    rows, previews, seen = [], {}, {}
    for i in ids:
        row={"id":i}
        with tempfile.TemporaryDirectory() as tmp:
            paths=[]
            for prefix in ("volume","segmentation"):
                if (prefix,i) not in index:
                    break
                archive,name=index[prefix,i]
                path=Path(tmp)/Path(name).name
                with zipfile.ZipFile(archive) as z, z.open(name) as source:
                    row[prefix+"_sha256"]=extract(source,path)
                paths.append(path)
            if len(paths)!=2:
                row["exclusion"]="Missing scan or mask"
            else:
                result=inspect(paths)
                if isinstance(result,tuple):
                    result,previews[i]=result
                row.update(result)
                digest=row["volume_sha256"]
                if digest in seen:
                    row["exclusion"]=f"Duplicate CT file of {seen[digest]}"
                seen[digest]=i
        rows.append(row)
        print(i,row.get("exclusion","OK"),flush=True)
    usable=[r for r in rows if "exclusion" not in r]
    # Spread large, small, and absent tumor burdens across reproducible patient folds.
    order=sorted(usable,key=lambda r:(r["tumor_ml"],r["id"]))
    folds=[[] for _ in range(5)]
    for j,r in enumerate(order):
        folds[j%5].append(f"LITS_{r['id']:03d}")
    keys=sorted(k for f in folds for k in f)
    splits=[dict(train=sorted(set(keys)-set(f)),val=sorted(f)) for f in folds]
    for filename,value in [("audit.json",rows),("splits_final.json",splits)]:
        (OUT/filename).write_text(json.dumps(value,indent=2))
    from PIL import ImageDraw
    pos=[r for r in order if r["tumor_ml"]>0]
    selected=[order[0],pos[0],pos[len(pos)//2],pos[-1]]
    panel=Image.new("RGB",(480,528))
    draw=ImageDraw.Draw(panel)
    for j,r in enumerate(selected):
        x,y=j%2*240,j//2*264
        panel.paste(previews[r["id"]],(x,y))
        draw.text((x,y+240),f"LiTS {r['id']} | {r['tumor_ml']} mL",fill="white")
    panel.save(OUT/"audit_overlays.png")


if __name__=="__main__":
    main()
