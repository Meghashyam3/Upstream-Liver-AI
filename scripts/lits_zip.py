from pathlib import Path
import shutil
import zipfile


def archived_files(archives, prefix, files):
    for archive in archives:
        with zipfile.ZipFile(archive) as source:
            for entry in source.infolist():
                name = Path(entry.filename).name
                if name.startswith(prefix + "-") and name.endswith((".nii", ".nii.gz")):
                    identifier = int(name.split("-", 1)[1].split(".")[0])
                    files.setdefault(identifier, (archive, entry.filename))


def local_file(entry, directory):
    if isinstance(entry, Path):
        return entry
    archive, member = entry
    target = Path(directory) / Path(member).name
    with zipfile.ZipFile(archive) as source, source.open(member) as data, target.open("wb") as output:
        shutil.copyfileobj(data, output)
    return target
