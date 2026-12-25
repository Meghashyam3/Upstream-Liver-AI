"""Two-GPU continuation of the audited LiTS nnU-Net training recipe."""
import argparse
import json
import os
from pathlib import Path
import shutil
import time

from kaggle_run import DATASET, HERE, digest, unique, SessionComplete

# The single-GPU runner used by the user's epoch-196 Kaggle output.
LEGACY_TRAINER = digest(HERE / "kaggle_run.py")
RELATIVE = Path(DATASET)/"nnUNetTrainer__nnUNetPlans__3d_fullres"


def stage(args):
    marker=unique(args.inputs,"audit_signature.json")
    previous=unique(args.inputs,"lits_training_run.json")
    info=json.loads(previous.read_text())
    if info["signature"]!=json.loads(marker.read_text()) or info["fold"]!=args.fold:
        raise ValueError("Checkpoint cohort or fold differs")
    if info["signature"]["audit"]!=digest(HERE/"audit.json") or info["signature"]["splits"]!=digest(HERE/"splits_final.json"):
        raise ValueError("Starter audit differs")
    if info["plans"]!=digest(marker.parent/"nnUNetPlans.json"):
        raise ValueError("Model plans differ")
    if info["trainer"] not in (LEGACY_TRAINER,digest(Path(__file__))):
        raise ValueError("Unknown source training recipe")
    import torch
    if info["torch_version"]!=str(torch.__version__):
        raise ValueError("Restore the same PyTorch environment as the source run")
    if torch.cuda.device_count()!=2:
        raise RuntimeError("Select Kaggle GPU T4 x2")
    plans=json.loads((marker.parent/"nnUNetPlans.json").read_text())
    if plans["configurations"]["3d_fullres"]["batch_size"]<2:
        raise ValueError("Global batch size cannot be split across two GPUs")
    target=args.output/"results"/RELATIVE
    if target.exists():
        raise ValueError("Start with a fresh output directory")
    source=previous.parent/"results"/RELATIVE
    if not (source/f"fold_{args.fold}"/"checkpoint_latest.pth").is_file():
        raise ValueError("Source must contain checkpoint_latest.pth")
    shutil.copytree(source,target)
    args.output.mkdir(parents=True,exist_ok=True)
    info["trainer"]=digest(Path(__file__))
    (args.output/"lits_training_run.json").write_text(json.dumps(info,indent=2))
    return marker


def worker(args):
    import torch
    import torch.distributed as dist
    rank=int(os.environ["LOCAL_RANK"])
    torch.cuda.set_device(rank)
    torch.set_num_threads(1)
    dist.init_process_group("nccl")
    trainer=None
    try:
        marker=unique(args.inputs,"audit_signature.json")
        os.environ.update(nnUNet_raw="/tmp/lits_unused_raw",
                          nnUNet_preprocessed=str(marker.parent.parent),
                          nnUNet_results=str(args.output/"results"),
                          nnUNet_compile="false",nnUNet_n_proc_DA="1")
        from nnunetv2.run.run_training import get_trainer_from_args
        trainer=get_trainer_from_args(DATASET,"3d_fullres",args.fold,device=torch.device("cuda",rank))
        folder=args.output/"results"/RELATIVE/f"fold_{args.fold}"
        trainer.load_checkpoint(str(folder/"checkpoint_latest.pth"))
        start=trainer.current_epoch
        print(f"GPU rank {rank}: starting at completed epoch {start}; local batch {trainer.batch_size}",flush=True)
        deadline=time.monotonic()+3600*args.hours
        trainer.save_every=1
        save=trainer.save_checkpoint
        def atomic_save(filename):
            if rank==0:
                target=Path(filename)
                pending=target.with_suffix(".pending")
                save(str(pending))
                pending.replace(target)
        trainer.save_checkpoint=atomic_save
        finish=trainer.on_epoch_end
        epoch_times=[]
        def finish_epoch():
            finish()
            torch.cuda.synchronize()
            stop=torch.tensor(int(trainer.current_epoch-start>=args.session_epochs or time.monotonic()>=deadline),
                              device=trainer.device)
            dist.all_reduce(stop,op=dist.ReduceOp.MAX)
            if rank==0:
                epoch_times.append(float(trainer.logger.my_fantastic_logging["epoch_end_timestamps"][-1]-
                                         trainer.logger.my_fantastic_logging["epoch_start_timestamps"][-1]))
                (args.output/"two_gpu_benchmark.json").write_text(json.dumps(dict(
                    start_epoch=start,completed_epoch=trainer.current_epoch,
                    epoch_seconds=epoch_times,mean_seconds=sum(epoch_times)/len(epoch_times),
                    global_batch_size=trainer.configuration_manager.batch_size),indent=2))
            if stop.item() and trainer.current_epoch<trainer.num_epochs:
                raise SessionComplete
        trainer.on_epoch_end=finish_epoch
        try:
            trainer.run_training()
        except SessionComplete:
            if rank==0:
                print(f"Saved completed epoch {trainer.current_epoch}. Attach this output for continuation.",flush=True)
        else:
            trainer.perform_actual_validation(save_probabilities=False)
            dist.barrier()
            if rank==0:
                from score_fold import score_fold
                score_fold(marker.parent,folder/"validation",args.fold)
        dist.barrier()
    finally:
        if trainer is not None:
            for loader in (trainer.dataloader_train,trainer.dataloader_val):
                if hasattr(loader,"_finish"):
                    loader._finish()
        dist.destroy_process_group()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--inputs",type=Path,default=Path("/kaggle/input"))
    p.add_argument("--output",type=Path,default=Path("/kaggle/working"))
    p.add_argument("--fold",type=int,choices=range(5),default=0)
    p.add_argument("--session-epochs",type=int,default=3)
    p.add_argument("--hours",type=float,default=1)
    args=p.parse_args()
    if args.session_epochs<1 or args.hours<=0:
        p.error("Session limits must be positive")
    if "LOCAL_RANK" in os.environ:
        worker(args)
    else:
        stage(args)
        import subprocess,sys
        env=os.environ.copy()
        env.update(OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1")
        command=[sys.executable,"-m","torch.distributed.run","--standalone","--nproc_per_node=2",
                 str(Path(__file__).resolve()),"--inputs",str(args.inputs),"--output",str(args.output),
                 "--fold",str(args.fold),"--session-epochs",str(args.session_epochs),"--hours",str(args.hours)]
        subprocess.run(command,env=env,check=True)


if __name__=="__main__":
    main()
