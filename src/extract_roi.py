import argparse
import os
import glob
import json
import numpy as np
import cv2
import torch
from skimage.measure import label
from tqdm import tqdm
   
# Import the Stage 1 model
from models.unet import AttentionUNet

# --- 1. Configuration & Paths ---
TRAIN_DIR = './data/processed/train/'
VAL_DIR = './data/processed/val/'
STAGE2_TRAIN_DIR = './data/processed/stage2_train/'
STAGE2_VAL_DIR = './data/processed/stage2_val/'
WEIGHTS_PATH = './weights/unet_liver_stage1_best.pth'


PADDING = 20
TARGET_SIZE = (256, 256)

# --- 2. Helper Functions ---
def get_largest_connected_component(binary_mask):
    """Removes false positive noise by keeping only the largest continuous blob."""
    labels = label(binary_mask)
    if labels.max() == 0:
        return binary_mask # Empty mask
    
    # Calculate sizes of all components, ignore background (index 0)
    bincount = np.bincount(labels.flat)
    largest_cc_label = np.argmax(bincount[1:]) + 1
    
    largest_cc = (labels == largest_cc_label).astype(np.float32)
    return largest_cc

def extract_and_pad_roi(ct_array, mask_array, pred_mask, metadata_dict, file_id, *, preserve_context=False):
    """
    Applies LCC, tissue masking, bounding box cropping, and zero-padding.
    Returns the zero-padded CT, Lesion Mask, and updates coordinate metadata.
    """
    # 1. LCC Cleanup
    clean_liver_mask = get_largest_connected_component(pred_mask)
    
    if np.max(clean_liver_mask) == 0:
        return None, None # No liver found, skip this slice
        
    # 2. Tissue Masking (Black out everything outside the liver)
    masked_ct = ct_array if preserve_context else ct_array * clean_liver_mask
    
    # 3. Bounding Box & Safety Padding
    rows, cols = np.where(clean_liver_mask > 0)
    min_y, max_y = np.min(rows), np.max(rows)
    min_x, max_x = np.min(cols), np.max(cols)
    
    # Apply safety padding and clamp to image boundaries (256x256)
    min_y = max(0, min_y - PADDING)
    max_y = min(TARGET_SIZE[0], max_y + PADDING)
    min_x = max(0, min_x - PADDING)
    max_x = min(TARGET_SIZE[1], max_x + PADDING)
    
    # 4. Crop the ROI
    cropped_ct = masked_ct[min_y:max_y, min_x:max_x]
    cropped_mask = mask_array[min_y:max_y, min_x:max_x]
    
    # 5. Stage 2 Target Conversion: Lesion=1.0, Everything else=0.0
    lesion_mask = np.where(cropped_mask == 2, 1.0, 0.0)
    
    # 6. Zero-Padding to Fixed Tensor without stretching
    h, w = cropped_ct.shape
    stage2_ct = np.zeros(TARGET_SIZE, dtype=np.float32)
    stage2_mask = np.zeros(TARGET_SIZE, dtype=np.float32)
    
    # Calculate center offsets
    offset_y = (TARGET_SIZE[0] - h) // 2
    offset_x = (TARGET_SIZE[1] - w) // 2
    
    # Paste the cropped arrays into the center of the dark tensors
    stage2_ct[offset_y:offset_y+h, offset_x:offset_x+w] = cropped_ct
    stage2_mask[offset_y:offset_y+h, offset_x:offset_x+w] = lesion_mask
    
    # 7. Coordinate Metadata Tracking
    metadata_dict[file_id] = {
        "original_y_min": int(min_y),
        "original_x_min": int(min_x),
        "crop_h": int(h),
        "crop_w": int(w),
        "pad_offset_y": int(offset_y),
        "pad_offset_x": int(offset_x)
    }
    
    return stage2_ct, stage2_mask

# --- 3. Main Processor ---
def process_split(input_dir, output_dir, split_name, model, device, *, preserve_context=False):
    os.makedirs(output_dir, exist_ok=True)
    print(f"\n--- Processing {split_name} Split ---")
    ct_files = sorted(glob.glob(os.path.join(input_dir, '*_ct.npy')))
    
    metadata = {}
    processed_count = 0
    
    loop = tqdm(ct_files, desc="Extracting ROIs")
    for ct_path in loop:
        # Get matching ground truth mask path and file ID
        mask_path = ct_path.replace('_ct.npy', '_mask.npy')
        file_id = os.path.basename(ct_path).replace('_ct.npy', '')
        
        # Load 512x512 original arrays
        ct_512 = np.load(ct_path)
        mask_512 = np.load(mask_path)
        
        # Resize to 256x256 (matching the Stage 1 training scale)
        ct_256 = cv2.resize(ct_512, TARGET_SIZE, interpolation=cv2.INTER_AREA)
        mask_256 = cv2.resize(mask_512, TARGET_SIZE, interpolation=cv2.INTER_NEAREST)
        
        # Prepare tensor for Stage 1 Inference
        tensor = torch.tensor(ct_256, dtype=torch.float32).unsqueeze(0).unsqueeze(0).to(device)
        
        # Inference
        with torch.no_grad():
            pred_logits = model(tensor)
            pred_probs = torch.sigmoid(pred_logits)
            pred_mask = (pred_probs > 0.5).cpu().numpy().squeeze()
        
        # Extract ROI
        stage2_ct, stage2_mask = extract_and_pad_roi(
            ct_256, mask_256, pred_mask, metadata, file_id, preserve_context=preserve_context
        )
        
        # Only save if a liver was successfully detected
        if stage2_ct is not None:
            out_ct_path = os.path.join(output_dir, f"{file_id}_stage2_ct.npy")
            out_mask_path = os.path.join(output_dir, f"{file_id}_stage2_mask.npy")
            
            np.save(out_ct_path, stage2_ct)
            np.save(out_mask_path, stage2_mask)
            processed_count += 1
            
    # Save Metadata JSON for future application layer mapping
    json_path = os.path.join(output_dir, f"{split_name}_metadata.json")
    with open(json_path, 'w') as f:
        json.dump(metadata, f, indent=4)
        
    print(f"-> {split_name} Complete: Saved {processed_count}/{len(ct_files)} liver-positive slices.")
    print(f"-> Metadata saved to {json_path}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate Stage 2 liver ROI crops")
    parser.add_argument("--preserve-context", action="store_true",
                        help="Keep CT tissue around the liver and write to separate context directories")
    args = parser.parse_args()
    suffix = "_context" if args.preserve_context else ""
    print("--- INITIALIZING ROI EXTRACTION BRIDGE ---")
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print(f"Using Device: {device.type.upper()}")
    
    if not os.path.exists(WEIGHTS_PATH):
        raise FileNotFoundError(WEIGHTS_PATH)
    else:
        # Load Stage 1 Model
        print("Loading Stage 1 Liver U-Net Weights...")
        model = AttentionUNet(in_channels=1, out_channels=1).to(device)
        model.load_state_dict(torch.load(WEIGHTS_PATH, map_location=device, weights_only=True))
        model.eval()
        
        # Process Datasets
        process_split(TRAIN_DIR, STAGE2_TRAIN_DIR.rstrip("/") + suffix, "Train", model, device,
                      preserve_context=args.preserve_context)
        process_split(VAL_DIR, STAGE2_VAL_DIR.rstrip("/") + suffix, "Validation", model, device,
                      preserve_context=args.preserve_context)
        print("\n--- PHASE 3 COMPLETE ---")