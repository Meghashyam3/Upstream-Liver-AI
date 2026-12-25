"""
src/reporting.py — Upstream Clinical AI: Clinical PDF Report Generator

Generates the clinical PDF reports and diagnostic snapshot images that form
the core deliverable of the platform for radiologists.

Two-step process:
    1. generate_snapshots(): Renders matplotlib figures of each suspicious
       CT slice with colour-coded AI overlay masks (liver=blue, lesion=red)
       and saves them as temporary PNG files on disk.

    2. generate_clinical_pdf(): Assembles a multi-page PDF using fpdf2,
       embedding patient metadata, AI diagnostic findings, the radiologist's
       clinical notes, and all snapshot images.

The PDF is formatted to clinical document standards with:
    - Branded header (Upstream Clinical AI)
    - Patient information table
    - AI findings section with colour-coded classification text
    - Primary snapshot (highest-confidence slice)
    - Full lesion slice gallery (subsequent pages)
    - Disclaimer footer on every page
"""

# ── Standard library ──────────────────────────────────────────────────────────
import os
from datetime import datetime
from typing import List, Optional, Tuple

# ── Third-party ───────────────────────────────────────────────────────────────
import matplotlib
import matplotlib.colors as mcolors
import matplotlib.pyplot as plt
import numpy as np
from fpdf import FPDF

matplotlib.use("Agg")


# ── Snapshot Generation ───────────────────────────────────────────────────────

def generate_snapshots(
    volume_hu: np.ndarray,
    liver_mask: np.ndarray,
    lesion_mask: np.ndarray,
    suspicious_slices: List[int],
    scan_id: int,
    temp_dir: str,
) -> List[Tuple[int, str]]:
    """Render diagnostic overlay images for each suspicious CT slice.

    Creates a side-by-side matplotlib figure for each suspicious slice showing:
        - Left panel: The raw (normalized) CT slice in grayscale.
        - Right panel: The same CT slice with the liver mask (blue, 30% opacity)
          and lesion mask (red, 80% opacity) overlaid.

    The most lesion-dense slice (highest total lesion pixel area) is placed
    first in the returned list, making it the primary/featured snapshot in
    the PDF report.

    Args:
        volume_hu: 3D float32 array of shape (N, H, W) — windowed CT volume.
        liver_mask: 3D binary float32 array of shape (N, H, W) — liver masks.
        lesion_mask: 3D binary float32 array of shape (N, H, W) — lesion masks.
        suspicious_slices: List of slice indices (into the first axis of
            volume_hu) that were flagged by the AI pipeline.
        scan_id: The database primary key of the scan, used to generate
            unique filenames for the temporary PNG files.
        temp_dir: Absolute path to the directory where PNG files are saved.
            The caller is responsible for cleaning up these files after use.

    Returns:
        A list of (slice_index, absolute_png_path) tuples, with the
        most-suspicious slice first. Returns an empty list if no suspicious
        slices are provided.
    """
    # Determine the primary (most suspicious) slice to feature first
    if suspicious_slices:
        lesion_areas = lesion_mask[suspicious_slices].sum(axis=(1, 2))
        best_slice = suspicious_slices[int(lesion_areas.argmax())]
    elif liver_mask.sum() > 0:
        liver_areas = liver_mask.sum(axis=(1, 2))
        best_slice = int(liver_areas.argmax())
    else:
        return []

    # Build the reusable figure and axes once, then update data per slice
    fig, axes = plt.subplots(1, 2, figsize=(10, 5))
    fig.patch.set_facecolor("black")
    for ax in axes:
        ax.axis("off")

    cmap_liver = mcolors.ListedColormap(["none", "#3498db"])
    cmap_lesion = mcolors.ListedColormap(["none", "#e74c3c"])

    im_ct_raw = axes[0].imshow(np.zeros((256, 256)), cmap="gray", vmin=0, vmax=1)
    axes[0].set_title("Original CT Slice", color="white")

    im_ct_overlay = axes[1].imshow(np.zeros((256, 256)), cmap="gray", vmin=0, vmax=1)
    im_liver = axes[1].imshow(np.zeros((256, 256)), alpha=0.3, cmap=cmap_liver, vmin=0, vmax=1)
    im_lesion = axes[1].imshow(np.zeros((256, 256)), alpha=0.8, cmap=cmap_lesion, vmin=0, vmax=1)
    axes[1].set_title("AI Diagnostics Mask", color="white")
    plt.tight_layout()

    # Order: best slice first, remaining suspicious slices after
    slices_to_render = [best_slice] + [
        idx for idx in suspicious_slices if idx != best_slice
    ]

    snapshot_paths: List[Tuple[int, str]] = []
    for slice_idx in slices_to_render:
        ct_slice = volume_hu[slice_idx]
        liver_slice = liver_mask[slice_idx]
        lesion_slice = lesion_mask[slice_idx]

        # Normalize CT slice to [0, 1] for display
        s_min, s_max = ct_slice.min(), ct_slice.max()
        normalized = (
            (ct_slice - s_min) / (s_max - s_min) if s_max > s_min
            else np.zeros_like(ct_slice)
        )

        im_ct_raw.set_data(normalized)
        im_ct_overlay.set_data(normalized)
        im_liver.set_data(liver_slice)
        im_lesion.set_data(lesion_slice)

        png_path = os.path.join(temp_dir, f"snapshot_{scan_id}_{slice_idx}.png")
        plt.savefig(png_path, facecolor=fig.get_facecolor(), bbox_inches="tight")
        snapshot_paths.append((slice_idx, png_path))

    plt.close(fig)
    return snapshot_paths


