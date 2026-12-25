# Phase G local release

Use http://localhost:3002/portal/ for the connected local preview. The original portal remains on port 3000 and Streamlit on 8501. Port 3001 is a static preview. No public hosting or model change is part of this release.

## Checks

- Passed public, access, trial, offline demo, workflow, intake, editing and review browser fixtures. Checked reduced-motion navigation, keyboard menu focus, session refresh, failed uploads, queue continuity and retry. No serious or critical axe findings or contrast failures on audited screens. Reviewed homepage captures at 390, 768, 1366 and 1920 px. Precision editing is best on desktop.
- Simulated WebGL context loss, returned to slices, retried and reopened the viewer twice. Verified surface canvas removal, revision changes and mesh reuse. This does not measure GPU memory or simulate OS memory exhaustion.
- Isolated recovery, geometry, review, portal, agreement and workflow tests passed, including dismissed candidates, reports, DICOM SEG, masks, permissions and bundle exports. Session cookie, logout, CSRF and throttling checks passed. Local service health passed.
- Checked export inventory and scanned for common private markers. Public examples are synthetic. No study files in static output. Browser checks restrict public requests and the rollback fixture blocks external transfers and writes. Anonymous study, layer and bundle requests were denied with no-store responses on both builds. The original lacks the preview session endpoint. This is a local check, not a full privacy audit.

## Local Chrome display measurements

| Input and build | First axial draw | Ready | Brush redraw |
|---|---:|---:|---:|
| Synthetic original | 1289 ms | 1429 ms | 7.7 ms |
| Synthetic preview | 1072 ms | 1364 ms | 7.9 ms |
| Volume-10 original | 448 ms | 900 ms | 7.6 ms |
| Volume-10 preview | 361 ms | 840 ms | 3.6 ms |
| Volume-10 original again | 476 ms | 909 ms | 3.9 ms |

Single observations at 1366 by 768 using the same loopback harness per pair. First draw is the first axial canvas image write after initiating Open. Ready also requires the study quality flag. Brush measures pointer down to the next axial image write. Volume-10 uses real saved CT pixels and lesion footprint with simulated metadata and overlay bits. Synthetic data streams in slices and replay data uses one buffer. Compare within each input only. No inference, upload, live storage latency or accuracy measured.

Run node web/perf-test.mjs for synthetic data. Set TEST_BUILD to a separate copy of the original /app/web/out from the port 3000 container for baseline measurements. With that variable set, run venv/Scripts/python.exe scripts/viewer_replay.py for both builds. Unset TEST_BUILD before testing the current export.

## Rollback

Run node web/release-test.mjs while both portals are running. The preview, original and preview again opened the same simulated saved revision and notes without writes. For a real rollback, save pending drafts if safe, stop using 3002, sign in at http://localhost:3000/portal/ and open the saved revision from the worklist. Verify the revision and notes before editing. Unsaved browser edits do not transfer. Leave the worker, storage and database running. Do not resubmit scans. Pause the preview if access control, export, review integrity or stability regresses. The preview shares live storage and mounts web/out directly, so rerun checks after rebuilding.
