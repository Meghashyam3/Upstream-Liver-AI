"""Immutable review snapshots stored separately from original model masks."""

import gzip
from datetime import datetime
from io import BytesIO
from uuid import uuid4

import nibabel as nib
import numpy as np
from fastapi import HTTPException
from fpdf import FPDF

from app.imaging import png, regions
from app.records import Revision, Quality, Agreement
from app.agreement import compare, scores


def quality(liver,lesion,affine,unit):
    flags=[]
    total=int(np.count_nonzero(liver))
    scale={"mm":1,"meter":1000,"micron":0.001}.get(unit)
    if not total:
        flags.append("Empty liver mask.")
    elif scale:
        ml=total*abs(np.linalg.det(affine[:3,:3]))*scale**3/1000
        if ml<500 or ml>3500:
            flags.append(f"Liver mask {ml:.0f} mL outside the configured research range (500-3500 mL).")
    else:
        flags.append("Unknown spacing units. Physical volume unavailable.")
    if any(face.any() for axis in range(3) for face in (np.moveaxis(liver,axis,0)[0],np.moveaxis(liver,axis,0)[-1])):
        flags.append("Liver mask touches the scan boundary. Check coverage.")
    if np.count_nonzero(lesion)>.4*total:
        flags.append("Candidate mask exceeds 40% of liver volume.")
    return flags

from object_storage import cache_key, local_copy, put, remove


def canonical(data, affine):
    return nib.as_closest_canonical(nib.Nifti1Image(data, affine))


def grid(scan_id):
    with local_copy(cache_key(scan_id)) as file, np.load(file) as z:
        if "affine" not in z:
            raise HTTPException(
                409,
                "Legacy scan. Use the original viewer or re-upload the CT for verified geometry.",
            )
        return z["hu"], z["affine"], str(z["spatial_unit"])


def masks(rev):
    with local_copy(rev.prefix + "masks.npz") as file, np.load(file) as z:
        return z["liver"], z["lesion"]


def stroke_masks(liver, lesion, strokes):
    for stroke in strokes:
        x, y, k = stroke.point
        if not all(0 <= i < n for i, n in zip((x, y, k), lesion.shape)):
            raise HTTPException(422, "Brush outside scan")
        mask = lesion if stroke.layer == "lesion" else liver
        r = stroke.radius
        a, b = max(0, x - r), max(0, y - r)
        patch = mask[a : x + r + 1, b : y + r + 1, k]
        u, v = np.ogrid[a : a + patch.shape[0], b : b + patch.shape[1]]
        patch[(u - x) ** 2 + (v - y) ** 2 <= r * r] = stroke.paint


from app.measurements import measure, rounded, included


class ResearchPDF(FPDF):
    def header(self):
        self.set_font("Helvetica","B",10)
        self.set_text_color(12,93,86)
        self.cell(0,9,"UPSTREAM    /    Research use only. Not for clinical decisions.",new_x="LMARGIN",new_y="NEXT")
        self.set_text_color(28,44,58)
        self.set_font("Helvetica",size=9)


