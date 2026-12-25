"""
src/models/unet.py — Upstream Clinical AI: U-Net Model Architectures

Defines two segmentation architectures used across the two-stage inference pipeline:

    UNet (original):
        Vanilla encoder-decoder with skip connections. Kept for reference and
        backward compatibility. No longer used in training.

    AttentionUNet (Phase 1 upgrade):
        Identical encoder-decoder structure but with an AttentionBlock inserted
        at every skip connection. The attention gate learns spatial attention maps
        that suppress irrelevant regions (kidneys, spleen, abdominal wall) before
        they reach the decoder — leading to significantly cleaner liver and lesion
        segmentation boundaries.

Architecture notes:
    - Both models accept grayscale CT slices: (B, 1, H, W)
    - Both models output raw logits: (B, 1, H, W). Apply torch.sigmoid() during
      inference to obtain probability maps.
    - Default feature map sizes: [64, 128, 256, 512]
    - Bottleneck channels: 1024 (512 * 2)
"""

import torch
import torch.nn as nn
import torch.nn.functional as F


# ── Shared Building Block ─────────────────────────────────────────────────────

class DoubleConv(nn.Module):
    """Two sequential Conv2d → BatchNorm → ReLU blocks.

    The fundamental building block for both the encoder and decoder paths
    in the U-Net architecture.

    Args:
        in_channels:  Number of input feature channels.
        out_channels: Number of output feature channels.
    """

    def __init__(self, in_channels: int, out_channels: int) -> None:
        super().__init__()
        self.double_conv = nn.Sequential(
            nn.Conv2d(in_channels, out_channels, kernel_size=3, padding=1, bias=False),
            nn.BatchNorm2d(out_channels),
            nn.ReLU(inplace=True),
            nn.Conv2d(out_channels, out_channels, kernel_size=3, padding=1, bias=False),
            nn.BatchNorm2d(out_channels),
            nn.ReLU(inplace=True),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.double_conv(x)


# ── Original U-Net (kept for reference) ──────────────────────────────────────

class UNet(nn.Module):
    """Original vanilla U-Net with plain skip connections.

    Kept for backward compatibility only. New training uses AttentionUNet.

    Args:
        in_channels:  Number of input channels. Default 1 (grayscale CT).
        out_channels: Number of output channels. Default 1 (binary mask logits).
        features:     Feature map sizes at each encoder level.
    """

    def __init__(
        self,
        in_channels: int = 1,
        out_channels: int = 1,
        features: list = [64, 128, 256, 512],
    ) -> None:
        super().__init__()
        self.downs = nn.ModuleList()
        self.ups = nn.ModuleList()
        self.pool = nn.MaxPool2d(kernel_size=2, stride=2)

        # Encoder
        for feature in features:
            self.downs.append(DoubleConv(in_channels, feature))
            in_channels = feature

        # Decoder
        for feature in reversed(features):
            self.ups.append(nn.ConvTranspose2d(feature * 2, feature, kernel_size=2, stride=2))
            self.ups.append(DoubleConv(feature * 2, feature))

        self.bottleneck = DoubleConv(features[-1], features[-1] * 2)
        self.final_conv = nn.Conv2d(features[0], out_channels, kernel_size=1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        skip_connections = []

        for down in self.downs:
            x = down(x)
            skip_connections.append(x)
            x = self.pool(x)

        x = self.bottleneck(x)
        skip_connections = skip_connections[::-1]

        for idx in range(0, len(self.ups), 2):
            x = self.ups[idx](x)
            skip = skip_connections[idx // 2]
            if x.shape != skip.shape:
                x = F.interpolate(x, size=skip.shape[2:], mode="bilinear", align_corners=True)
            x = torch.cat((skip, x), dim=1)
            x = self.ups[idx + 1](x)

        return self.final_conv(x)


# ── Attention Gate ────────────────────────────────────────────────────────────

class AttentionBlock(nn.Module):
    """Soft spatial attention gate for U-Net skip connections.

    Given the gating signal `g` (from the decoder's upsampled feature map) and
    the skip connection features `x` (from the encoder), computes a spatial
    attention coefficient map alpha ∈ [0, 1] for every spatial location.

    The skip features are then element-wise multiplied by alpha, suppressing
    activations in irrelevant regions (e.g., spleen, kidneys) before they are
    concatenated into the decoder — focusing the model on the liver/lesion.

    Reference:
        Oktay et al. (2018). "Attention U-Net: Learning Where to Look for
        the Pancreas." arXiv:1804.03999.

    Args:
        F_g:   Number of channels in the gating signal (from decoder).
        F_l:   Number of channels in the skip connection (from encoder).
        F_int: Number of intermediate channels for the attention computation.
               Typically F_l // 2.
    """

    def __init__(self, F_g: int, F_l: int, F_int: int) -> None:
        super().__init__()
        # 1×1 conv on gating signal to project to F_int channels
        self.W_g = nn.Sequential(
            nn.Conv2d(F_g, F_int, kernel_size=1, stride=1, padding=0, bias=True),
            nn.BatchNorm2d(F_int),
        )
        # 1×1 conv on skip features to project to F_int channels
        self.W_x = nn.Sequential(
            nn.Conv2d(F_l, F_int, kernel_size=1, stride=1, padding=0, bias=True),
            nn.BatchNorm2d(F_int),
        )
        # 1×1 conv to collapse F_int → 1 channel → sigmoid → attention map
        self.psi = nn.Sequential(
            nn.Conv2d(F_int, 1, kernel_size=1, stride=1, padding=0, bias=True),
            nn.BatchNorm2d(1),
            nn.Sigmoid(),
        )
        self.relu = nn.ReLU(inplace=True)

    def forward(self, g: torch.Tensor, x: torch.Tensor) -> torch.Tensor:
        """Compute attention-gated skip features.

        Args:
            g: Gating signal from decoder. Shape (B, F_g, H', W').
            x: Skip connection from encoder. Shape (B, F_l, H, W).

        Returns:
            Attention-weighted skip features of shape (B, F_l, H, W).
        """
        g1 = self.W_g(g)
        x1 = self.W_x(x)

        # Align spatial dimensions: g1 may be smaller than x1 due to strided pooling
        if g1.shape[2:] != x1.shape[2:]:
            g1 = F.interpolate(g1, size=x1.shape[2:], mode="bilinear", align_corners=True)

        # Combine, activate, project to attention map
        alpha = self.psi(self.relu(g1 + x1))  # (B, 1, H, W)

        # Broadcast alpha over all F_l channels of the skip connection
        return x * alpha


# ── Attention U-Net ───────────────────────────────────────────────────────────

class AttentionUNet(nn.Module):
    """Attention U-Net for liver and lesion segmentation.

    Identical encoder-decoder structure to UNet, but with an AttentionBlock
    at every skip connection. This causes the model to automatically learn
    which spatial regions to focus on at each decoder resolution level —
    significantly improving boundary accuracy for small lesions.

    Used for:
        Stage 1 — Liver organ segmentation (replaces UNet in train.py)
        Stage 2 — Lesion detection within liver ROI (replaces UNet in train_stage2.py)

    Args:
        in_channels:  Number of input channels. Default 1 (grayscale CT).
        out_channels: Number of output channels. Default 1 (binary mask logits).
        features:     Feature map sizes at each encoder level.
                      Default [64, 128, 256, 512] gives a 1024-channel bottleneck.
    """

    def __init__(
        self,
        in_channels: int = 1,
        out_channels: int = 1,
        features: list = [64, 128, 256, 512],
    ) -> None:
        super().__init__()
        self.pool = nn.MaxPool2d(kernel_size=2, stride=2)

        # ── Encoder ──────────────────────────────────────────────────────────
        self.downs = nn.ModuleList()
        for feature in features:
            self.downs.append(DoubleConv(in_channels, feature))
            in_channels = feature

        # ── Bottleneck ───────────────────────────────────────────────────────
        self.bottleneck = DoubleConv(features[-1], features[-1] * 2)

        # ── Decoder with Attention Gates ─────────────────────────────────────
        self.up_convs = nn.ModuleList()      # Transposed conv for upsampling
        self.attention_blocks = nn.ModuleList()  # One attention gate per skip
        self.double_convs = nn.ModuleList()  # DoubleConv after concatenation

        for feature in reversed(features):
            # Upsampling: reduce channels from 2*feature → feature
            self.up_convs.append(
                nn.ConvTranspose2d(feature * 2, feature, kernel_size=2, stride=2)
            )
            # Attention gate:
            #   g (from decoder)  = feature channels
            #   x (from encoder)  = feature channels
            #   F_int             = feature // 2  (standard choice)
            self.attention_blocks.append(
                AttentionBlock(F_g=feature, F_l=feature, F_int=feature // 2)
            )
            # After concatenation: feature (attended skip) + feature (decoder) = feature*2
            self.double_convs.append(DoubleConv(feature * 2, feature))

        # ── Output ───────────────────────────────────────────────────────────
        self.final_conv = nn.Conv2d(features[0], out_channels, kernel_size=1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """Forward pass through the Attention U-Net.

        Args:
            x: Input tensor of shape (B, in_channels, H, W).

        Returns:
            Raw logit map of shape (B, out_channels, H, W).
            Apply torch.sigmoid() to obtain probability predictions.
        """
        # ── Encoder pass — collect skip connections ───────────────────────────
        skip_connections = []
        for down in self.downs:
            x = down(x)
            skip_connections.append(x)
            x = self.pool(x)

        # ── Bottleneck ───────────────────────────────────────────────────────
        x = self.bottleneck(x)

        # ── Decoder pass — apply attention + concatenate ──────────────────────
        skip_connections = skip_connections[::-1]  # Reverse: deepest first

        for idx, (up_conv, attn, dconv) in enumerate(
            zip(self.up_convs, self.attention_blocks, self.double_convs)
        ):
            # 1. Upsample the decoder feature map
            x = up_conv(x)

            skip = skip_connections[idx]

            # 2. Ensure spatial alignment (handles odd input dimensions)
            if x.shape[2:] != skip.shape[2:]:
                x = F.interpolate(x, size=skip.shape[2:], mode="bilinear", align_corners=True)

            # 3. Apply attention gate: suppress irrelevant skip features
            attended_skip = attn(g=x, x=skip)

            # 4. Concatenate attended skip with decoder features → double conv
            x = torch.cat([attended_skip, x], dim=1)
            x = dconv(x)

        return self.final_conv(x)