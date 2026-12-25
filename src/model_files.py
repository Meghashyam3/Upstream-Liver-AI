"""Release files used by both the offline installer and the CPU worker."""
from pathlib import Path
import hashlib

MODELS = {
    "297": (
        "v2.0.4-weights", "Dataset297_TotalSegmentator_total_3mm_1559subj_v204",
        "nnUNetTrainerNoMirroring__nnUNetPlans__3d_fullres", 126882706,
        "32c2965cd0a1382196ec96d298000845c524986ff7863fb11d3430bea7474157",
        {
            "dataset.json": "e804e08ad8912e3a6f541741c8c78799d75acbd3f4f3f18ff5f211bbd3da961a",
            "plans.json": "56a77544a7a1523f33ec21cc6060b68855ad73f351c764c0d62c3b25761610b0",
            "fold_0/checkpoint_final.pth": "54d7634ce6294da418b4eb2a23b3fe55bc3821d1c6856a007156a439dd2e6b83",
        },
    ),
    "591": (
        "v2.5.0-weights", "Dataset591_ct_liver_lesions_842subj",
        "nnUNetTrainer__nnUNetPlans__3d_fullres_high", 230940114,
        "b3bdd53de65dc64a46264edfdeb491b18e8f95973a691eeccfa530d1da1678a0",
        {
            "dataset.json": "17a5e21d8b72369f326a8a3819678f6d7089da6e0ed70f911903d6da8220bc09",
            "plans.json": "9812c80a650e8533e74ddb32fab2ce82631907ea12b89903642dbdfbdc5fd5ce",
            "fold_0/checkpoint_final.pth": "a9cd19c9199663152ace71a32b212b2d8846cff865f9f7654891ee71bf523194",
        },
    ),
}


def verify(path, expected):
    with Path(path).open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError(f"Checksum mismatch for {path}. Existing files left in place.")
