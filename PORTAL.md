# Upstream research workspace

The main interface is [Upstream](http://localhost:3000/portal/). Sign in with your existing account. The [Streamlit fallback](http://localhost:8501) remains available for historical arrays. Older results without verified geometry need the source CT uploaded again for physical measurements. Use de-identified research scans only.

## Local installation

Use Linux containers with recent Docker Compose, Node 24 and npm. Set the credentials and review the default model paths described in [DOCKER.md](DOCKER.md). Keep the secrets and model files outside version control. Both model mounts must have plans.json, dataset.json and fold_0/checkpoint_final.pth. Use a fresh random URL-safe database password on a new host. A change to the password in the environment alone will not update an existing database.

```powershell
python scripts/setup_models.py
npm.cmd --prefix web ci --legacy-peer-deps
npm.cmd --prefix web run build
docker compose up -d --build --wait
docker compose ps
```

The backend serves the static Next.js export. Rebuild the web directory before rebuilding the image after UI changes. The API and UI share the same origin. The standalone preview Compose overlay is only for disposable tests with a separate project name and separate volumes. Keep one CPU worker replica with one slot. Startup recovery assumes exclusive ownership of the queue. Set WORKER_CPUS and INFERENCE_CPU_THREADS together (default 2). Do not run the legacy network DICOM listener for the portal.

## Review a study

1. Add a research alias in Patients. Select Upload CT and choose a patient. Drop one NIfTI volume or all the files from one conventional single-frame CT series. Choose the original LiTS volume rather than its label mask. Limit the upload to 768 MiB, 160 million voxels and at most 1,000 files per request. The preview and confirmation each send the selected files. The preview is temporary.
2. Inspect the middle slice and dimensions before confirming. Both upload formats use TotalSegmentator 297 and 591. Activity survives refresh and sign-in. The queue number counts waiting jobs. The stage comes from the worker. Cancellation during inference stops its process. Other stages may finish a storage or compression step before acknowledging cancellation. Retrying uses the stored source. Identical patient, CT values and geometry reuse the existing job.
3. Open a study, scroll or focus a slice and use arrow keys. Click to move linked crosshairs. Navigate via a region or toggle blue liver and amber lesion overlays. The browser holds a signed 16-bit display copy. Full source intensities are retained separately. The display reorders axes to RAS and uses the nearest anatomical axis labels. It does not resample oblique acquisitions to true orthogonal anatomy.
4. Brush and erase in the axial plane. The radius is in pixels. Undo and redo operate on strokes. Save corrections before finalization. Recalculating 26-connected regions can renumber them, so decisions reset after painting. Dismissing a finding records a decision and leaves its mask intact. Erase to change the segmentation. Volume uses the affine determinant and recorded spatial unit. Diameter is the equivalent sphere diameter, not a longest-axis measurement.
5. Select a same-patient study to compare independent slices. The previous study uses its latest saved revision. This is a visual comparison without registration or automatic lesion matching. The 3D preview uses Cornerstone3D and requires browser graphics support. Linked 2D views use Canvas.
6. Save reviewer notes and explicitly confirm finalization. Earlier versions remain selectable. Export the selected saved PDF or a source-grid NIfTI mask for each layer. Revision zero contains the AI result. The report includes up to three preview slices. Save changes before navigating away or the two-hour session expiry.

## Private deployment

Choose a host with adequate RAM, temporary disk and persistent volumes. Keep access restricted to approved users through a private network or VPN. Provision de-identified test accounts on the loopback-only installation before enabling the private overlay. Set SITE_DOMAIN to the DNS name, configure DNS and certificate issuance, and restrict ingress. Test certificate renewal and access from a second machine. Keep the database, object store and broker internal. Registration is disabled in the private overlay. The default local profile allows registration.

```sh
npm --prefix web ci --legacy-peer-deps
npm --prefix web run build
docker compose -f docker-compose.yml -f compose.private.yaml config -q
docker compose -f docker-compose.yml -f compose.private.yaml up -d --build --wait
```

On a previously running local stack stop the fallback frontend before switching profiles. Restrict access to environment files, Docker, disks, logs and backups. Supply external monitoring of Docker health and free space before inviting users. The worker health check verifies heartbeat, Redis, PostgreSQL, storage and stalled jobs. Activity shows failures and retry actions. No remote alert destination is configured. Check workspace_events for authenticated resource activity. Poll requests are excluded. Login attempts and service logs are separate.

## Operations and recovery

Use the same Compose flags as the running environment. Inspect health with `docker compose ps` and worker events with `docker compose logs --tail 50 worker`. The next worker startup marks interrupted running jobs retryable. For a lost queued delivery, cancel and resubmit. Resolve storage or disk issues before retrying. Jobs and scans belong to the authenticated owner. Patient and scan deletion is permanent and removes related versions. Take a backup before destructive maintenance.

Run `docker compose exec backend python -m app.maintenance --days 7` to count expired failed or cancelled jobs and identify unlinked storage. Add `--apply` only after reviewing retention requirements. Completed scans remain until explicit deletion. Unlinked objects require manual review. Keep backups under an approved retention policy. A pre-upgrade inventory found three unlinked uploads. These were left intact.

### Backup and restore drill

Drain the queue and stop writers first. The following example uses a fresh restricted directory on encrypted local storage outside the repository. Back up credentials, configuration and weights separately. Always check each command for errors. Never use a live database or populated bucket as a restore target.

```powershell
docker compose stop frontend worker backend
docker compose exec -T db pg_dump -U oncology -Fc -f /tmp/records.dump oncology_db
docker compose cp db:/tmp/records.dump "$backup/records.dump"
docker compose run --rm --no-deps -v "${backup}:/backup" backend python -m app.archive /backup/objects.zip
docker compose start backend worker frontend
```

Restore on a fresh machine or isolated stack using unique POSTGRES_VOLUME and OBJECT_STORAGE_VOLUME names, an empty broker and the same model versions. The archive utility refuses a nonempty bucket.

```powershell
docker compose up -d --wait db storage redis
docker compose cp "$backup/records.dump" db:/tmp/records.dump
docker compose exec -T db pg_restore -U oncology -d oncology_db --exit-on-error /tmp/records.dump
docker compose run --rm --no-deps -v "${backup}:/backup:ro" backend python -m app.archive /backup/objects.zip --restore
docker compose up -d --wait
```

Verify owner access, scan counts, report downloads and mask geometry on the copy. For rollback, stop writers and retain the upgraded data. Reattach the previous images to a separate restored pre-upgrade copy. The original local images were tagged before-portal. Keep any new revisions in the upgraded store. The new tables analysis_jobs, mask_revisions and workspace_events are additive. Do not drop tables or remove named volumes on a live host.

## Local verification, 15 December 2026

- Restored a PostgreSQL dump and four private objects into isolated storage. Verified ZIP integrity. Tested dropping the three additive tables inside a transaction on the clone and rolled that transaction back.
- Tested duplicate submission, queued and running cancellation, a following real CPU job on a 48 × 64 × 24 synthetic volume (147.5 seconds), second-account isolation, worker restart recovery and a retry with a missing object. Stopping the test object store triggered a failed dependency check.
- scripts/test_portal.py covers DICOM ordering, physical coordinates, mixed and duplicate slices, likely label uploads, edge strokes, known volume, missing units and permuted-axis export. Run in the backend environment with PYTHONPATH set to /app:/app/src.
- scripts/portal_fixture.py, scripts/portal_jobs.py and web/smoke.mjs are integration harnesses for the disposable upstream-review stack only. They assume the staged test files /tmp/ct.nii, /tmp/ref.nii and /tmp/objects.zip in that backend container, and a local Chrome installation. Never seed these fixtures into a real workspace.
- The LiTS 512 × 512 × 123 lesion reference mask matched exactly after export, including its affine. Chrome exercised linked views, 3D, editing, undo, redo, draft, finalization and comparison. The 512 × 512 × 501 study used synthetic overlays for performance checks. Its saved viewer opened in 2.8–3.9 seconds locally. The final run sampled about 944 MB peak JavaScript heap plus backing storage during opening, including memory retained from the preceding 3D study. This is not total GPU, browser or server memory.
- All six local services passed health checks. The UI build reported five moderate npm audit findings. Review dependency updates before external exposure.

## Remaining release checks

No hosted server, DNS, external alerts or public launch was configured. Validate HTTPS, access restrictions, recovery and resource usage on the selected host. Benchmark full-size inference from upload through export there, including queue wait, stage times, disk and peak memory. Compare both masks against the frozen baseline and inspect exports in an independent viewer. No new clinical validation or retraining was performed. Keep the release restricted to research.


## Research workspace controls

Accounts default to Reviewer. Set READ_ONLY_USER_IDS in .env to comma-separated numeric doctors.id values and recreate backend and dicom services to assign Viewer access. Each account still sees only its own records. Set ALLOW_REGISTRATION=0 before opening access beyond the local team.

Subjects use stable SUB codes in the portal. Names and codes may remain in stored records, exports from older versions and backups. Use synthetic or de-identified scans only. Inspect pixels and headers before upload. The optional C-STORE listener requires PatientIdentityRemoved YES, BurnedInAnnotation NO and a unique active subject code. These checks cannot establish anonymity.

Archive subjects or studies before permanent deletion. Restore them from View archive. Deleting a subject includes its studies and revisions. Backups have independent retention. Activity shows the latest 100 account events. New CPU analyses capture model settings. Earlier studies retain their original metadata.

## Worklist and processing

Open http://localhost:3000/worklist or http://localhost:3000/upload. Select files, confirm de-identification and inspect the preview before assigning a subject. A ZIP can contain multiple single-frame CT series. Choose one per run. The upload and expanded ZIP limits are 768 MiB. Inspection and submission each transfer the files. Enter pseudonymous labels only. Timing uses the median of up to five completed jobs with start times, excluding queue time.

For new CPU runs download manifest.json under Run provenance. Its SHA-256 matches the new PDF and the NIfTI mask descrip header. The input hash covers source geometry and decoded voxel values. Processing time in the manifest ends before report creation. Activity includes queue and report time. The 3D surface is generated on demand.

Run node web/workflow-test.mjs with Chrome installed and the portal running for the synthetic browser checks. Run Get-Content scripts/workflow_check.py -Raw | docker compose exec -T worker python - in PowerShell for isolated worker and export checks using simulated predictions.

## Phase 3 research review

Use 1/2/3 for soft tissue, liver and wide windows. Middle-drag adjusts contrast. With a focused pane, use arrows to step, Shift for 10 slices, Space for cine, Ctrl+wheel to zoom. Double-click to expand, Esc to restore. Use [ and ] to move between candidates, A to accept, D to dismiss and U to undo a decision. The server stores a separate decision draft. Save draft or finalize to include measurements and decisions in a revision. Brush edits reset decisions after recalculation.

Existing studies keep their historical reports and measurements. To populate extended measurements on an older study, save a new revision after a review change. Old cached images without unit metadata show grid units. NIfTI mask export and the derived DICOM SEG exclude dismissed candidates. JSON retains decisions and manual measurement coordinates. CSV diameter means equivalent sphere diameter. HU statistics use the original scan. Manual ROI uses displayed integer CT data. 3D smoothing is for viewing only.

The DICOM ZIP contains a newly generated CT series and matching SEG. Load both together. Original source identifiers are unavailable. This export requires known physical units and orthogonal geometry and rounds CT values to signed 16-bit integers. Check alignment before research use.

ADMIN_USER_IDS in .env is an optional comma-separated list of account IDs for global audit access. No admin is assigned by default. READ_ONLY_USER_IDS takes precedence. Viewer accounts have no export controls or export endpoint access. Rendering still transfers image data to the browser.

## Phase 4 operations

Sign in again after updating. The portal uses an HttpOnly cookie. Use HTTPS outside localhost. The private composition keeps application services on an internal network and connects the gateway to the edge. Verify egress isolation on the deployment host. Check dependency scan results and review generated license inventories and model redistribution terms before publishing. The CI workflow has not yet run on GitHub.

Use Brush, Erase or Add lesion in the selected plane. Slice operations affect only that plane, axial in Linked mode. Threshold clips existing marks to the HU interval. Keep largest can remove separate regions. Check the result and undo if needed. Save a correction before opening 3D or finalizing. Recheck decisions after a correction. Research quality warnings apply to newly generated revisions and do not certify accuracy.

Archive expiry is manual. Run docker compose exec backend python -m app.retention --days 90 for a dry run. Only timestamped archives are eligible. The --apply switch permanently removes eligible records. Review policy and backups first.

Verify encryption on the Docker data disk and backup disk separately. Use scripts/encrypt_backup.py with a consistent backup directory, a new destination outside it and a verified GPG recipient fingerprint. It preserves the original. Keep recovery keys separate. To rehearse recovery, decrypt to an isolated encrypted scratch disk, inspect the tar and extract there. Restore the database and object snapshot to disposable volumes. Compare counts and verify a sample study and its revision exports before relying on the backup. No production restore or drive encryption changes were performed.

See docs/perf.md for benchmarks and test commands.
