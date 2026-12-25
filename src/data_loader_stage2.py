import os
import glob
import numpy as np
import cv2
import random
import torch
import torchvision.transforms.functional as TF
from torch.utils.data import Dataset, DataLoader, Sampler
from tqdm import tqdm

class Stage2LesionDataset(Dataset):
    def __init__(self, data_dir, augment=False):
        """
        PyTorch Dataset for Stage 2: Liver Lesion Segmentation.
        Automatically scans all masks on initialization to separate 
        positive (lesion) and negative (healthy) slices for custom batching.
        Applies robust Data Augmentation if enabled.
        """
        self.data_dir = data_dir
        self.augment = augment
        self.ct_files = sorted(glob.glob(os.path.join(data_dir, '*_ct.npy')))
        
        self.pos_indices = []
        self.neg_indices = []
        
        print(f"--- Initializing Stage 2 Dataset from {data_dir} ---")
        
        # Scan all masks to detect lesions
        loop = tqdm(range(len(self.ct_files)), desc="Scanning for Lesions")
        for i in loop:
            ct_path = self.ct_files[i]
            mask_path = ct_path.replace('_ct.npy', '_mask.npy')
            
            # Use memory mapping (mmap_mode='r') to check max value without loading the whole array into RAM
            mask_arr = np.load(mask_path, mmap_mode='r')
            
            if np.max(mask_arr) > 0:
                self.pos_indices.append(i)
            else:
                self.neg_indices.append(i)
                
        self.total_pos = len(self.pos_indices)
        self.total_neg = len(self.neg_indices)
        
        if self.total_pos == 0 and len(self.ct_files) > 0:
            print("WARNING: ZERO positive slices found. Check your ROI extraction step!")
            
    def __len__(self):
        return len(self.ct_files)

    def __getitem__(self, idx):
        ct_path = self.ct_files[idx]
        mask_path = ct_path.replace('_ct.npy', '_mask.npy')

        # Load the 256x256 arrays created by our ROI Bridge
        ct_arr = np.load(ct_path)
        mask_arr = np.load(mask_path)

        # Convert to PyTorch Tensors and add Channel Dimension (1, 256, 256)
        ct_tensor = torch.tensor(ct_arr, dtype=torch.float32).unsqueeze(0)
        mask_tensor = torch.tensor(mask_arr, dtype=torch.float32).unsqueeze(0)

        # Apply Synchronized Data Augmentation
        if self.augment:
            if random.random() > 0.5:
                ct_tensor = TF.hflip(ct_tensor)
                mask_tensor = TF.hflip(mask_tensor)
            
            if random.random() > 0.5:
                ct_tensor = TF.vflip(ct_tensor)
                mask_tensor = TF.vflip(mask_tensor)
                
            if random.random() > 0.5:
                angle = random.uniform(-15, 15)
                ct_tensor = TF.rotate(ct_tensor, angle)
                mask_tensor = TF.rotate(mask_tensor, angle, interpolation=TF.InterpolationMode.NEAREST)
                
            if random.random() > 0.5:
                noise = torch.randn_like(ct_tensor) * 0.03
                ct_tensor = torch.clamp(ct_tensor + noise, 0.0, 1.0)
                
            if random.random() > 0.5:
                brightness_factor = random.uniform(0.8, 1.2)
                ct_tensor = TF.adjust_brightness(ct_tensor, brightness_factor)
                contrast_factor = random.uniform(0.8, 1.2)
                ct_tensor = TF.adjust_contrast(ct_tensor, contrast_factor)

        return ct_tensor, mask_tensor

class BalancedLesionSampler(Sampler):
    """
    Custom Batch Sampler that guarantees a 50/50 split of positive and negative 
    slices in every single training batch.
    """
    def __init__(self, pos_indices, neg_indices, batch_size):
        self.pos_indices = np.array(pos_indices)
        self.neg_indices = np.array(neg_indices)
        self.batch_size = batch_size
        self.half_batch = batch_size // 2
        
        # Define an epoch length based on the total dataset size
        self.num_batches = (len(pos_indices) + len(neg_indices)) // batch_size

    def __iter__(self):
        # Shuffle indices at the start of every epoch
        np.random.shuffle(self.pos_indices)
        np.random.shuffle(self.neg_indices)
        
        pos_idx = 0
        neg_idx = 0
        
        for _ in range(self.num_batches):
            batch = []
            
            # Grab positive slices
            for _ in range(self.half_batch):
                if pos_idx >= len(self.pos_indices):
                    np.random.shuffle(self.pos_indices)
                    pos_idx = 0
                batch.append(self.pos_indices[pos_idx])
                pos_idx += 1
                
            # Grab negative slices
            for _ in range(self.batch_size - self.half_batch):
                if neg_idx >= len(self.neg_indices):
                    np.random.shuffle(self.neg_indices)
                    neg_idx = 0
                batch.append(self.neg_indices[neg_idx])
                neg_idx += 1
                
            # Shuffle within the batch so lesions aren't always in the first half
            np.random.shuffle(batch)
            yield batch

    def __len__(self):
        return self.num_batches

def get_stage2_dataloaders(train_dir, val_dir, batch_size=16):
    """
    Creates and returns the Stage 2 DataLoaders.
    Applies the BalancedLesionSampler ONLY to the training set.
    """
    train_dataset = Stage2LesionDataset(train_dir, augment=True)
    val_dataset = Stage2LesionDataset(val_dir, augment=False)
    
    print("\n--- Dataset Distribution ---")
    print(f"Training:   {train_dataset.total_pos} Pos / {train_dataset.total_neg} Neg")
    print(f"Validation: {val_dataset.total_pos} Pos / {val_dataset.total_neg} Neg")

    # The Custom Sampler takes over the 'shuffle' and 'batch_size' arguments
    balanced_sampler = BalancedLesionSampler(train_dataset.pos_indices, train_dataset.neg_indices, batch_size)
    
    train_loader = DataLoader(train_dataset, batch_sampler=balanced_sampler, num_workers=0)
    
    # Validation must represent real-world distribution, so no balancing here
    val_loader = DataLoader(val_dataset, batch_size=batch_size, shuffle=False, num_workers=0)

    return train_loader, val_loader


# ==========================================
# DIAGNOSTIC TEST (Runs only if executed directly)
# ==========================================
if __name__ == "__main__":
    print("--- TESTING STAGE 2 DATALOADER ---")
    TRAIN_DIR = './data/processed/stage2_train/'
    VAL_DIR = './data/processed/stage2_val/'
    
    train_loader, val_loader = get_stage2_dataloaders(TRAIN_DIR, VAL_DIR, batch_size=16)
    
    print("\n--- Testing Balanced Batch Integrity ---")
    # Pull one batch
    images, masks = next(iter(train_loader))
    
    # Count how many slices in this batch have a lesion
    batch_pos_count = 0
    for i in range(masks.shape[0]):
        if torch.max(masks[i]) > 0:
            batch_pos_count += 1
            
    print(f"Batch Size:         {images.shape[0]}")
    print(f"Images Shape:       {images.shape}")
    print(f"Masks Shape:        {masks.shape}")
    print(f"Positive Slices:    {batch_pos_count} (Expected: 8)")
    print(f"Negative Slices:    {images.shape[0] - batch_pos_count} (Expected: 8)")
    
    if batch_pos_count == images.shape[0] // 2:
        print("\nSUCCESS! Positive-Heavy Batching is functioning perfectly.")
    else:
        print("\nWARNING: Batch distribution is incorrect.")