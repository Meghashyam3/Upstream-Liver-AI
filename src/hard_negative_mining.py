import os
import shutil
import numpy as np
import torch
from tqdm import tqdm
from data_loader_stage2 import Stage2LesionDataset
from models.unet_architecture import UNet

def calculate_dice(pred_mask, true_mask):
    """Calculates DICE coefficient for a single slice."""
    pred = (pred_mask > 0.5).float()
    true = (true_mask > 0.5).float()
    
    intersection = (pred * true).sum()
    union = pred.sum() + true.sum()
    
    if union == 0:
        return 1.0  # Both are completely empty (perfect match)
        
    return (2. * intersection / union).item()

def mine_hard_negatives(val_dir, weights_path, output_dir, dice_threshold=0.3):
    """
    Runs the model on the validation set, finds slices where the model
    failed completely (DICE < threshold), and isolates them for retraining.
    """
    print("=======================================")
    print("🧨 STARTING HARD NEGATIVE MINING")
    print("=======================================")
    
    os.makedirs(output_dir, exist_ok=True)
    
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print(f"Using device: {device}")
    
    # 1. Load Model
    model = UNet(in_channels=1, out_channels=1).to(device)
    if os.path.exists(weights_path):
        model.load_state_dict(torch.load(weights_path, map_location=device))
        print(f"Loaded weights from {weights_path}")
    else:
        print(f"CRITICAL: Weights not found at {weights_path}. Cannot mine negatives.")
        return
        
    model.eval()
    
    # 2. Load Validation Dataset
    # We set augment=False because we want to evaluate the raw validation data
    dataset = Stage2LesionDataset(val_dir, augment=False)
    print(f"Scanning {len(dataset)} validation slices...")
    
    hard_negatives_found = 0
    
    with torch.no_grad():
        for i in tqdm(range(len(dataset))):
            ct_tensor, mask_tensor = dataset[i]
            
            # We only care about mining slices that actually HAVE a lesion.
            # If there's no lesion, a failure is a false positive (which is also bad, 
            # but usually we want to prioritize missed tumors).
            if torch.max(mask_tensor) == 0:
                continue 
                
            # Run Inference
            ct_tensor = ct_tensor.unsqueeze(0).to(device) # Add batch dim
            pred = model(ct_tensor)
            pred = torch.sigmoid(pred).cpu().squeeze(0)
            
            # Calculate DICE
            dice = calculate_dice(pred, mask_tensor)
            
            # If the model completely missed the tumor (DICE is terrible)
            if dice < dice_threshold:
                # We found a Hard Negative!
                hard_negatives_found += 1
                
                # The original file path
                original_ct_path = dataset.ct_files[i]
                original_mask_path = original_ct_path.replace('_ct.npy', '_mask.npy')
                
                # Copy to the hard batch directory
                filename = os.path.basename(original_ct_path)
                dest_ct = os.path.join(output_dir, f"hard_{filename}")
                dest_mask = os.path.join(output_dir, f"hard_{filename}".replace('_ct.npy', '_mask.npy'))
                
                shutil.copy(original_ct_path, dest_ct)
                shutil.copy(original_mask_path, dest_mask)
                
    print("\n=======================================")
    print("🎯 MINING COMPLETE")
    print(f"Identified and Isolated {hard_negatives_found} Hard Negatives!")
    print(f"Saved to: {output_dir}")
    print("Next Step: Run a training loop using exclusively this hard batch folder!")
    print("=======================================")

if __name__ == "__main__":
    VAL_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'data', 'processed', 'stage2_val'))
    WEIGHTS_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'weights', 'best_stage2_model.pth'))
    OUTPUT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'data', 'processed', 'hard_batch'))
    
    mine_hard_negatives(VAL_DIR, WEIGHTS_PATH, OUTPUT_DIR)
