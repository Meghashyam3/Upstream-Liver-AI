"""Prepare audited Kaggle inputs and run resumable full-resolution nnU-Net folds."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

DATASET = "Dataset501_LiTSLiver"
HERE = Path(__file__).resolve().parent


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unique(root, name):
    matches = list(root.rglob(name))
    if len(matches) != 1:
        raise ValueError(f"Expected one {name} under {root}, found {matches}")
    return matches[0]


def prepare(args):
    cases = [r for r in json.loads((HERE/"audit.json").read_text()) if "exclusion" not in r]
    raw = args.scratch/"raw"/DATASET
    prep = args.output/"preprocessed"
    marker = prep/DATASET/"audit_signature.json"
    signature = {"audit":digest(HERE/"audit.json"), "splits":digest(HERE/"splits_final.json"),
                 "nnunet":"2.6.2", "configuration":"3d_fullres"}
    if marker.exists():
        if json.loads(marker.read_text()) != signature:
            raise ValueError("Prepared data belongs to another audit")
        return
    for sub in ["imagesTr","labelsTr"]:
        (raw/sub).mkdir(parents=True,exist_ok=True)
    index = {}
    for prefix in ("volume","segmentation"):
        for path in args.inputs.rglob(prefix+"-*.nii"):
            index.setdefault(path.name,[]).append(path)
    dataset = {}
    for row in cases:
        case = row["id"]
        for prefix,target in [("volume",raw/f"imagesTr/LITS_{case:03d}_0000.nii"),
                              ("segmentation",raw/f"labelsTr/LITS_{case:03d}.nii")]:
            paths=index.get(f"{prefix}-{case}.nii",[])
            if len(paths)!=1 or digest(paths[0])!=row[prefix+"_sha256"]:
                raise ValueError(f"Missing, duplicate or changed {prefix} for patient {case}")
            identifier=f"LITS_{case:03d}"
            record=dataset.setdefault(identifier,{})
            if prefix=="volume":
                record["images"]=[str(paths[0].resolve())]
            else:
                compressed=target.with_suffix(".nii.gz")
                with paths[0].open("rb") as source, gzip.open(compressed,"wb",compresslevel=1) as dest:
                    shutil.copyfileobj(source,dest,4<<20)
                record["label"]=str(compressed.relative_to(raw))
    (raw/"dataset.json").write_text(json.dumps(dict(channel_names={"0":"CT"},
        labels={"background":0,"liver":1,"tumor":2},numTraining=len(cases),file_ending=".nii.gz",dataset=dataset,
        overwrite_image_reader_writer="NibabelIOWithReorient")))
    os.environ.update(nnUNet_raw=str(raw.parent),nnUNet_preprocessed=str(prep),
                      nnUNet_results=str(args.scratch/"unused_results"))
    # Reuse a previous saved preparation directory, including the original timed-out run.
    previous = list(args.inputs.rglob("nnUNetPlans.json"))
    previous = [p for p in previous if p.parent.name == DATASET]
    if len(previous)>1:
        raise ValueError("Attach exactly one previous preparation output")
    if previous:
        shutil.copytree(previous[0].parent,marker.parent,dirs_exist_ok=True)
    plans_path=marker.parent/"nnUNetPlans.json"
    if not plans_path.exists():
        subprocess.run(["nnUNetv2_plan_and_preprocess","-d","501","--no_pp",
                        "--verify_dataset_integrity","-npfp","1"],check=True)
    from nnunetv2.utilities.plans_handling.plans_handler import PlansManager
    from nnunetv2.preprocessing.preprocessors.default_preprocessor import DefaultPreprocessor
    plans=PlansManager(str(plans_path))
    config=plans.get_configuration("3d_fullres")
    dest=marker.parent/config.data_identifier
    dest.mkdir(parents=True,exist_ok=True)
    gt=marker.parent/"gt_segmentations"
    gt.mkdir(exist_ok=True)
    deadline=time.monotonic()+args.hours*3600
    completed=0
    for key,record in dataset.items():
        files=[dest/(key+suffix) for suffix in (".b2nd","_seg.b2nd",".pkl")]
        valid=False
        if all(f.is_file() for f in files):
            try:
                import blosc2, pickle
                for f in files[:2]:
                    array=blosc2.open(str(f),mode="r")
                    array[:]
                with files[2].open("rb") as stream:
                    pickle.load(stream)
                valid=True
            except Exception:
                valid=False
        if not valid:
            if time.monotonic()>=deadline:
                print(f"Session saved. Processed {completed}/{len(dataset)} cases. Attach this output to continue.",flush=True)
                return
            DefaultPreprocessor(verbose=False).run_case_save(str(dest/key),record["images"],
                str(raw/record["label"]),plans,config,str(raw/"dataset.json"))
        shutil.copy2(raw/record["label"],gt/(key+".nii.gz"))
        completed+=1
        print(f"Ready {key} ({completed}/{len(dataset)})",flush=True)
    shutil.copy2(raw/"dataset.json",marker.parent/"dataset.json")
    shutil.copy2(HERE/"splits_final.json",marker.parent/"splits_final.json")
    marker.write_text(json.dumps(signature,indent=2))


class SessionComplete(Exception):
    pass


def train(args):
    import torch
    marker = unique(args.inputs,"audit_signature.json")
    signature=json.loads(marker.read_text())
    if (signature["audit"] != digest(HERE/"audit.json") or signature["splits"] != digest(HERE/"splits_final.json")
        or digest(marker.parent/"splits_final.json") != signature["splits"]):
        raise ValueError("Prepared cohort or fold assignment differs from this package")
    results=args.output/"results"
    relative=Path(DATASET)/"nnUNetTrainer__nnUNetPlans__3d_fullres"
    fold=results/relative/f"fold_{args.fold}"
    run_info=dict(signature=signature,fold=args.fold,plans=digest(marker.parent/"nnUNetPlans.json"),
                  trainer=digest(Path(__file__)),torch_version=str(torch.__version__))
    if fold.exists():
        raise ValueError("Use a fresh output directory. Attach the previous saved output to resume.")
    if args.resume:
        previous=unique(args.inputs,"lits_training_run.json")
        if json.loads(previous.read_text()) != run_info:
            raise ValueError("Continuation fold or dataset differs")
        source=previous.parent/"results"/relative
        if not (source/fold.name/"checkpoint_latest.pth").is_file() and not (source/fold.name/"checkpoint_final.pth").is_file():
            raise ValueError("Attached output has no resumable checkpoint")
        shutil.copytree(source,results/relative,dirs_exist_ok=True)
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/"lits_training_run.json").write_text(json.dumps(run_info,indent=2))
    os.environ.update(nnUNet_raw=str(args.scratch/"raw"),nnUNet_preprocessed=str(marker.parent.parent),
                      nnUNet_results=str(results),nnUNet_compile="false",nnUNet_n_proc_DA="2")
    from nnunetv2.run.run_training import get_trainer_from_args
    if args.device=="cuda" and not torch.cuda.is_available():
        raise RuntimeError("Select GPU in the Kaggle notebook settings")
    trainer=get_trainer_from_args(DATASET,"3d_fullres",args.fold,device=torch.device(args.device))
    final=fold/"checkpoint_final.pth"
    if final.exists():
        trainer.load_checkpoint(str(final))
    else:
        if args.resume:
            trainer.load_checkpoint(str(fold/"checkpoint_latest.pth"))
        start_epoch=trainer.current_epoch
        deadline=time.monotonic()+3600*args.hours
        trainer.save_every=1
        save=trainer.save_checkpoint
        def atomic_save(filename):
            path=Path(filename)
            temporary=path.with_suffix(".pending")
            save(str(temporary))
            temporary.replace(path)
        trainer.save_checkpoint=atomic_save
        end_epoch=trainer.on_epoch_end
        def finish_epoch():
            end_epoch()
            if trainer.current_epoch < trainer.num_epochs and (
                trainer.current_epoch-start_epoch >= args.session_epochs or time.monotonic()>=deadline):
                raise SessionComplete
        trainer.on_epoch_end=finish_epoch
        print(f"Starting fold {args.fold} at completed epoch {start_epoch}",flush=True)
        try:
            trainer.run_training()
        except SessionComplete:
            for loader in (trainer.dataloader_train,trainer.dataloader_val):
                if hasattr(loader,"_finish"):
                    loader._finish()
            print(f"Saved completed epoch {trainer.current_epoch}. Attach this output for continuation.",flush=True)
            return
    trainer.perform_actual_validation(save_probabilities=False)
    from score_fold import score_fold
    score_fold(marker.parent,fold/"validation",args.fold)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=["prepare","train"])
    parser.add_argument("--inputs",type=Path,default=Path("/kaggle/input"))
    parser.add_argument("--output",type=Path,default=Path("/kaggle/working"))
    parser.add_argument("--scratch",type=Path,default=Path("/tmp/lits_nnunet"))
    parser.add_argument("--fold",type=int,choices=range(5),default=0)
    parser.add_argument("--device",choices=["cuda","cpu"],default="cuda")
    parser.add_argument("--session-epochs",type=int,default=1000)
    parser.add_argument("--hours",type=float,default=6)
    parser.add_argument("--resume",action="store_true")
    args=parser.parse_args()
    if args.session_epochs<1 or args.hours<=0:
        parser.error("Session limits must be positive")
    if args.mode=="prepare":
        prepare(args)
    else:
        train(args)


if __name__=="__main__":
    main()
