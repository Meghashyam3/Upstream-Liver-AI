"""Build an authorized single-revision research archive on temporary disk."""
from tempfile import TemporaryFile
from zipfile import ZipFile, ZIP_DEFLATED
from importlib.metadata import version
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from object_storage import local_copy
from app.review import grid, canonical, masks, export, included
from app.interchange import dicom_package


def versions():
    return {name:version(name) for name in ("torch","nnunetv2","numpy","scipy","nibabel","highdicom","pydicom")}


def package(sid, rev, job, code, download, metrics):
    meta=job.result or {}
    if not meta.get("manifest"):
        raise HTTPException(409,"Run manifest unavailable for this legacy study.")
    raw, affine, unit=grid(sid)
    liver, lesion=masks(rev)
    lesion=included(lesion,rev.findings)
    digest=meta["manifest_hash"]
    output=TemporaryFile()
    try:
        with ZipFile(output,"w",ZIP_DEFLATED,compresslevel=1) as archive:
            for name,mask in (("liver",liver),("lesion",lesion)):
                archive.writestr(name+".nii.gz",export(mask,affine,unit,digest))
            with dicom_package(canonical(raw,affine),unit,liver,lesion,code,digest,rev.number>0) as dicom:
                with ZipFile(dicom) as files:
                    for name in files.namelist():
                        archive.writestr("dicom/"+name,files.read(name))
            with local_copy(rev.prefix+"report.pdf") as pdf:
                archive.write(pdf,"report.pdf")
            archive.writestr("candidates.csv",download("csv").body)
            if "lesion_dice" in metrics:
                archive.writestr("agreement.csv",download("agreement").body)
            archive.writestr("manifest.json",meta["manifest"])
            import json
            archive.writestr("review.json",json.dumps(download("json"),default=str))
            archive.writestr("README.txt",f"""Upstream research export / revision {rev.number}
Contains derived CT images and reviewer content. Keep private.
Manifest SHA256 {digest}
Export environment {versions()}
Use the original input as scan.nii.gz in an empty working directory.
For CPU v2 supply weights/297 and weights/591 plus the matching backend image. For older revisions use the original model files and runtime recorded in the manifest.
docker run --rm --network none -e PYTHONPATH=/app:/app/src -e TOTALSEG_LIVER_MODEL_DIR=/models/liver -e TOTALSEG_LESION_MODEL_DIR=/models/totalseg -e OMP_NUM_THREADS=4 -e MKL_NUM_THREADS=4 -v "$PWD:/work" -v "$PWD/weights/297:/models/liver:ro" -v "$PWD/weights/591:/models/totalseg:ro" upstream-clinical-backend python -m app.predict /work
This regenerates AI arrays only. Manual corrections and dismissals are in the exported masks.
CPU kernels, versions and thread counts can affect rounding. Bit identity is not guaranteed.
Scores are uncalibrated. Review seconds measure visible viewer time, including pauses.
Added candidates have no overlap with the initial AI mask. Dismissals count explicit decisions.
""")
        output.seek(0)
    except BaseException:
        output.close()
        raise
    def chunks():
        with output:
            yield from iter(lambda:output.read(1024*1024),b"")
    return StreamingResponse(chunks(),media_type="application/zip",headers={
        "Content-Disposition":f'attachment; filename="study-{sid}-r{rev.number}.zip"'})
