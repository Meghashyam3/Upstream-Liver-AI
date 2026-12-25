import os
import torch
import torch.nn as nn
import torch.optim as optim
from torch.amp import GradScaler, autocast # Updated for latest PyTorch
from tqdm import tqdm
import numpy as np

from data_loader import get_dataloaders
from models.unet import AttentionUNet

# --- 1. Configuration & Paths ---
# PATHS FIXED FOR LOCAL VS CODE ENVIRONMENT
TRAIN_DIR = './data/processed/train/'
VAL_DIR = './data/processed/val/'
WEIGHTS_DIR = './weights/'

BATCH_SIZE = 16
LEARNING_RATE = 1e-4
NUM_EPOCHS = 30

os.makedirs(WEIGHTS_DIR, exist_ok=True)

# --- 2. Custom Metrics & Loss ---
class DiceLoss(nn.Module):
    def __init__(self, smooth=1e-6):
        super(DiceLoss, self).__init__()
        self.smooth = smooth

    def forward(self, inputs, targets):
        # ARCHITECTURE FIX: Apply sigmoid here safely to convert logits to probabilities
        inputs = torch.sigmoid(inputs)

        inputs = inputs.view(-1)
        targets = targets.view(-1)
        intersection = (inputs * targets).sum()
        dice = (2.*intersection + self.smooth)/(inputs.sum() + targets.sum() + self.smooth)
        return 1 - dice

class BCEDiceLoss(nn.Module):
    def __init__(self):
        super(BCEDiceLoss, self).__init__()
        # ARCHITECTURE FIX: Use BCEWithLogitsLoss for safe mixed-precision
        self.bce = nn.BCEWithLogitsLoss()
        self.dice = DiceLoss()

    def forward(self, inputs, targets):
        return self.bce(inputs, targets) + self.dice(inputs, targets)

def calculate_dice_score(preds, targets, threshold=0.5, smooth=1e-6):
    # Convert raw logits to probabilities before thresholding
    preds = torch.sigmoid(preds)
    preds = (preds > threshold).float()
    preds = preds.view(-1)
    targets = targets.view(-1)
    intersection = (preds * targets).sum()
    dice = (2. * intersection + smooth) / (preds.sum() + targets.sum() + smooth)
    return dice.item()

# --- 3. Main Training Function ---
def train_model():
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print(f"--- INITIALIZING TRAINING ON: {device.type.upper()} ---")

    print("Loading DataLoaders...")
    train_loader, val_loader = get_dataloaders(TRAIN_DIR, VAL_DIR, batch_size=BATCH_SIZE)

    model = AttentionUNet(in_channels=1, out_channels=1).to(device)
    criterion = BCEDiceLoss()
    optimizer = optim.Adam(model.parameters(), lr=LEARNING_RATE)

    # Updated GradScaler syntax to fix the warnings
    scaler = GradScaler('cuda')

    best_val_dice = 0.0

    print(f"Starting Training for {NUM_EPOCHS} Epochs...\n")

    for epoch in range(NUM_EPOCHS):
        model.train()
        train_loss = 0.0

        loop = tqdm(train_loader, desc=f"Epoch {epoch+1}/{NUM_EPOCHS} [Train]", leave=False)
        for images, masks in loop:
            images = images.to(device)
            masks = masks.to(device)

            optimizer.zero_grad()

            # Updated autocast syntax to fix the warnings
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
        val_dice = 0.0

        with torch.no_grad():
            for images, masks in val_loader:
                images = images.to(device)
                masks = masks.to(device)

                with autocast('cuda'):
                    predictions = model(images)
                    loss = criterion(predictions, masks)

                val_loss += loss.item()
                val_dice += calculate_dice_score(predictions, masks)

        avg_val_loss = val_loss / len(val_loader)
        avg_val_dice = val_dice / len(val_loader)

        print(f"Epoch {epoch+1:02d}/{NUM_EPOCHS} | Train Loss: {avg_train_loss:.4f} | Val Loss: {avg_val_loss:.4f} | Val Dice: {avg_val_dice:.4f}")

        if avg_val_dice > best_val_dice:
            best_val_dice = avg_val_dice
            save_path = os.path.join(WEIGHTS_DIR, 'unet_liver_stage1_best.pth')
            torch.save(model.state_dict(), save_path)
            print(f" -> Checkpoint saved! New Best Val Dice: {best_val_dice:.4f}")

    print(f"\n--- TRAINING COMPLETE ---")
    print(f"Best Validation Dice Score: {best_val_dice:.4f}")
    print(f"Model saved to: {WEIGHTS_DIR}unet_liver_stage1_best.pth")

if __name__ == "__main__":
    train_model()