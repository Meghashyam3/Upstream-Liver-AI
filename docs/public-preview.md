# Public website preview | Phases A and B

Open http://localhost:3001/portal/ for the new pages. The original workspace remains at http://localhost:3000/portal/. Use localhost consistently because the browser separates sessions by origin. The preview serves the static export from web/out read-only, bound to loopback. Sign-in and existing job links return to the original server. The preview has no patient storage, worker or API connection.

## Route and permission checklist

- Guests can open /portal/ and its why/, workflow/, features/, learn/, about/, privacy/ and terms/ pages. The illustration is synthetic. The existing /portal/demo/index.html runs locally with practice data.
- In the combined export, /portal/sign-in/ opens the existing authentication form. A remembered session or workspace query on /portal/ selects the existing workspace. Session validity and authorization remain server decisions.
- Preserve /studies, /worklist, /upload and their queries. Viewers retain read access according to their account and cannot upload. Reviewer and administrator permissions continue to use the existing workspace and backend rules. No new public registration or authorization policy.
- Regression coverage includes sign-in layout, worklist, study navigation, upload controls, job status, review, slice editing and offline demo. Full inference, live account changes and production deployment are outside this preview.

## Recovery and repeatability

Run docker stop upstream-public-preview to disable the preview and docker start upstream-public-preview to restore it. Neither command restarts the original stack. Rebuild with npm.cmd run build --prefix web before restarting the preview if sources change.

Local recovery folder is %LOCALAPPDATA%/Upstream-AB-20261221-182855. It contains before.zip and comparison screenshots. Extract into a separate folder and compare files before restoring any source. The original backend and frontend images have the local tag upstream-ab-20261221-182855 on upstream-backend and upstream-frontend. Keep these until rollout is accepted. The source snapshot excludes private records and secrets. No schema or storage migration occurred. Verify separate database and object backups before any future migration.

## Measurements

Single local Chrome observations. The previous guest page is the sign-in screen and the preview is the public homepage. Different content and serving paths limit comparisons.

| Width | Previous load end in ms | Preview load end in ms | Previous JS heap in bytes | Preview JS heap in bytes |
|---|---:|---:|---:|---:|
| 390 | 170 | 97 | 3776670 | 3638737 |
| 1366 | 168 | 124 | 3773706 | 3665881 |
| 1920 | 177 | 127 | 3804790 | 3652649 |

The original production build took about 19 seconds. Both builds passed. The 501-slice synthetic viewer became ready in 1515 ms before and 1341 ms after. Wheel loop readings were 67 and 133 cycles per second. These are scheduling measurements and do not measure painted frames or model performance.

Run node web/public-test.mjs with PORTAL_TEST_ORIGIN set to http://127.0.0.1:3001 for the preview. For combined workflow tests, serve scripts/browser_fixture.py on an unused PORTAL_TEST_PORT and set PORTAL_TEST_ORIGIN to its matching loopback origin. Run node web/workflow-test.mjs and node web/public-test.mjs. The fixture uses synthetic responses.

## Phase C guided trial

Open http://localhost:3001/portal/trial/ or choose Try demo from the preview. The original /portal/demo/index.html stays available. Use Download offline demo to save a single HTML file. The offline version hides the server links.

The trial renders a synthetic 352 by 256 by 160 example at 1 mm spacing. The three index axes increase toward the subject's left, back and feet. The slice renderer and Three.js surfaces use the same transformed ellipsoid definitions in web/trial/phantom.js. Candidate volumes count occupied voxels. Slices 63 and 88 are the two candidate centres using one-based numbering. Neither region comes from a patient, a model or a reference annotation.

Run npm run build --prefix web to export the portal and bundle the guided demo into web/out/trial/index.html. Run node web/trial-test.mjs with the preview origin as above. The checks cover matching voxel counts, 2D and 3D picking, keyboard comparison, practice reset, measurement, offline download, repeated switching, mobile layout and 2D fallback. The test browser enables software WebGL for automation only.

## Phase D connected preview

Use http://localhost:3002/portal/ for the connected site. Sign-in and registration are under /portal/sign-in/ and /portal/register/. Port 3000 still serves the original workspace. Port 3001 is the earlier static preview and hands sign-in to port 3000. Browser cookies can be shared between localhost ports. Use a separate browser profile if you need two accounts at once.

The upstream-phase-d container uses the existing local database, Redis, object storage and worker. Account changes, uploads and edits persist. The new server checks /auth/session and verifies the expected account on workspace requests. The additional browser marker is a hint only. Protected information comes from authenticated requests. The checklist dismissal is a per-account display preference. Check marks stay in memory. Settings can reopen the checklist. Password recovery directs users to the workspace owner.

Stop only the connected preview with docker stop upstream-phase-d and resume it with docker start upstream-phase-d. The original stack needs to be running. After a fresh export the preview uses the read-only web/out mount. The backend also mounts app/api.py and app/workspace.py read-only. Recreate from the project root in PowerShell if needed after the named container is removed.

~~~powershell
npm.cmd run build --prefix web
docker compose run -d --no-deps --name upstream-phase-d -p 127.0.0.1:3002:8000 -v "${PWD}/web/out:/app/web/out:ro" -v "${PWD}/app/api.py:/app/app/api.py:ro" -v "${PWD}/app/workspace.py:/app/app/workspace.py:ro" backend
~~~

Use the browser fixture and web/access-test.mjs for simulated session changes and browser navigation. web/review-test.mjs verifies revision-specific export links. Real registration and role checks were performed in a separate disposable SQLite container. No real CT inference was needed for these UI checks.

## Phase E upload and processing

The connected preview on port 3002 now includes /portal/?page=upload and /portal/?page=activity. Upload accepts a NIfTI CT volume, DICOM slices, a DICOM folder or a DICOM ZIP. The 768 MiB limit and authoritative geometry and mask checks remain on the server. Inspection sends the selected files to the server for a preview. Starting analysis submits them again with the chosen subject and study details. Wait for confirmation before leaving the page. Selected local files cannot be restored after a reload.

After submission, Activity highlights the job and polls for status. It separates queue duration from processing time. The estimate is the median of up to five recent completed runs, excluding queue time. It is not a countdown. A failed job can reuse its source on retry. Cancellation removes the source and Upload again carries the subject forward. An uncertain submission should be checked in Activity before resubmitting.

Run web/intake-test.mjs with Node and the preview origin as above. It uses intercepted synthetic responses. The disposable recovery and workflow checks use in-memory SQLite and substitute model output. They must stay isolated from production storage. No model weights, preprocessing, worker parameters or score settings changed in Phase E.

## TCIA CT results demo

Try demo opens /portal/trial/ using precomputed Upstream results for CRLM-CT-1072. The synthetic tour and offline download are available at /portal/practice/. The review panel includes the full dataset credit, https://doi.org/10.7937/QXK2-QG03, the CC BY 4.0 license and modifications.

Place TCIA CT.zip and SEG.zip in reports/crlm-demo. Run scripts/run_crlm.py inside the worker with this directory mounted at /fixture. Run scripts/score_crlm.py from the project root to check predictions against the aligned DICOM SEG. Each 26-connected prediction with zero tumor overlap counts as a false alarm. Run scripts/install_local_demo.py to generate the four public files from the CT and predictions, then npm run build --prefix web. The browser decompresses the binary files locally. Verify on the preview with node web/real-demo-test.mjs.
