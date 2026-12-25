import os
import glob
import numpy as np
import cv2
from skimage.measure import label, regionprops
from tqdm import tqdm

# --- Configuration ---
INPUT_TRAIN = './data/processed/stage2_train/'
INPUT_VAL = './data/processed/stage2_val/'

OUT_DIR = './data/classifier/'
TARGET_SIZE = (128, 128)
PADDING = 10

def setup_directories():
    """Creates strictly separated directories for the classification dataset."""
    dirs = [
        'train/true_lesion', 'train/false_positive',
        'val/true_lesion', 'val/false_positive'
    ]
    for d in dirs:
        os.makedirs(os.path.join(OUT_DIR, d), exist_ok=True)

def extract_patches(input_dir, split_name):
    print(f"--- Extracting {split_name} Patches ---")
    ct_files = sorted(glob.glob(os.path.join(input_dir, '*_ct.npy')))
    
    true_lesion_count = 0
    false_positive_count = 0

    for ct_path in tqdm(ct_files, desc=f"Processing {split_name}"):
        mask_path = ct_path.replace('_ct.npy', '_mask.npy')
        file_id = os.path.basename(ct_path).replace('_ct.npy', '')
        
        ct_arr = np.load(ct_path)
        mask_arr = np.load(mask_path)
        
        # 1. Extract True Lesions (Ground Truth == 1.0)
        labels = label(mask_arr > 0)
        regions = regionprops(labels)
        
        for idx, region in enumerate(regions):
            min_y, min_x, max_y, max_x = region.bbox
            
            # Add padding
            min_y, max_y = max(0, min_y - PADDING), min(256, max_y + PADDING)
            min_x, max_x = max(0, min_x - PADDING), min(256, max_x + PADDING)
            
            lesion_crop = ct_arr[min_y:max_y, min_x:max_x]
            lesion_resized = cv2.resize(lesion_crop, TARGET_SIZE, interpolation=cv2.INTER_AREA)
            
            out_path = os.path.join(OUT_DIR, split_name, 'true_lesion', f"{file_id}_lesion_{idx}.npy")
            np.save(out_path, lesion_resized)
            true_lesion_count += 1
            
        # 2. Extract False Positives (Healthy Liver)
        # Only extract healthy patches if there are NO lesions in this slice to ensure absolute purity
        if len(regions) == 0:
            # We know the liver is roughly in the center due to our ROI bridge. 
            # We take a 64x64 crop from the center and resize it to 128x128
            center_y, center_x = 128, 128
            hc = 32 # half-crop
            healthy_crop = ct_arr[center_y-hc:center_y+hc, center_x-hc:center_x+hc]
            
            # Ensure we didn't accidentally crop empty black background
            if np.mean(healthy_crop) > 0.1: 
                healthy_resized = cv2.resize(healthy_crop, TARGET_SIZE, interpolation=cv2.INTER_AREA)
                out_path = os.path.join(OUT_DIR, split_name, 'false_positive', f"{file_id}_healthy.npy")
                np.save(out_path, healthy_resized)
                false_positive_count += 1

    print(f"Extraction Complete for {split_name}:")
    print(f" -> True Lesions: {true_lesion_count}")
    print(f" -> Healthy Patches (False Positives): {false_positive_count}\n")

if __name__ == "__main__":
    print("--- INITIALIZING CLASSIFIER DATASET PREPARATION ---")
    setup_directories()
    extract_patches(INPUT_TRAIN, 'train')
    extract_patches(INPUT_VAL, 'val')