# ── PDF Report Class ──────────────────────────────────────────────────────────

class ClinicalReportPDF(FPDF):
    """Custom FPDF subclass defining the branded header and disclaimer footer.

    Applied automatically to every page of the generated clinical report.

    Header layout:
        - "UPSTREAM CLINICAL AI" in bold (dark slate blue)
        - "Automated Oncology Diagnostics Report" in italic (grey)

    Footer layout:
        - Page number (centred)
        - AI disclaimer text (centred, italic)
    """

    def header(self) -> None:
        """Render the Upstream Clinical AI branded header on each page."""
        self.set_font("Helvetica", "B", 15)
        self.set_text_color(44, 62, 80)
        self.cell(0, 10, "UPSTREAM CLINICAL AI", ln=True, align="L")
        self.set_font("Helvetica", "I", 10)
        self.set_text_color(127, 140, 141)
        self.cell(0, 5, "Automated Oncology Diagnostics Report", ln=True, align="L")
        self.ln(10)

    def footer(self) -> None:
        """Render the page number and AI disclaimer footer on each page."""
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(127, 140, 141)
        self.cell(0, 10, f"Page {self.page_no()}", align="C")
        self.set_y(-20)
        self.cell(
            0,
            10,
            "Disclaimer: AI-generated findings require radiologist confirmation before clinical action.",
            align="C",
        )


# ── PDF Assembly ──────────────────────────────────────────────────────────────

