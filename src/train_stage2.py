import os
import torch
import torch.nn as nn
import torch.optim as optim
from torch.amp import GradScaler, autocast
from tqdm import tqdm
import numpy as np

# Import our custom modules
from models.unet import AttentionUNet

# --- 1. Configuration & Paths ---
STAGE2_TRAIN_DIR = './data/processed/stage2_train/'
STAGE2_VAL_DIR = './data/processed/stage2_val/'
WEIGHTS_DIR = './weights/'

BATCH_SIZE = 16
LEARNING_RATE = 1e-4
NUM_EPOCHS = 40 # Stage 2 often requires slightly more epochs to converge

os.makedirs(WEIGHTS_DIR, exist_ok=True)

# --- 2. Custom Metrics & Loss (Stage 2 Specific) ---

class DiceLoss(nn.Module):
    def __init__(self, smooth=1e-6):
        super(DiceLoss, self).__init__()
        self.smooth = smooth

    def forward(self, inputs, targets):
        inputs = torch.sigmoid(inputs)
        inputs = inputs.view(-1)
        targets = targets.view(-1)
        intersection = (inputs * targets).sum()                            
        dice = (2.*intersection + self.smooth)/(inputs.sum() + targets.sum() + self.smooth)  
        return 1 - dice

class FocalLoss(nn.Module):
    """
    Focal Loss dynamically scales the cross entropy loss based on prediction confidence.
    Hard-to-predict pixels are weighted heavily; easy pixels are down-weighted to 0.
    """
    def __init__(self, alpha=0.25, gamma=2.0, reduction='mean'):
        super(FocalLoss, self).__init__()
        self.alpha = alpha
        self.gamma = gamma
        self.bce_with_logits = nn.BCEWithLogitsLoss(reduction='none')
        self.reduction = reduction

    def forward(self, inputs, targets):
        # Compute standard BCE
        bce_loss = self.bce_with_logits(inputs, targets)
        
        # Get probabilities to calculate the focal weight
        pt = torch.exp(-bce_loss) 
        
        # Calculate Focal Loss formula: alpha * (1-pt)^gamma * BCE
        focal_loss = self.alpha * (1 - pt) ** self.gamma * bce_loss

        if self.reduction == 'mean':
            return focal_loss.mean()
        elif self.reduction == 'sum':
            return focal_loss.sum()
        return focal_loss

class DiceFocalLoss(nn.Module):
    def __init__(self):
        super(DiceFocalLoss, self).__init__()
        self.dice = DiceLoss()
        self.focal = FocalLoss(alpha=0.25, gamma=2.0)
        
    def forward(self, inputs, targets):
        # We weigh them equally, but this can be tuned (e.g., 0.5 * focal + 0.5 * dice)
        return self.focal(inputs, targets) + self.dice(inputs, targets)

def calculate_dice_score(preds, targets, threshold=0.5, smooth=1e-6):
    preds = torch.sigmoid(preds)
    preds = (preds > threshold).float()
    preds = preds.view(-1)
    targets = targets.view(-1)
    
    # If both prediction and target are entirely empty (true negative slice), 
    # the dice score is technically 1.0 (perfect agreement).
    if preds.sum() == 0 and targets.sum() == 0:
        return 1.0
        
    intersection = (preds * targets).sum()
    dice = (2. * intersection + smooth) / (preds.sum() + targets.sum() + smooth)
    return dice.item()

# --- 3. Main Training Function ---
def train_stage2():
    from data_loader_stage2 import get_stage2_dataloaders

    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print(f"--- INITIALIZING STAGE 2 (LESION) TRAINING ON: {device.type.upper()} ---")

    print("Loading Stage 2 DataLoaders with Positive-Heavy Sampler...")
    train_loader, val_loader = get_stage2_dataloaders(STAGE2_TRAIN_DIR, STAGE2_VAL_DIR, batch_size=BATCH_SIZE)
    
    # We initialize a FRESH U-Net for Stage 2. We do NOT use the Stage 1 weights.
    model = AttentionUNet(in_channels=1, out_channels=1).to(device)
    
    # Use our newly engineered Dice + Focal Loss
    criterion = DiceFocalLoss()
    optimizer = optim.Adam(model.parameters(), lr=LEARNING_RATE)
    
    scaler = GradScaler('cuda')
    
    best_val_dice = 0.0
    
    print(f"Starting Stage 2 Training for {NUM_EPOCHS} Epochs...\n")
    
    for epoch in range(NUM_EPOCHS):
        model.train()
        train_loss = 0.0
        
        loop = tqdm(train_loader, desc=f"Epoch {epoch+1}/{NUM_EPOCHS} [Train]", leave=False)
        for images, masks in loop:
            images = images.to(device)
            masks = masks.to(device)
            
            optimizer.zero_grad()
            
            with autocast('cuda'):
                predictions = model(images)
                loss = criterion(predictions, masks)
            
            scaler.scale(loss).backward()
            scaler.step(optimizer)
            scaler.update()
            
            train_loss += loss.item()
            loop.set_postfix(loss=loss.item())
            
        avg_train_loss = train_loss / len(train_loader)
        
        # --- Validation Loop ---
        model.eval()
        val_loss = 0.0
        intersection = 0
        foreground_total = 0
        
        with torch.no_grad():
            for images, masks in val_loader:
                images = images.to(device)
                masks = masks.to(device)
                
                with autocast('cuda'):
                    predictions = model(images)
                    loss = criterion(predictions, masks)
                
                val_loss += loss.item()
                foreground = predictions > 0
                reference = masks > 0.5
                intersection += (foreground & reference).sum().item()
                foreground_total += foreground.sum().item() + reference.sum().item()
                
        avg_val_loss = val_loss / len(val_loader)
        avg_val_dice = 2 * intersection / foreground_total if foreground_total else 0.0
        
        print(f"Epoch {epoch+1:02d}/{NUM_EPOCHS} | Train Loss: {avg_train_loss:.4f} | Val Loss: {avg_val_loss:.4f} | Val Dice: {avg_val_dice:.4f}")
        
        if avg_val_dice > best_val_dice:
            best_val_dice = avg_val_dice
            save_path = os.path.join(WEIGHTS_DIR, 'unet_lesion_stage2_best.pth')
            torch.save(model.state_dict(), save_path)
            print(f" -> Checkpoint saved! New Best Val Dice: {best_val_dice:.4f}")

    print(f"\n--- STAGE 2 TRAINING COMPLETE ---")
    print(f"Best Validation Dice Score: {best_val_dice:.4f}")
    print(f"Model saved to: {WEIGHTS_DIR}unet_lesion_stage2_best.pth")

if __name__ == "__main__":
    train_stage2()