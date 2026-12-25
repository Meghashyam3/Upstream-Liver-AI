# CPU model setup

Run these commands from the repository root with Python 3.11 or newer. The installer uses only the standard library. No account, token or previous training output is required.

```sh
python scripts/setup_models.py
python scripts/setup_models.py --check
```

The initial download is about 341 MiB. Allow 1 GiB of working space for installation in addition to Docker and frontend requirements. The installer verifies the official archives and each runtime file against the SHA-256 values in [model_files.py](../src/model_files.py). It installs only the plan, dataset description and fold 0 checkpoint for each model. Existing matching files are reused. An unexpected file stops installation without overwriting it. The target filesystem must support hard links. Both directories are excluded from Git and mounted read-only by the worker.

| Task | Official download | Default directory | Optional Compose override |
| --- | --- | --- | --- |
| Liver localization, 3 mm | [Dataset297](https://github.com/wasserth/TotalSegmentator/releases/download/v2.0.4-weights/Dataset297_TotalSegmentator_total_3mm_1559subj_v204.zip) | `weights/297` | `TOTALSEG_LIVER_MODEL_PATH` |
| CT lesion segmentation | [Dataset591](https://github.com/wasserth/TotalSegmentator/releases/download/v2.5.0-weights/Dataset591_ct_liver_lesions_842subj.zip) | `weights/591` | `TOTALSEG_MODEL_PATH` |

For offline installation, use `python scripts/setup_models.py --liver-archive /path/to/297.zip --lesion-archive /path/to/591.zip` with unmodified release archives. The installer checks default paths. Compose overrides must point to verified model directories containing dataset.json, plans.json and fold_0/checkpoint_final.pth. The worker checks the mounted files on startup.

## Upgrading

Keep the existing .env and data volumes. Remove obsolete model path overrides or point them at the correct directories. The old LITS_LIVER_MODEL_PATH is unused. Wait until existing jobs finish. Rebuild the web export and Docker image as described in [installation](install.md). Previously saved studies retain their original results and model details. Use a new study to evaluate the updated pipeline.

The worker uses the liver label from TotalSegmentator 297, maps it to the CT grid, crops with a 15 mm margin, then intersects Dataset591 predictions with the liver mask. The benchmark uses a custom CPU inference path. A missed liver region may exclude real lesions. Use only de-identified research data.

Both the total and liver_lesions tasks are listed under Apache 2.0 in the [upstream project](https://github.com/wasserth/TotalSegmentator). We fetch the original files directly from upstream. Retain applicable license and attribution notices if redistributing. See the [TotalSegmentator paper](https://doi.org/10.1148/ryai.230024) and [liver lesion paper](https://doi.org/10.1007/s10278-025-01716-y).
