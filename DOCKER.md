# Run Upstream locally

For the new research interface, see [PORTAL.md](PORTAL.md). The web build is required before building either the backend image or the full stack.

Use Linux containers and Python 3.11+ for the [model installer](docs/model-setup.md).

Set POSTGRES_PASSWORD, SECRET_KEY, S3_BUCKET, AWS_ACCESS_KEY_ID and
AWS_SECRET_ACCESS_KEY in the local .env file. Use a URL-safe database
password. The standalone PostgreSQL and storage setups already generated
their credentials in this workspace.

## New installation

```powershell
python scripts/setup_models.py
npm.cmd --prefix web ci --legacy-peer-deps
npm.cmd --prefix web run build
docker compose up -d --build --wait
```

For LiTS research scans, sign in, create or select a test patient, and upload
the original CT volume (`.nii` or `.nii.gz`) in **Upload CT** at http://localhost:3000/portal/. The
worker uses TotalSegmentator 297 and 591 on CPU. Both default model directories
in weights/ are mounted read-only. Upload complete DICOM series together or as ZIP.

Streamlit listens at http://localhost:8501 and FastAPI at
http://localhost:8000/docs. Redis, PostgreSQL, and S3 are reachable by
service name on the Compose network. The named volumes preserve their data
across container restarts.

## Use the existing local PostgreSQL and object storage data

Stop the two standalone services before reattaching their volumes. Compose
treats these volumes as external in this mode.

```powershell
docker compose -p upstream-clinical -f compose.postgres.yaml stop
docker compose -p upstream-clinical-storage -f compose.storage.yaml stop
docker compose -f docker-compose.yml -f compose.existing-data.yaml --profile dicom up -d --build --wait
```

This also starts the DICOM listener on localhost port 11112 and preserves
the standalone host ports for PostgreSQL and S3. For a fresh installation,
enable the listener by adding --profile dicom before the up command.

## Optional local C-STORE listener

Send one complete de-identified CT series in a single association, then release it normally.
A slice acknowledgment confirms temporary receipt only. The listener validates the series after release,
then dispatches one volume. Check logs for conversion failures. Single slices, mixed series and aborted
transfers cannot be analyzed. The listener is for local testing only. Use the portal for review.

## Operations

Use the same Compose files and profiles when checking status, collecting
logs, or taking the stack down. For example, for the existing-data stack:

```powershell
docker compose -f docker-compose.yml -f compose.existing-data.yaml --profile dicom ps
docker compose -f docker-compose.yml -f compose.existing-data.yaml logs worker
```
