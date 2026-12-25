import os
import glob
import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim
from torch.utils.data import Dataset, DataLoader
from torch.amp import GradScaler, autocast
from tqdm import tqdm

from classifier import LesionClassifier

# --- Paths ---
TRAIN_DIR = './data/classifier/train/'
VAL_DIR = './data/classifier/val/'
WEIGHTS_DIR = './weights/'
os.makedirs(WEIGHTS_DIR, exist_ok=True)

BATCH_SIZE = 32
LEARNING_RATE = 1e-4
NUM_EPOCHS = 20

class PatchDataset(Dataset):
    def __init__(self, root_dir):
        """Loads .npy patches and assigns labels based on folder structure."""
        self.filepaths = []
        self.labels = []
        
        # Label 0: False Positive (Healthy)
        for f in glob.glob(os.path.join(root_dir, 'false_positive', '*.npy')):
            self.filepaths.append(f)
            self.labels.append(0)
            
        # Label 1: True Lesion
        for f in glob.glob(os.path.join(root_dir, 'true_lesion', '*.npy')):
            self.filepaths.append(f)
            self.labels.append(1)

    def __len__(self):
        return len(self.filepaths)

    def __getitem__(self, idx):
        arr = np.load(self.filepaths[idx])
        tensor = torch.tensor(arr, dtype=torch.float32).unsqueeze(0)
        label = torch.tensor(self.labels[idx], dtype=torch.long)
        return tensor, label

def train_classifier():
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print(f"--- INITIALIZING CLASSIFIER TRAINING ON: {device.type.upper()} ---")

    train_loader = DataLoader(PatchDataset(TRAIN_DIR), batch_size=BATCH_SIZE, shuffle=True)
    val_loader = DataLoader(PatchDataset(VAL_DIR), batch_size=BATCH_SIZE, shuffle=False)

    model = LesionClassifier().to(device)
    criterion = nn.CrossEntropyLoss()
    optimizer = optim.Adam(model.parameters(), lr=LEARNING_RATE)
    scaler = GradScaler('cuda')

    best_val_acc = 0.0

    for epoch in range(NUM_EPOCHS):
        model.train()
        train_loss = 0.0
        correct = 0
        total = 0

        loop = tqdm(train_loader, desc=f"Epoch {epoch+1}/{NUM_EPOCHS} [Train]", leave=False)
        for images, labels in loop:
            images, labels = images.to(device), labels.to(device)
            optimizer.zero_grad()

            with autocast('cuda'):
                outputs = model(images)
                loss = criterion(outputs, labels)

            scaler.scale(loss).backward()
            scaler.step(optimizer)
            scaler.update()

            train_loss += loss.item()
            _, predicted = torch.max(outputs.data, 1)
            total += labels.size(0)
            correct += (predicted == labels).sum().item()

        avg_train_loss = train_loss / len(train_loader)
        train_acc = 100 * correct / total

        # Validation
        model.eval()
        val_loss = 0.0
        correct = 0
        total = 0
        
        with torch.no_grad():
            for images, labels in val_loader:
                images, labels = images.to(device), labels.to(device)
                with autocast('cuda'):
                    outputs = model(images)
                    loss = criterion(outputs, labels)
                
                val_loss += loss.item()
                _, predicted = torch.max(outputs.data, 1)
                total += labels.size(0)
                correct += (predicted == labels).sum().item()

        avg_val_loss = val_loss / len(val_loader)
        val_acc = 100 * correct / total

        print(f"Epoch {epoch+1:02d}/{NUM_EPOCHS} | Train Loss: {avg_train_loss:.4f} | Train Acc: {train_acc:.2f}% | Val Loss: {avg_val_loss:.4f} | Val Acc: {val_acc:.2f}%")

        if val_acc > best_val_acc:
            best_val_acc = val_acc
            torch.save(model.state_dict(), os.path.join(WEIGHTS_DIR, 'lesion_classifier_best.pth'))
            print(f" -> Checkpoint saved! New Best Accuracy: {best_val_acc:.2f}%")

    print("\n--- TRAINING COMPLETE ---")
    print(f"Best Validation Accuracy: {best_val_acc:.2f}%")

if __name__ == "__main__":
    train_classifier()