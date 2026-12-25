import torch
import torch.nn as nn

class LesionClassifier(nn.Module):
    def __init__(self):
        super(LesionClassifier, self).__init__()
        
        # Input: 1 channel (grayscale), 128x128
        self.features = nn.Sequential(
            nn.Conv2d(1, 16, kernel_size=3, padding=1),
            nn.BatchNorm2d(16),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2, 2), # Output: 16 x 64 x 64
            
            nn.Conv2d(16, 32, kernel_size=3, padding=1),
            nn.BatchNorm2d(32),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2, 2), # Output: 32 x 32 x 32
            
            nn.Conv2d(32, 64, kernel_size=3, padding=1),
            nn.BatchNorm2d(64),
            nn.ReLU(inplace=True),
            nn.AdaptiveAvgPool2d((1, 1)) # Output: 64 x 1 x 1
        )
        
        self.classifier = nn.Sequential(
            nn.Dropout(0.5),
            nn.Linear(64, 32),
            nn.ReLU(inplace=True),
            nn.Linear(32, 2) # 2 Classes: False Positive (0), True Lesion (1)
        )

    def forward(self, x):
        x = self.features(x)
        x = torch.flatten(x, 1)
        x = self.classifier(x)
        return x

if __name__ == "__main__":
    print("--- DIAGNOSTIC TEST: LESION CLASSIFIER ---")
    model = LesionClassifier()
    # Mock tensor matching our 128x128 input specification
    dummy_input = torch.randn(1, 1, 128, 128)
    output = model(dummy_input)
    
    print(f"Input Shape:  {dummy_input.shape}")
    print(f"Output Shape: {output.shape}")
    print(f"Raw Logits:   {output.detach().numpy()}")
    print("SUCCESS: Classifier architecture is valid.")