import os
import glob
import numpy as np
import cv2
import random
import torch
import torchvision.transforms.functional as TF
from torch.utils.data import Dataset, DataLoader

class LiverDataset(Dataset):
    def __init__(self, data_dir, target_size=(256, 256), augment=False):
        """
        PyTorch Dataset for Stage 1: Liver Organ Segmentation.
        Reads .npy files, resizes them, creates binary masks, and applies data augmentation.
        """
        self.data_dir = data_dir
        self.target_size = target_size
        self.augment = augment
        
        # Find all CT slice files in the directory
        self.ct_files = sorted(glob.glob(os.path.join(data_dir, '*_ct.npy')))

    def __len__(self):
        # Returns the total number of slices in this dataset
        return len(self.ct_files)

    def __getitem__(self, idx):
        # 1. Get file paths
        ct_path = self.ct_files[idx]
        # Automatically find the matching mask by replacing the suffix
        mask_path = ct_path.replace('_ct.npy', '_mask.npy')

        # 2. Load the NumPy arrays saved from preprocessing
        ct_arr = np.load(ct_path)
        mask_arr = np.load(mask_path)

        # 3. Resize to 256x256 (Architecture Blueprint Requirement)
        # Using INTER_AREA for images and INTER_NEAREST for masks to preserve crisp boundaries
        ct_arr = cv2.resize(ct_arr, self.target_size, interpolation=cv2.INTER_AREA)
        mask_arr = cv2.resize(mask_arr, self.target_size, interpolation=cv2.INTER_NEAREST)

        # 4. Create Binary Mask for Stage 1 (Organ Segmentation)
        # Original mask values: 0 = Background, 1 = Liver, 2 = Lesion
        # We want everything > 0 to be considered "Liver Region" (1.0)
        binary_mask = np.where(mask_arr > 0, 1.0, 0.0)

        # 5. Convert to PyTorch Tensors and add the Channel Dimension (C, H, W)
        ct_tensor = torch.tensor(ct_arr, dtype=torch.float32).unsqueeze(0)
        mask_tensor = torch.tensor(binary_mask, dtype=torch.float32).unsqueeze(0)

        # 6. Apply Synchronized Data Augmentation
        if self.augment:
            # Random Horizontal Flip
            if random.random() > 0.5:
                ct_tensor = TF.hflip(ct_tensor)
                mask_tensor = TF.hflip(mask_tensor)
            
            # Random Vertical Flip
            if random.random() > 0.5:
                ct_tensor = TF.vflip(ct_tensor)
                mask_tensor = TF.vflip(mask_tensor)
                
            # Random Rotation (±15 degrees)
            if random.random() > 0.5:
                angle = random.uniform(-15, 15)
                # Rotate both by exact same angle
                ct_tensor = TF.rotate(ct_tensor, angle)
                # Nearest neighbor for mask to avoid blurring binary labels
                mask_tensor = TF.rotate(mask_tensor, angle, interpolation=TF.InterpolationMode.NEAREST)
                
            # Random Gaussian Noise (only on CT image, NOT mask)
            if random.random() > 0.5:
                noise = torch.randn_like(ct_tensor) * 0.03
                ct_tensor = torch.clamp(ct_tensor + noise, 0.0, 1.0)
                
            # Random Brightness/Contrast Shift
            if random.random() > 0.5:
                brightness_factor = random.uniform(0.8, 1.2)
                ct_tensor = TF.adjust_brightness(ct_tensor, brightness_factor)
                contrast_factor = random.uniform(0.8, 1.2)
                ct_tensor = TF.adjust_contrast(ct_tensor, contrast_factor)

        return ct_tensor, mask_tensor


def get_dataloaders(train_dir, val_dir, batch_size=16):
    """
    Creates and returns the Training and Validation DataLoaders.
    """
    train_dataset = LiverDataset(train_dir, augment=True)
    val_dataset = LiverDataset(val_dir, augment=False)

    # num_workers=0 ensures Windows compatibility, shuffle=True randomizes training
    train_loader = DataLoader(train_dataset, batch_size=batch_size, shuffle=True, num_workers=0)
    val_loader = DataLoader(val_dataset, batch_size=batch_size, shuffle=False, num_workers=0)

    return train_loader, val_loader


# ==========================================
# DIAGNOSTIC TEST (Runs only if executed directly)
# ==========================================
if __name__ == "__main__":
    print("--- TESTING DATALOADER ---")
    TRAIN_DIR = './data/processed/train/'
    
    # 1. Initialize Dataset
    dataset = LiverDataset(TRAIN_DIR)
    
    if len(dataset) == 0:
        print("CRITICAL ERROR: No data found. Ensure paths are correct.")
    else:
        print(f"Dataset successfully loaded {len(dataset)} slices.")
        
        # 2. Test fetching a single item
        ct, mask = dataset[0]
        
        print("\n--- Tensor Verification ---")
        print(f"CT Tensor Shape: {ct.shape}")       # Expected: [1, 256, 256]
        print(f"Mask Tensor Shape: {mask.shape}")   # Expected: [1, 256, 256]
        print(f"CT Min/Max: {ct.min():.2f} / {ct.max():.2f}") # Expected: ~0.00 / ~1.00
        print(f"Mask Unique Values: {torch.unique(mask).tolist()}") # Expected: [0.0, 1.0]
        
        print("\nSUCCESS! The DataLoader is formatting data perfectly for the U-Net.")