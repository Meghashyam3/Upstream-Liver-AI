"""Build only the separate sampling pilot notebook and starter bundle."""
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT/'reports/nnunet_liver'
with ZipFile(OUT/'lits_lesion_sampling_pilot.bin', 'w', ZIP_DEFLATED) as bundle:
    for path in [HERE/n for n in ('pilot_sampling_train.py', 'lesion_sampling.py', 'nnUNetTrainerLesionBalanced.py')] + [OUT/n for n in ('audit.json', 'splits_final.json')]:
        bundle.write(path, path.name)

def cell(kind, source):
    value = dict(cell_type=kind, metadata={}, source=source.splitlines(keepends=True))
    if kind == 'code':
        value.update(execution_count=None, outputs=[])
    return value

setup = '''from pathlib import Path
import subprocess, sys, zipfile
from importlib.metadata import version, PackageNotFoundError
try:
    ready = version('nnunetv2') == '2.6.2'
except PackageNotFoundError:
    ready = False
if not ready:
    subprocess.run([sys.executable, '-m', 'pip', 'install', 'nnunetv2==2.6.2'], check=True)
inputs = Path('/kaggle/input')
bundles = list(inputs.rglob('lits_lesion_sampling_pilot.bin'))
if len(bundles) != 1:
    raise RuntimeError('Attach exactly one private sampling-pilot starter dataset')
folder = Path('/tmp/lits_sampling_pilot_code')
folder.mkdir(exist_ok=True)
with zipfile.ZipFile(bundles[0]) as archive:
    for name in ('pilot_sampling_train.py', 'lesion_sampling.py', 'nnUNetTrainerLesionBalanced.py', 'audit.json', 'splits_final.json'):
        (folder/name).write_bytes(archive.read(name))
'''
nb = dict(nbformat=4, nbformat_minor=4, metadata=dict(kernelspec=dict(display_name='Python 3', language='python', name='python3')), cells=[
    cell('markdown', '# Fold 0 lesion-balanced sampling pilot\n\nAttach the completed LiTS Preparation Recovery output and a private dataset containing `lits_lesion_sampling_pilot.bin`. Enable internet and a GPU. Do not attach prior training outputs. Save & Run All. This starts a separate experiment from random initialization, runs one standard epoch (250 train / 50 patch-validation batches), saves a checkpoint and memory/loss report, then stops. It does not perform full-volume validation or establish better lesion detection. Existing baseline weights are not loaded or overwritten. One GPU is used with the original global batch of 2.'),
    cell('code', setup),
    cell('code', "subprocess.run([sys.executable, '-u', str(folder/'pilot_sampling_train.py'), '--hours', '1'], check=True)")])
(ROOT/'notebooks/11_lits_nnunet_sampling_pilot.ipynb').write_text(json.dumps(nb, indent=2)+'\n')
runner = (HERE/'pilot_sampling_train.py').read_text()
nb['cells'] = [cell('markdown', '# Fold 0 lesion-balanced continuation\n\nAttach LiTS Preparation Recovery, LiTS Lesion Sampling Pilot Starter, and exactly one lesion-balanced run output containing pilot_report.json and checkpoint_latest.pth. For the first continuation use the saved epoch-1 pilot output. Enable GPU and internet. Save & Run All. Use the newest continuation output on subsequent sessions.'),
    cell('code', 'SESSION_EPOCHS = 5\nHOURS = 1'),
    cell('code', setup),
    cell('code', f"(folder/'pilot_sampling_train.py').write_text({runner!r})\n"
        "subprocess.run([sys.executable, '-u', str(folder/'pilot_sampling_train.py'), '--resume', '--hours', str(HOURS), '--session-epochs', str(SESSION_EPOCHS)], check=True)")]
(ROOT/'notebooks/12_lits_nnunet_sampling_continue.ipynb').write_text(json.dumps(nb, indent=2)+'\n')
print('Built separate notebook 11 and lits_lesion_sampling_pilot.bin')
