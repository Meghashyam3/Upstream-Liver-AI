# Upstream Liver AI

**Upload a liver CT, inspect AI predictions in 2D and 3D, and export a review that preserves the original result.**

Upstream is a self-hosted research workspace for liver CT analysis. It runs two pretrained TotalSegmentator models on a CPU and turns their predictions into a list of regions a reviewer can inspect, measure, correct or dismiss. Anyone can explore a real example without an account, a GPU or a scan of their own.

[**Try Demo**](https://meghashyam3.github.io/Upstream-Liver-AI/) · [How it works](#how-a-scan-becomes-a-review) · [Compare tools](#how-upstream-compares) · [Run locally](#run-the-full-workspace)

> **Research use only.** The models can miss lesions and flag healthy tissue. A highlighted region is a prediction, not a diagnosis. Results require independent review.

## Why we built Upstream

The demo scan shows the problem that motivated this project. The model highlighted two regions. **C2 overlaps the tumor marked in the reference annotation. C1 has no matching annotation.** A count of “two lesions” would hide that distinction. Even for C2, overlap alone tells us little about how closely the predicted boundary follows the reference.

We wanted reviewers to be able to answer three questions without switching tools.

- **Where is the prediction?** Select a candidate to jump to its location in all three views.
- **What does the underlying scan show?** Hide the colored overlays, adjust the CT contrast and inspect neighboring slices.
- **What did the reviewer change?** Keep the original AI output, save corrections as revisions and export the reviewed result.

We also wanted a student or developer to be able to run the complete workflow on a CPU. The public example loads saved predictions immediately. The full installation runs inference on the machine hosting the application, so a new upload takes longer.

## How a scan becomes a review

1. **Import a study.** Choose a subject and upload a de-identified NIfTI volume or DICOM series. A background worker processes the study while the reviewer can return to the worklist.
2. **Locate the liver.** TotalSegmentator Dataset 297 predicts the liver on a coarser 3 mm grid. The application uses this mask to select a smaller region of the original CT, with a margin around the liver.
3. **Find possible lesions.** Dataset 591 analyzes the cropped region. Upstream applies the liver mask, maps predictions back to the scan and groups connected regions into candidates. This saves computation, but an inaccurate liver boundary can also exclude part of a lesion.
4. **Inspect and correct.** Compare linked slices with the 3D surface, check measurements, accept or dismiss candidates, and use the brush and eraser to adjust boundaries. Reviewers can also mark a region the model missed.
5. **Save and share.** Resume a draft or finalize a revision. Export a PDF report, structured CSV or JSON results, or segmentation files in NIfTI or DICOM format.

## How Upstream compares

| Tool | When to use it |
| --- | --- |
| [TotalSegmentator](https://github.com/wasserth/TotalSegmentator) | You want to generate segmentation masks for a range of anatomical structures or integrate a model into your own pipeline. Upstream uses its pretrained weights. |
| [MedSeg](https://medseg.ai/) | You want a general browser-based workspace for manual or AI-assisted medical image segmentation. |
| **Upstream Liver AI** | You want a liver-specific workflow that connects CPU inference, candidate-by-candidate review, editable masks, revision history and exports in one self-hosted application. |

The project’s contribution is the workflow around the models. We have not established higher detection accuracy than other tools. The example below illustrates one case, and performance on new scans can vary with scan protocol, lesion size and image quality.

## Explore a scan without an account

[**Try Demo**](https://meghashyam3.github.io/Upstream-Liver-AI/) opens a real, precomputed liver CT study in your browser. No login, installation or upload is required. The initial download is about 55 MB. To analyze your own scans, [run the full workspace locally](#run-the-full-workspace).

Select **C2** to see a prediction overlapping the annotated tumor. **C1** has no matching annotation. Toggle overlays, browse linked axial, coronal and sagittal slices, or rotate the 3D reconstruction. Choose **Download report** for a PDF of the saved revision. To try a review, accept or dismiss candidates, edit a mask, then select **Save draft**. Saving mask edits recalculates candidates and resets their decisions. **Finalize review** locks that revision. Reopen it to create a new one. **Saved exports** includes NIfTI masks, CSV, JSON, derived DICOM and the complete ZIP. Demo revisions stay in the current browser tab and survive reloads. **Reset demo** clears them. This single case illustrates a review workflow and cannot establish accuracy.

### Optional local preview

With Node.js 22, npm and Python 3 installed, run these commands from the repository root.

```sh
npm --prefix web ci --legacy-peer-deps
npm --prefix web run build
python scripts/run_demo.py
```

Leave the terminal open and visit `http://127.0.0.1:3000/portal/trial/` in your browser. This address works only while the preview is running on port 3000. Stop the preview with Ctrl+C before starting the full stack. The preview server only serves the static site and simulated session responses.

## Run the full workspace

The authenticated application supports NIfTI and DICOM intake, queued CPU inference, subject and study management, manual edits, saved drafts, review history, and PDF, CSV, JSON, NIfTI and DICOM exports.

| Component | Role |
| --- | --- |
| Next.js and React | Static portal and interactive viewer |
| FastAPI and PostgreSQL | Access control, study records and revisions |
| Celery and Redis | Background jobs and session state |
| PyTorch and nnU-Net | CPU liver localization and lesion segmentation |
| SeaweedFS | S3-compatible storage for uploads and results |

### Windows quick start

Clone into a short, writable folder on a Windows x64 PC. Avoid cloud-synced folders because the app stores studies and credentials locally. In PowerShell at the repository root run

```powershell
.\setup.bat
```

First launch requires internet and several GB of disk space. Setup installs portable Python and Node, builds the portal and downloads or verifies both CPU models. When the website opens, try the bundled demo or register, add a subject and upload a de-identified CT.

| Command | Behavior |
| --- | --- |
| `.\setup.bat` | First launch uses a running Linux Docker engine with Compose if available, otherwise native Windows. Later launches reuse the last successful mode. |
| `.\setup.bat --docker` | Uses a dedicated Compose project. Start Docker Desktop first. |
| `.\setup.bat --native` | Uses SQLite, local files and a single CPU worker. No Docker required. |
| `.\setup.bat --stop` | Stops both managed modes and preserves data. Add `--native` or `--docker` to stop just one. Finish active jobs first. |

Add `--no-browser` to print the local URL without opening it. The default port is 3000. Setup selects another available port if necessary. Each mode has separate accounts and studies. Native sessions expire on shutdown. Native mode supports browser DICOM upload and omits the optional network receiver and legacy Streamlit service.

Keep `.upstream` private and in place. It holds generated credentials, native studies, logs and the Docker project identity. Back up Docker volumes separately. For native startup failures see `.upstream/native.log`. If PyTorch reports missing runtime DLLs, install Microsoft's Visual C++ x64 runtime.

### Manual Docker setup

Both pretrained models download directly from TotalSegmentator. Use Python 3.11+ and allow about 341 MiB of downloads. No custom checkpoint or credentials are needed for the models.

```sh
python scripts/setup_models.py
python scripts/setup_models.py --check
```

For offline installation, supply both official ZIP files with `python scripts/setup_models.py --liver-archive path/to/297.zip --lesion-archive path/to/591.zip`. The installer verifies the model files.

### Local setup

1. Install Docker with Linux containers and Compose v2.24.4 or later. Allow four CPU cores and enough memory for the worker and API. Their default limits are 12 GiB and 6 GiB. Build the portal using the two npm commands in the demo section.
2. On a fresh installation, copy `.env.example` to `.env`. Run `python -c "import secrets; print(secrets.token_hex(32))"` four times and use a separate value for each blank setting. Keep the existing secrets and Docker volumes when upgrading.
3. Run these commands from the repository root.

```sh
docker compose config --quiet
docker compose up -d --build --wait
docker compose ps
docker compose exec -T worker python -m app.monitor
```

Open [Upstream](http://localhost:3000/portal/), register a local reviewer, and disable registration after onboarding by setting `ALLOW_REGISTRATION=0` and recreating the backend. Use `docker compose stop` to stop services while retaining volumes.

Keep this setup private. Use only authorized, de-identified data. The default services bind to the local machine. Keep backups of the database, object storage and configuration together. Avoid deleting volumes when stopping Docker. Export bundles can contain CT images. Never commit uploads, exports, databases, credentials or model weights.

## Data and model credits

The demo uses **CRLM-CT-1072** from [The Cancer Imaging Archive](https://www.cancerimagingarchive.net/collection/colorectal-liver-metastases/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Upstream converted and reoriented the CT and generated overlays, measurements and 3D surfaces. The data license applies to the source data. Keep the attribution and change notice with redistributed demo assets.

Simpson, A. L., Peoples, J., Creasy, J. M., Fichtinger, G., Gangai, N., Lasso, A., Keshava Murthy, K. N., Shia, J., D'Angelica, M. I., & Do, R. K. G. (2023). [Preoperative CT and Survival Data for Patients Undergoing Resection of Colorectal Liver Metastases (Version 2)](https://doi.org/10.7937/QXK2-QG03). The Cancer Imaging Archive.

See [TotalSegmentator](https://github.com/wasserth/TotalSegmentator), the [liver lesion model publication](https://doi.org/10.1007/s10278-025-01716-y), and [nnU-Net](https://github.com/MIC-DKFZ/nnUNet) for model details, citations and terms.
