# Phase 4 performance record

## Viewer

Run npm run build --prefix web, then node web/perf-test.mjs. On the local Windows host, headless Chrome opened a synthetic 512 × 512 × 501 zero-filled study in 1393 and 1391 ms from Open to visible axial canvas and QA message. The isolated browser used shared memory. The 60-event animation loop measured 122 and 121 cycles/s. These counts measure event scheduling, not completed frame paints. The fixture streams uncompressed data locally. It excludes real storage, inference, network latency and file decompression. A ten-second limit guards this fixture. Real-study paint latency, peak browser memory and brush latency still need measurement.

The CT worker streams into a single allocation. Cross-origin isolated clients use an eight-plane cache. Other clients receive a transferred buffer. A volume this size uses roughly 251 MiB for CT and 125 MiB for the mask before additional browser allocations. The compressed range endpoint is separate from this stream.

## CPU gate

Core i5-13420H, Docker four-CPU quota. One recorded paired trial on public volume-13 measured 148.75 s with four threads versus 165.63 s with three. Peak child RSS was 3.16 GiB. Both liver and lesion Dice were 1.0 against the four-thread output. The three-thread candidate failed the time requirement. No inference change was adopted. Two additional results were unavailable. These figures exclude queueing, upload and review, and agreement with the baseline does not measure accuracy against labels.

For a fresh comparison, mount three anonymized .nii.gz files read-only in the worker. Pipe scripts/cpu_gate.py into python - followed by the three absolute container paths. Capture stdout to a durable benchmark log. Require each candidate to beat baseline, finish within 600 s, use less than 12 GiB peak child RSS and score at least 0.98 for both masks. Repeat on the deployment host before rollout.

## Checks

Run node web/edit-test.mjs, node web/review-test.mjs and node web/workflow-test.mjs with the portal available. Pipe each of scripts/session_check.py, scripts/review_check.py and scripts/workflow_check.py through docker compose run -T --rm --no-deps worker python - using Get-Content -Raw. These checks use fixtures. The session test needs Redis.
