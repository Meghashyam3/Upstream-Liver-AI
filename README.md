# Upstream Liver AI

Upstream is a research workspace for reviewing liver CT scans. It combines a TotalSegmentator 297 liver mask with TotalSegmentator 591 to highlight possible lesions. Reviewers can compare the original CT with the prediction, correct masks, and export a versioned review.

**For research only.** The model can miss lesions and mark healthy tissue. Predictions require independent review. No clinical performance claim is made.

## Explore a scan without an account

The bundled example opens a precomputed CT study. It needs no model weights, database, or upload. Use Node.js 22, npm and Python 3. Run these commands from the repository root.

```sh
npm --prefix web ci --legacy-peer-deps
npm --prefix web run build
python scripts/browser_fixture.py
```

Open [Try demo](http://127.0.0.1:3000/portal/trial/) in a modern browser. Port 3000 must be available. Stop the preview with Ctrl+C before starting the full stack. The preview server only serves the static site and simulated session responses.

Select **C2** to see a prediction overlapping the annotated tumor. **C1** has no matching annotation. Toggle overlays, browse linked axial, coronal and sagittal slices, or rotate the 3D reconstruction. Practice decisions stay in the browser. This single case illustrates a review workflow and cannot establish accuracy.

## Run the full workspace

The authenticated application supports NIfTI and DICOM intake, queued CPU inference, subject and study management, manual edits, saved drafts, review history, and PDF, CSV, JSON, NIfTI and DICOM exports.

| Component | Role |
| --- | --- |
| Next.js and React | Static portal and interactive viewer |
| FastAPI and PostgreSQL | Access control, study records and revisions |
| Celery and Redis | Background jobs and session state |
| PyTorch and nnU-Net | CPU liver localization and lesion segmentation |
| SeaweedFS | S3-compatible storage for uploads and results |

### Required files

Both pretrained models download directly from TotalSegmentator. Use Python 3.11+ and allow about 341 MiB of downloads. No custom checkpoint or credentials are needed for the models.

```sh
python scripts/setup_models.py
python scripts/setup_models.py --check
```

See [model setup](docs/model-setup.md) for verified releases, offline installation and upgrades. The demo uses precomputed results and works without the installer.

### Local setup

1. Install Docker with Linux containers and Compose v2. Build the web frontend using the first two commands above.
2. On a fresh installation, copy `.env.example` to `.env`. Generate a separate random 32-byte hex value for each blank secret. Leave model paths at their defaults and keep credentials local. Preserve existing configuration on upgrades.
3. With the models in place, run the commands below. Check [installation notes](docs/install.md) for memory limits and [Docker instructions](DOCKER.md) for existing volumes.

```sh
docker compose config --quiet
docker compose up -d --build --wait
docker compose ps
docker compose exec -T worker python -m app.monitor
```

Open [Upstream](http://localhost:3000/portal/), register a local reviewer, and disable registration after onboarding by setting `ALLOW_REGISTRATION=0` and recreating the backend. Use `docker compose stop` to stop services while retaining volumes.

Keep this setup private. Use only authorized, de-identified data. Review [operations and access controls](PORTAL.md) before deployment. Export bundles can contain CT images. Never commit uploads, exports, databases, credentials or model weights.

## Data and model credits

The demo uses **CRLM-CT-1072** from [The Cancer Imaging Archive](https://www.cancerimagingarchive.net/collection/colorectal-liver-metastases/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Upstream converted and reoriented the CT and generated overlays, measurements and 3D surfaces. The data license applies to the source data. Keep the attribution and change notice with redistributed demo assets.

Simpson, A. L., Peoples, J., Creasy, J. M., Fichtinger, G., Gangai, N., Lasso, A., Keshava Murthy, K. N., Shia, J., D'Angelica, M. I., & Do, R. K. G. (2023). [Preoperative CT and Survival Data for Patients Undergoing Resection of Colorectal Liver Metastases (Version 2)](https://doi.org/10.7937/QXK2-QG03). The Cancer Imaging Archive.

See [TotalSegmentator](https://github.com/wasserth/TotalSegmentator), the [liver lesion model publication](https://doi.org/10.1007/s10278-025-01716-y), and [nnU-Net](https://github.com/MIC-DKFZ/nnUNet) for model details, citations and terms.