def generate_clinical_pdf(
    patient_id: str,
    patient_name: str,
    scan_id: int,
    classification: str,
    confidence: float | None,
    liver_slices: int,
    lesion_slices: int,
    snapshot_paths: List[Tuple[int, str]],
    output_pdf_path: str,
    clinical_notes: Optional[str] = "",
) -> str:
    """Assemble and save the complete multi-page clinical PDF report.

    Page 1 contains patient information, the radiologist's clinical notes,
    AI diagnostic findings, and the primary (most suspicious) CT snapshot.
    Additional pages contain the full lesion slice gallery, one image per
    section, with automatic page breaks.

    Args:
        patient_id: The patient's hospital code/MRN for the report header.
        patient_name: The patient's full name for the report header.
        scan_id: The database primary key of the scan record.
        classification: AI classification string (e.g., "Findings suspicious...").
        confidence: Highest classifier confidence score as a percentage (0–100).
        liver_slices: Total number of slices where liver was detected.
        lesion_slices: Total number of slices where lesions were confirmed.
        snapshot_paths: Ordered list of (slice_index, absolute_png_path) tuples
            as returned by generate_snapshots(). The first entry becomes the
            primary featured image; the rest populate the gallery.
        output_pdf_path: Absolute path where the generated PDF should be saved.
        clinical_notes: Free-text radiologist notes to embed in the report.
            Omitted from the PDF if empty or None.

    Returns:
        The absolute path to the saved PDF file (same as output_pdf_path).
    """
    pdf = ClinicalReportPDF()
    pdf.add_page()

    # ── Patient Information Section ───────────────────────────────────────────
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(44, 62, 80)
    pdf.cell(0, 10, "Patient Information", ln=True)

    pdf.set_font("Helvetica", "", 10)
    pdf.cell(80, 8, f"Patient Name: {patient_name}", ln=False)
    pdf.cell(50, 8, f"Patient ID: {patient_id}", ln=True)
    pdf.cell(80, 8, f"Scan Database ID: {scan_id}", ln=False)
    pdf.cell(50, 8, f"Date of Report: {datetime.now().strftime('%Y-%m-%d %H:%M')}", ln=True)
    pdf.ln(5)

    # ── Radiologist Clinical Notes Section ────────────────────────────────────
    if clinical_notes:
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(44, 62, 80)
        pdf.cell(0, 10, "Radiologist Clinical Notes", ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(0, 0, 0)
        pdf.multi_cell(0, 5, clinical_notes)
        pdf.ln(5)

    # ── AI Diagnostic Findings Section ───────────────────────────────────────
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(44, 62, 80)
    pdf.cell(0, 10, "AI Diagnostic Findings", ln=True)

    pdf.set_font("Helvetica", "", 10)
    is_positive = "malignancy" in classification.lower() or lesion_slices > 0
    if liver_slices == 0:
        pdf.set_text_color(110, 90, 40)
    elif is_positive:
        pdf.set_text_color(192, 57, 43)
    else:
        pdf.set_text_color(39, 174, 96)

    pdf.cell(0, 8, f"Classification: {classification}", ln=True)
    if lesion_slices and confidence is not None:
        pdf.cell(0, 8, f"Highest lesion classifier score (uncalibrated): {confidence}%", ln=True)

    pdf.set_text_color(0, 0, 0)
    pdf.cell(0, 8, f"Total Liver Slices Analyzed: {liver_slices}", ln=True)
    pdf.cell(0, 8, f"Slices with Suspicious Lesions: {lesion_slices}", ln=True)
    pdf.ln(10)

    # ── Primary Clinical Snapshot ─────────────────────────────────────────────
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(44, 62, 80)
    pdf.cell(0, 10, "Primary Clinical Snapshot (Most Suspicious Area)", ln=True)

    if snapshot_paths:
        best_idx, best_path = snapshot_paths[0]
        pdf.set_font("Helvetica", "I", 10)
        pdf.cell(0, 5, f"Slice #{best_idx}", ln=True)
        pdf.image(best_path, x=15, w=180)
        pdf.ln(5)
    else:
        pdf.set_font("Helvetica", "I", 10)
        pdf.cell(0, 10, "(No visual snapshot available)", ln=True)

    # ── Full Lesion Slice Gallery (additional pages) ──────────────────────────
    if len(snapshot_paths) > 1:
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(44, 62, 80)
        pdf.cell(0, 10, "Complete Lesion Slice Gallery", ln=True)
        pdf.ln(5)

        for slice_idx, png_path in snapshot_paths[1:]:
            if pdf.get_y() > 200:
                pdf.add_page()
            pdf.set_font("Helvetica", "B", 10)
            pdf.cell(0, 10, f"Slice #{slice_idx}", ln=True)
            pdf.image(png_path, x=15, w=180)
            pdf.ln(5)

    pdf.output(output_pdf_path)
    return output_pdf_path
