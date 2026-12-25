"""Build the two Kaggle notebooks and a small starter input from the completed audit."""
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
OUT=ROOT/"reports/nnunet_liver"
with ZipFile(OUT/"lits_nnunet_starter.bin","w",ZIP_DEFLATED) as bundle:
    for path in (HERE/"kaggle_run.py",HERE/"score_fold.py",OUT/"audit.json",OUT/"splits_final.json"):
        bundle.write(path,path.name)

setup="""from pathlib import Path
import subprocess, sys, zipfile
from importlib.metadata import PackageNotFoundError, version

try:
    ready = version('nnunetv2') == '2.6.2'
except PackageNotFoundError:
    ready = False
if not ready:
    subprocess.run([sys.executable, '-m', 'pip', 'install', 'nnunetv2==2.6.2'], check=True)
inputs = Path('/kaggle/input')
bundles = list(inputs.rglob('lits_nnunet_starter.bin'))
if len(bundles) != 1:
    raise RuntimeError(f'Expected exactly one starter file, found {bundles}')
folder = Path('/tmp/lits_training_code')
folder.mkdir(exist_ok=True)
with zipfile.ZipFile(bundles[0]) as archive:
    for name in ('kaggle_run.py', 'score_fold.py', 'audit.json', 'splits_final.json'):
        (folder / name).write_bytes(archive.read(name))
"""
def notebook(name,title,instructions,settings,run):
    def cell(kind,source):
        result=dict(cell_type=kind,metadata={},source=source.splitlines(keepends=True))
        if kind=="code":
            result.update(execution_count=None,outputs=[])
        return result
    cells=[cell("markdown",f"# {title}\n\n{instructions}")]
    if settings: cells.append(cell("code",settings))
    cells.extend([cell("code",setup),cell("code",run)])
    nb=dict(nbformat=4,nbformat_minor=4,metadata=dict(kernelspec=dict(display_name="Python 3",language="python",name="python3")),cells=cells)
    (ROOT/"notebooks"/name).write_text(json.dumps(nb,indent=2)+"\n")
notebook("08_lits_nnunet_prepare.ipynb","Prepare LiTS for 3D training",
    "Attach both original LiTS datasets and the private starter input. Enable internet for package installation. Use Save Version → Save & Run All. Keep the resulting preprocessed output for all folds.",None,
    "subprocess.run([sys.executable, '-u', str(folder/'kaggle_run.py'), 'prepare'], check=True)")
notebook("09_lits_nnunet_train.ipynb","Train a 3D full-resolution LiTS fold",
    "Attach the starter and the successful preparation output. Select a GPU. First run one epoch and save the notebook output. For continuation attach exactly one previous training output from the same fold and enable RESUME. Use Save Version → Save & Run All.",
    "FOLD = 0\nRESUME = False\nSESSION_EPOCHS = 1  # Pilot. After verifying resume use 1000 to run until the time budget.\nHOURS = 6",
    """command = [sys.executable, '-u', str(folder/'kaggle_run.py'), 'train',
           '--fold', str(FOLD), '--session-epochs', str(SESSION_EPOCHS), '--hours', str(HOURS)]
if RESUME:
    command.append('--resume')
subprocess.run(command, check=True)""")
