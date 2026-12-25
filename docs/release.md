# Phase 6 · Private release checks

**Local verification passed. Remote release pending.** No remote VM, DNS name or hosting account was configured. Keep real data off public services. This research workspace has no clinical validation.

## Evidence on the local workstation

- Production build and HTTP portal passed. Compose health checks and worker probe passed. Streamlit remains available on the local fallback port.
- Automated browser checks exercised sign-in, worklist, processing, upload preview, activity, subjects, help, settings, linked viewer, 3D and offline demo. No serious or critical axe findings or detected contrast failures in these sampled states. Save and finalize controls fit at 1366×768 and 1920×1080. CI collects screenshots for manual comparison. No comprehensive accessibility or pixel equivalence claim.
- A 512 × 512 × 501 synthetic viewer fixture opened in 1.40 s. This excludes real inference and storage. See [performance notes](perf.md).
- Synthetic backend checks covered NIfTI and DICOM geometry, mask corrections, draft and finalized revisions, measurements, ZIP and CSV exports, viewer restrictions and account isolation. Separate session tests passed for cookie scope, logout, CSRF, throttling and quality flags.
- A disposable SQLite worker simulated truncated input, queue failure, restart recovery, storage outage and inference failure. Retrying reached the queue. The real worker was never interrupted for these simulations.
- A read-only PostgreSQL dump restored in a network-isolated RAM-backed instance. Public table counts matched and a transactional schema change rolled back. A synthetic GPG archive restored byte-for-byte. Neither test creates a persistent recovery backup or demonstrates recovery of all live objects.
- npm audit returned zero findings. The hosted CI workflow, container scans, independent operating system installs and end-to-end off-machine workflow remain unverified.

## Local operations

Follow [installation](install.md). From the root, run python scripts/release_health.py with the active Compose configuration. It returns nonzero for service, heartbeat, database, recent job or worker scratch space problems. On a private server add --private and use the same COMPOSE_FILE configuration as the gateway. Connect the exit status to the operator's scheduler every five minutes. No external notifications are configured here.

If jobs stop, inspect docker compose ps and the worker health check. Check storage and disk capacity before retrying. After a confirmed worker interruption, restore dependencies, start one worker and retry the failed job from Activity. Avoid duplicate submissions. For a truncated upload, reselect the original volume. Do not clear the broker or remove volumes.

Before a release, drain jobs and block writes. Save the exact previous image IDs, configuration, database dump and matching object snapshot on encrypted storage. Protect credentials separately. Verify recovery on isolated volumes before switching. Use scripts/restore_check.py only for small local databases during a quiet window. Use scripts/backup_check.py for a synthetic encryption rehearsal. On failure, stop new writes, restore matching previous database and objects to separate volumes and start the previous images against them. Check record counts, a mask and a revision export before reopening access. Keep the failed deployment intact for investigation.

## Hosting decision

Publish only the synthetic demo directory if a public preview is desired. For the authenticated site, require a private access boundary, TLS and persistent encrypted storage. The private Compose file validates locally with a placeholder domain. It does not provide a VPN or certify that the server firewall is private. Pre-provision accounts before disabling registration. Never expose the local fallback, broker, database or object storage ports.

Data handling: the demo uses generated shapes only. The private service stores CT voxels, derived masks, notes, exports, audit history and account details. Use only authorized de-identified research inputs. Archive expiry is manual. Review and approve retention, access logs, egress controls, encryption and backup retention with the operator. Export ZIPs contain derived CT images.

Before inviting users, verify a clean Windows and Ubuntu install, check HTTPS and outbound traffic, simulate a real restart in staging, run the full workflow with the developer PC offline and restore a paired database and object backup. Record the target CPU, RAM, queue wait, per-stage seconds, peak RSS, disk usage, total processing and end-to-end time on representative scans. The ten-minute target and free hosting remain unconfirmed.
