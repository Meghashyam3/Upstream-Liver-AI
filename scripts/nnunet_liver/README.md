# LiTS 3D segmentation training and integration

## Pilot prepared after sampling verification

`local_sampling_pilot.py` completed 20 finite-loss GPU training steps on training
patients LITS_000 and LITS_046 at 128-cubed resolution. Its microbatch of 1 and
forced-foreground test are solely hardware checks; they are not a clinical model
comparison. Peak allocated GPU memory was 2549 MiB and reserved memory 3304 MiB.
No replacement model weights were saved. See
`reports/nnunet_liver/sampling_pilot_local/pilot_report.json`.

For the original batch-2 full-data pilot, import
`notebooks/11_lits_nnunet_sampling_pilot.ipynb` into a **new private** Kaggle
notebook. Attach the completed LiTS Preparation Recovery notebook output and a
private input containing `reports/nnunet_liver/lits_lesion_sampling_pilot.bin`.
Enable internet and a GPU, then Save & Run All. Do not attach training outputs.
It runs one standard epoch from fresh initialization, preserves the default
1000-epoch learning-rate schedule, saves checkpoint_latest and pilot_report.json,
then stops before full-volume validation. Single-threaded data loading limits
augmentation-worker memory. One GPU is used; original global batch remains 2.
The new trainer has its own result directory and never loads baseline weights.

Inspect memory, finite losses, saved checkpoint and completed epoch 1 before
extending this separate experiment. A matched-budget training and full-volume
comparison are still required to establish better small-lesion detection.

## Experimental lesion-balanced sampling (not enabled in existing notebooks)

The 2026-12-13 audit is in `reports/nnunet_liver/sampling_audit.json`.
It covers all 100 Fold-0 training masks, excluding validation patients. Native-mask
tumor-center simulation gives regions under 1 mL and over two voxels 18.16% of
centers by default versus 31.98% with the proposed mixture. This is not historical
patch exposure: neighboring tumors can share a patch. Exact-preprocessing spatial
augmentation replay is separately recorded in `sampling_real_replay.json`.

`nnUNetTrainerLesionBalanced.py` wraps only the training dataset and replaces only
the tumor-center table with a 50/50 mixture of voxel-based and component-balanced
centers. Components over two voxels are eligible for the balanced branch. All
original labels remain; one/two-voxel fragments retain ordinary voxel sampling.
Liver/background patch policy, losses, architecture and validation are unchanged.
Center tables are cached per case/worker; the first access performs component
analysis, so this experimental implementation needs memory profiling on Kaggle.

For nnU-Net 2.6.2, register both `nnUNetTrainerLesionBalanced.py` and
`lesion_sampling.py` in the installed `nnunetv2/training/nnUNetTrainer/` package.
Use trainer name `nnUNetTrainerLesionBalanced` in a **separate** experiment.
The existing continuation wrappers hard-code the standard trainer and checkpoint
paths, so they must not be used to silently switch the completed baseline to this
policy. No training was launched and existing notebook bundles were not replaced.
The next pilot must use the same patient split and compare full-volume lesion
detection plus false positives against the completed baseline.

Run `check_lesion_sampling.py` in the isolated pinned environment for deterministic
center-validity, source-immutability, validation-isolation and official-loader
augmentation checks. `replay_sampling.py` performs a real-training-case replay.

Use the two notebook files in the project notebooks directory. Upload only the small lits_nnunet_starter.bin from reports/nnunet_liver as a private Kaggle dataset. The package pins nnU-Net v2.6.2 and uses Kaggle's installed PyTorch. Use the same Kaggle environment for continuation sessions.

1. Import 08_lits_nnunet_prepare.ipynb. Attach both Andrew MVD LiTS parts and the starter dataset. Enable internet for dependency installation. Use Save Version → Save & Run All. This CPU job verifies input hashes, checks dataset integrity, plans 3d_fullres, and writes preprocessed data, ground truth, trained-fold definitions and an audit signature. Verify the saved output contains preprocessed/Dataset501_LiTSLiver/audit_signature.json. The source CTs are read directly from the attached datasets. Ground truth is gzip-compressed to conserve space. If Kaggle rejects saving the prepared output due to account storage limits, keep the published split and use sufficient private storage for the complete prepared dataset.
2. Import 09_lits_nnunet_train.ipynb. Attach the starter and the preparation notebook output. Choose one GPU. Leave FOLD=0, RESUME=False and SESSION_EPOCHS=1 for the pilot. Save & Run All. Confirm the output includes results/Dataset501_LiTSLiver/nnUNetTrainer__nnUNetPlans__3d_fullres/fold_0/checkpoint_latest.pth and lits_training_run.json.
3. For continuation, copy the training notebook, keep the preparation output and starter attached, and attach only the latest training output for that fold. Set RESUME=True and SESSION_EPOCHS=1000. Keep HOURS below the session limit, allowing time for setup, a complete epoch, validation, and output saving. Confirm the printed completed epoch advances. The optimizer, network, and training progress are saved at epoch boundaries. Kaggle must retain the notebook output for a subsequent session to recover it. An abruptly lost session can lose progress since the last retained output.
4. After the final epoch the runner predicts entire validation scans and saves their masks and metrics. Compare fold 0 on whole volumes before spending GPU time on folds 1–4. To start each new fold, select its number, detach previous training outputs and set RESUME=False. Use the same prepared dataset and splits.
5. Download the complete results/Dataset501_LiTSLiver/nnUNetTrainer__nnUNetPlans__3d_fullres folder with dataset.json, plans.json and the trained fold directory to a private experimental model folder. Preserve the preprocessing plan, splits, package versions, checkpoint hash and source notebook version with the results.

## Offline integration contract

In an isolated Python environment with nnunetv2==2.6.2, use the following command with the paths for your model and raw-HU CT.

```
python scripts/nnunet_liver/predict_volume.py MODEL_FOLDER INPUT_CT.nii.gz OUTPUT_LABELS.nii.gz --fold 0 --device cpu
```

Output labels are 0 background, 1 liver tissue, 2 tumor. The adapter verifies shape and affine against the source before publishing a prediction. Its source_grid_masks function exposes the two mask keys consumed by the application, with Z/X/Y axes and tumor included in total liver. Use physical spacing from the original CT for volumes. This model provides no malignancy prediction or calibrated probability. A production worker will also need the appropriate response/status and storage handling for full-resolution masks. Bound memory and measure CPU latency on representative full scans before integration.

The existing Streamlit DICOM conversion writes windowed data with an identity affine. The adapter rejects its marker and single-frame inputs. For hospital DICOM, implement and test a raw-HU series conversion using per-slice calibration, orientation, position, spacing and series identity. Verify landmark positions and mask overlays through the viewer before enabling that route.

## Evaluation for new patients

Use the saved patient folds for internal development. Score full-volume predictions against original-grid references, including lesion-free scans. Compare with the existing model on exactly the same cases and settings. Define one-to-one lesion matching and report its overlap rule, tumor Dice per positive patient, lesion recall by physical size, false-positive regions per scan, and donor scans with any false alert. Review very small overlaps, vessel false positives, and misses. Include sample sizes and patient-level uncertainty. Record excluded inputs and preprocessing failures.

Previously examined WAW-TACE and CHAOS scans are development data. Reserve a separate, labeled patient cohort before further tuning, preferably including the intended hospitals, scanner vendors, contrast phases, lesion sizes, and independently reviewed negatives. Agree with clinical reviewers on the minimum sensitivity and maximum false alerts per scan before inspecting final results. Lock weights, thresholds, and preprocessing; run the final comparison once. A prospective silent pilot and clinical review are separate from this engineering test.
