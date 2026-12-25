import os
import nibabel as nib
import numpy as np
import glob
import re

# --- Configuration & Paths ---
# Paths are set assuming you run this script from the ROOT folder
RAW_DIR = './data/raw/' 
TRAIN_DIR = './data/processed/train/'
VAL_DIR = './data/processed/val/'

# Ensure output directories exist
os.makedirs(TRAIN_DIR, exist_ok=True)
os.makedirs(VAL_DIR, exist_ok=True)

def window_and_normalize(image, min_hu=-100, max_hu=200):
    """Clips CT to soft tissue range and normalizes to [0, 1]"""
    image_clipped = np.clip(image, min_hu, max_hu)
    return (image_clipped - min_hu) / (max_hu - min_hu)

def main():
    print("--- 1. SCANNING DIRECTORY ---")
    # glob.glob uses wildcards to find ALL files starting with 'volume-' regardless of extension
    volume_files = glob.glob(os.path.join(RAW_DIR, 'volume-*'))
    print(f"Found {len(volume_files)} volume files in '{RAW_DIR}'")

    if len(volume_files) == 0:
        print("\nCRITICAL ERROR: Python sees absolutely ZERO files starting with 'volume-' here.")
        print("Please verify that your files are directly inside the 'data/raw/' folder.")
        return

    # Sort files to maintain order (volume-0, volume-1, etc.)
    volume_files.sort()
    
    # Automatically split 80% Train / 20% Val based on whatever files actually exist
    split_index = int(len(volume_files) * 0.8)
    train_vols = volume_files[:split_index]
    val_vols = volume_files[split_index:]
    
    def process_list(file_list, output_dir, split_name):
        print(f"\n--- Starting {split_name} Extraction ({len(file_list)} files) ---")
        total_saved = 0
        
        for vol_path in file_list:
            # Extract the actual number from the filename
            match = re.search(r'volume-(\d+)', vol_path)
            if not match: continue
            vol_idx = int(match.group(1))
            
            # Find the matching segmentation file using wildcards
            mask_pattern = os.path.join(RAW_DIR, f'segmentation-{vol_idx}*')
            mask_files = glob.glob(mask_pattern)
            
            if len(mask_files) == 0:
                print(f"Warning: Found {vol_path} but no matching segmentation mask. Skipping.")
                continue
                
            mask_path = mask_files[0] # Grab the first match
            
            # Load NIfTI
            vol_data = nib.load(vol_path).get_fdata()
            mask_data = nib.load(mask_path).get_fdata()
            
            num_slices = vol_data.shape[2]
            saved_this_vol = 0
            
            for z in range(num_slices):
                slice_mask = mask_data[:, :, z].T
                
                # 1. Shape Validator: Skip slices that are not 512x512 to prevent crash
                if slice_mask.shape != (512, 512):
                    continue
                
                # 2. RULE: Empty Slice Filtering
                if np.max(slice_mask) == 0:
                    continue
                    
                slice_ct = vol_data[:, :, z].T
                
                # Double-check CT shape matches mask shape
                if slice_ct.shape != (512, 512):
                    continue
                
                processed_ct = window_and_normalize(slice_ct)
                
                ct_filename = os.path.join(output_dir, f'vol_{vol_idx:03d}_slice_{z:03d}_ct.npy')
                mask_filename = os.path.join(output_dir, f'vol_{vol_idx:03d}_slice_{z:03d}_mask.npy')
                
                np.save(ct_filename, processed_ct.astype(np.float32))
                np.save(mask_filename, slice_mask.astype(np.uint8))
                
                saved_this_vol += 1
                total_saved += 1
                
            print(f"Volume {vol_idx}: Saved {saved_this_vol}/{num_slices} valid liver slices.")
            
        print(f"-> {split_name} Complete. Saved {total_saved} total slices.")

    # Execute the splits
    process_list(train_vols, TRAIN_DIR, "TRAINING")
    process_list(val_vols, VAL_DIR, "VALIDATION")

if __name__ == "__main__":
    main()