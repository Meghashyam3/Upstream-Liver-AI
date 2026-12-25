"""Build the self-contained Kaggle notebook for the downloaded CT checkpoint."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REPORTS = ROOT / "reports/nnunet_liver"


def cell(kind, source):
    value = dict(cell_type=kind, metadata={}, source=source.splitlines(keepends=True))
    if kind == "code":
        value.update(execution_count=None, outputs=[])
    return value


def main():
    sources = {name: (HERE / name).read_text(encoding="utf-8")
               for name in ("finetune_totalseg.py", "score_fold.py")}
    sources.update({name: (REPORTS / name).read_text(encoding="utf-8")
                    for name in ("audit.json", "splits_final.json")})
    setup = """from pathlib import Path
import subprocess
import sys

subprocess.run([sys.executable, '-m', 'pip', 'install', 'nnunetv2==2.6.2'], check=True)
work = Path('/tmp/totalseg_finetune')
work.mkdir(exist_ok=True)
"""
    cells = [
        cell("markdown", """# TotalSegmentator CT small-lesion fine-tuning pilot

Attach these inputs to a private Kaggle notebook:

1. **Liver Tumor Segmentation** and **Liver Tumor Segmentation - Part 2** (the original LiTS datasets).

The weights input is optional. If Kaggle does not expose the intact official ZIP as an input file, the notebook downloads it directly from the official GitHub release and verifies its checksum.

Enable Internet and a GPU, then choose **Save Version → Save & Run All**. The pilot uses one GPU.
It verifies the official weights and input scans, then evaluates the pretrained model on three previously reviewed scans. It fine-tunes on a separate subset of the Fold 0 training patients, targeting small tumor regions and retaining liver background patches. Finally it evaluates the fine-tuned model on the same three scans and saves the model and paired `comparison.json`.

The pilot target is more annotated regions under 1 mL with any overlap and no increase in the total number of unmatched predicted regions across the three scans. This is an exploratory check. Training overlap for the released weights is unverified, so a separate untouched test cohort is needed to confirm any improvement.
"""),
        cell("code", "TRAIN_CASES = 12\nPASSES = 1\n"),
        cell("code", setup + f"files = {sources!r}\n"
             "for name, source in files.items():\n    (work / name).write_text(source, encoding='utf-8')\n"),
        cell("code", "subprocess.run([sys.executable, '-u', str(work / 'finetune_totalseg.py'),\n"
             "                '--train-cases', str(TRAIN_CASES), '--passes', str(PASSES)], check=True)\n"),
    ]
    notebook = dict(nbformat=4, nbformat_minor=4, cells=cells,
                    metadata=dict(kernelspec=dict(display_name="Python 3", language="python", name="python3")))
    path = ROOT / "notebooks/13_totalsegmentator_small_lesion_finetune.ipynb"
    path.write_text(json.dumps(notebook, indent=2) + "\n", encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