def report(scan,rev,job,hu,liver,lesion,spacing,metrics):
    pdf=ResearchPDF()
    pdf.add_page()
    def line(text):
        pdf.multi_cell(0,5,str(text).encode("latin1","replace").decode("latin1"),new_x="LMARGIN",new_y="NEXT")
    meta=job.result or {}
    line(f"SUB-{scan.patient_id:06d}   Study {scan.id}   {rev.status}   Revision {rev.number}")
    line(f"{meta.get('details',{}).get('label','')}   Acquired {job.study or 'unknown'}   Run {job.started or scan.created_at} UTC")
    line(job.model)
    line(f"Reviewer {rev.author if rev.number else 'AI'}   {rev.created:%Y-%m-%d %H:%M} UTC")
    line("Candidate   /   Decision   /   Slices   /   Long x short, maximum 3D, equivalent sphere (mm)   /   Volume (mL)   /   Mean +/- SD (HU)")
    kept=[rounded(f) for f in rev.findings if f["decision"]!="Dismissed"]
    for f in kept:
        line(f"C{f['id']}   {f['decision']}   {f['slices']}   {f.get('long_mm','-')} x {f.get('short_mm','-')}   {f.get('max3d_mm','-')}   {f.get('diameter') or '-'}   {f['ml'] if f['ml'] is not None else '-'}   {f['mean_hu']} +/- {f['sd_hu']}")
    if not kept:
        line("No retained candidates.")
    line("Notes: "+(rev.notes or "-"))
    shown=included(lesion,rev.findings)
    for f in kept:
        if f["decision"]!="Accepted":
            continue
        if pdf.get_y()>211:
            pdf.add_page()
        line(f"C{f['id']}   Axial / Coronal / Sagittal")
        y=pdf.get_y()
        for col,axis in enumerate((2,1,0)):
            key=[slice(None)]*3
            key[axis]=f["point"][axis]
            images=[a[tuple(key)] for a in (hu,liver,shown)]
            w,h=np.delete(spacing,axis)*images[0].shape
            factor=min(60/w,47/h)
            pdf.image(BytesIO(png(*images)),x=10+col*63,y=y,w=w*factor,h=h*factor)
        pdf.set_y(y+49)
    if liver.any():
        from PIL import Image
        step=max(1,max(liver.shape)//360)
        sample=liver[::step,::step,::step]
        depth=sample[:,::-1,:].argmax(1).astype(float)
        valid=sample.any(1)
        du,dv=np.gradient(depth)
        shade=np.clip((1-.25*du+.45*dv)/np.sqrt(1+du**2+dv**2),.2,1)
        rgb=shade[...,None]*np.array([66,158,226])
        rgb[~valid]=[16,29,39]
        rgb[shown.any(axis=1)[::step,::step]]=[255,177,37]
        thumb=BytesIO()
        Image.fromarray(rgb[::-1,::-1].transpose(1,0,2).astype("uint8")).save(thumb,"PNG")
        if pdf.get_y()>222: pdf.add_page()
        line("Anterior depth projection / retained candidates in amber")
        ratio=(liver.shape[0]*spacing[0])/(liver.shape[2]*spacing[2])
        pdf.image(thumb,w=min(65,44*ratio),h=min(44,65/ratio))
    line("Dismissed appendix: "+(", ".join("C"+str(f["id"]) for f in rev.findings if f["decision"]=="Dismissed") or "None"))
    line("Automated results may omit lesions or mark healthy tissue. Verify against the original CT.")
    line("Run manifest SHA-256 "+str(meta.get("manifest_hash","unavailable")))
    if "lesion_dice" in metrics:
        pdf.add_page()
        line("Agreement with original AI lesion mask / research only")
        for key,value in metrics.items():
            line(key.replace("_"," ")+" = "+str(value if value is not None else "Unavailable"))
    if any("model_mean" in f for f in rev.findings):
        line("Uncalibrated model scores (mean / p90). Not cancer risk.")
        for f in rev.findings:
            if "model_mean" in f:
                line(f"C{f['id']}   {f['model_mean']} / {f['model_p90']}")
    return bytes(pdf.output())


def snapshot(
    db,
    scan,
    job,
    number,
    notes,
    status,
    hu,
    affine,
    unit,
    liver,
    lesion,
    decisions=None, previous=None, probabilities=None, parent=None, seconds=0,
):
    labels, findings = regions(lesion, affine, unit)
    measure(labels,findings,hu,affine,unit)
    if previous is not None:
        old,prior=previous
        original=old[1]
        changed=original!=lesion
        from scipy import ndimage
        affected=set(np.unique(labels[ndimage.binary_dilation(changed,structure=np.ones((3,3,3)))])) if changed.any() else set()
        for f in findings:
            f["edited"]=f["id"] in affected or tuple(f["point"]) in prior
    if probabilities is not None:
        scores(labels,findings,probabilities)
    elif parent is not None:
        prior_scores={tuple(f["point"]):f for f in parent.findings}
        for f in findings:
            old=prior_scores.get(tuple(f["point"]),{})
            if not f.get("edited") and "model_mean" in old:
                f.update(model_mean=old["model_mean"],model_p90=old["model_p90"])
    del labels
    for finding in findings:
        finding["decision"] = (decisions or {}).get(str(finding["id"]), "Pending")
    prefix = f"reviews/{scan.id}/{uuid4().hex}/"
    rev = Revision(
        scan_id=scan.id,
        number=number,
        notes=notes,
        status=status,
        created=datetime.utcnow(),
        author=job.owner,
        findings=findings,
        prefix=prefix,
    )
    stream = BytesIO()
    np.savez_compressed(stream, liver=liver, lesion=lesion)
    stream.seek(0)
    prior_data=getattr(db.get(Agreement,parent.id),"data",{}) if parent else {}
    metrics={"review_seconds":prior_data.get("review_seconds",0)+seconds}
    if status=="Finalized":
        base=db.query(Revision).filter_by(scan_id=scan.id,number=0).one()
        original=masks(base)[1]
        metrics.update(compare(original,included(lesion,findings),affine,unit,
                               sum(f["decision"]=="Dismissed" for f in findings)))
    pdf = report(scan,rev,job,hu,liver,lesion,np.linalg.norm(affine[:3,:3],axis=0),metrics)
    try:
        put(prefix + "masks.npz", stream)
        put(prefix + "report.pdf", BytesIO(pdf))
        db.add(rev)
        scan.status = status
        scan.clinical_notes = notes
        scan.report_path = prefix + "report.pdf"
        db.flush()
        db.add(Agreement(revision=rev.id,data=metrics))
        db.add(Quality(revision=rev.id,flags=quality(liver,lesion,affine,unit)))
    except Exception:
        discard(rev)
        raise
    return rev


def discard(rev):
    for suffix in ("report.pdf", "masks.npz", "surfaces-v1.gz","surfaces-v2.gz"):
        remove(rev.prefix + suffix)


def export(mask, affine, unit, digest=None):
    orientation = nib.orientations.ornt_transform(
        nib.orientations.axcodes2ornt(("R", "A", "S")),
        nib.orientations.io_orientation(affine),
    )
    native = nib.orientations.apply_orientation(mask, orientation)
    img = nib.Nifti1Image(native.astype("uint8"), affine)
    img.header.set_xyzt_units(unit)
    if digest:
        img.header["descrip"] = "SHA256 " + digest
    return gzip.compress(img.to_bytes(), compresslevel=2)
