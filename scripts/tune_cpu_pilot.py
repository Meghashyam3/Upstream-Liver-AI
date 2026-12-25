import torch
import torch.nn.functional as F
import numpy as np
from pathlib import Path
from totalseg_inference import load_predictor


def tune(predictor, folder):
    net = predictor.network
    net.load_state_dict(predictor.list_of_parameters[0])
    net.train()
    net.encoder.requires_grad_(False)
    optimizer = torch.optim.AdamW([p for p in net.parameters() if p.requires_grad], lr=1e-5)
    with np.load(folder / "train.npz") as data:
        x = torch.from_numpy(data["x"])[:, None]
        y = torch.from_numpy(data["y"]).long()
    stats = predictor.plans_manager.foreground_intensity_properties_per_channel["0"]
    x = (x.clamp(stats["percentile_00_5"], stats["percentile_99_5"]) - stats["mean"]) / stats["std"]
    for step, index in enumerate(np.random.default_rng(42).permutation(len(x)), 1):
        target = y[index:index+1]
        optimizer.zero_grad(set_to_none=True)
        logits = net(x[index:index+1])
        prob = logits.softmax(1)[:, 1]
        dice = (2 * (prob * target).sum() + 1) / (prob.sum() + target.sum() + 1)
        loss = F.cross_entropy(logits, target) + 1 - dice
        if not torch.isfinite(loss):
            raise ValueError("Invalid training loss")
        loss.backward()
        optimizer.step()
        if step % 5 == 0:
            print("CPU training step", step, float(loss.detach()), flush=True)
    net.eval()
    torch.save(net.state_dict(), folder / "candidate.pth")


if __name__ == "__main__":
    predictor = load_predictor(Path("/models/totalseg"), torch.device("cpu"),
                               (("background", 0), ("liver_lesion", 1)))
    tune(predictor, Path("/case"))

