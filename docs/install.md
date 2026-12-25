# Upstream on one research workstation

Use Docker Desktop with Linux containers on Windows, or Docker Engine with Compose v2 on Ubuntu. Install Node 22 and npm. Allow four CPU cores and enough RAM for the worker, API and storage. The worker and API have separate 12 GiB and 6 GiB ceilings. These are limits, not reservations. Use an encrypted disk.

1. On a **new installation only**, copy .env.example to .env. Keep the existing .env and volume configuration on upgrades. Fill all four empty values with separate random hex secrets (32 bytes each). Keep .env out of Git.
2. Install both pinned CPU models with Python 3.11+ using `python scripts/setup_models.py`. Verify with `python scripts/setup_models.py --check`. See [model setup](model-setup.md) for offline use and upgrades.
3. Run from the project root. On Windows use npm.cmd if PowerShell blocks npm.

~~~sh
npm --prefix web ci --legacy-peer-deps
npm --prefix web run build
docker compose config --quiet
docker compose up -d --build --wait
docker compose ps
~~~

4. Open http://localhost:3000/portal/ and register a local reviewer. Disable ALLOW_REGISTRATION after onboarding and recreate the backend. Check the worker with docker compose exec -T worker python -m app.monitor. Use docker compose stop to stop services without deleting volumes. See DOCKER.md for pre-existing volumes and optional DICOM setup.

## Research tools

- Set MODEL_SCORES=1 and recreate the worker while idle to score future uploads. Scoring writes a temporary float32 crop and retains mean and P90 per candidate. No score is inferred for legacy studies or changed candidates. Scores are uncalibrated model outputs. The default stays off until representative CPU cost is measured.
- Finalize a new revision to compare its included lesion mask with AI revision zero. Dice is 1 for two empty masks. Review seconds accumulate across saved revisions while the tab is visible, including pauses. Unsaved sessions are excluded.
- Saved exports includes a ZIP with derived CT, SEG, masks, review data, report and provenance. Keep it private. Agreement CSV is included for newly finalized reviews. Unsupported geometry or absent manifests can prevent bundling. Individual exports remain available.
- Use http://localhost:3000/portal/demo/index.html for the offline illustration. For a static site publish **only** web/public/demo. No credentials, API, CT data or inference services are needed. Do not publish the repository or its volumes.
- Couinaud inference remains deferred until CPU feasibility is demonstrated. No fresh-machine time guarantee or clinical performance claim is made.
