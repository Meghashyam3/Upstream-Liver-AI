import { PDFDocument, StandardFonts, rgb } from "pdf-lib";

function image(vol, mask, z) {
  const [w, h] = vol.dim,
    canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d"),
    frame = ctx.createImageData(w, h);
  for (let i = 0; i < w * h; i++) {
    const j = (z + 1) * w * h - 1 - i,
      gray = Math.max(0, Math.min(255, ((vol.ct[j] + 160) * 255) / 400));
    const color =
      mask[j] & 2 ? [255, 170, 25] : mask[j] & 1 ? [49, 140, 255] : null;
    for (let k = 0; k < 3; k++)
      frame.data[4 * i + k] = color ? gray * 0.55 + color[k] * 0.45 : gray;
    frame.data[4 * i + 3] = 255;
  }
  ctx.putImageData(frame, 0, 0);
  return canvas.toDataURL("image/jpeg", 0.93);
}

export async function report(vol, mask, rev, run) {
  const pdf = await PDFDocument.create();
  const font = await pdf.embedFont(StandardFonts.Helvetica);
  const bold = await pdf.embedFont(StandardFonts.HelveticaBold);
  const ink = rgb(0.08, 0.19, 0.25),
    teal = rgb(0.02, 0.42, 0.39);
  let page, y;
  function start() {
    page = pdf.addPage([595, 842]);
    page.drawText("Upstream   /   Liver CT review", {
      x: 36,
      y: 788,
      size: 21,
      color: teal,
      font: bold,
    });
    page.drawText(
      "CRLM-CT-1072    /    Revision " + rev.number + "    /    " + rev.status,
      { x: 36, y: 763, size: 11, font, color: ink },
    );
    page.drawText(
      "Research only. Model predictions can miss lesions and flag healthy tissue. No clinical use.",
      { x: 36, y: 51, size: 10, font: bold, color: teal },
    );
    page.drawText(
      "Simpson et al. (2023), TCIA, doi:10.7937/QXK2-QG03. CC BY 4.0. Reoriented CT with derived masks.",
      { x: 36, y: 34, size: 9, font, color: ink },
    );
    page.drawText(String(pdf.getPageCount()), { x: 550, y: 34, size: 9, font });
    y = 728;
  }
  function line(text, heading = false) {
    if (y < 85) start();
    page.drawText(text, {
      x: 36,
      y,
      font: heading ? bold : font,
      size: heading ? 13 : 11,
      color: heading ? teal : ink,
    });
    y -= heading ? 23 : 17;
  }
  start();
  const voxel = vol.spacing.reduce((a, b) => a * b) / 1000;
  let liver = 0,
    lesion = 0;
  for (const v of mask) {
    if (v & 1) liver++;
    if (v & 2) lesion++;
  }
  line("Scan and model", true);
  line(
    vol.dim.join(" x ") +
      " voxels   /   " +
      vol.spacing.map((x) => x.toFixed(3)).join(" x ") +
      " mm",
  );
  line(run.model + "   /   " + run.processing_seconds + " seconds");
  line(
    "Liver " +
      (voxel * liver).toFixed(2) +
      " mL    /    Included candidate volume " +
      (voxel * lesion).toFixed(3) +
      " mL",
  );
  line(
    "Blue: liver. Orange: candidates. Dismissed regions are excluded from the overlay.",
  );
  if (rev.metrics) {
    const m = rev.metrics;
    line(
      "Agreement with original AI    /    Dice " +
        m.lesion_dice.toFixed(3) +
        "    /    Change " +
        m.volume_change_ml.toFixed(3) +
        " mL",
    );
    line(
      "Added " +
        m.voxels_added +
        " voxels    /    Removed " +
        m.voxels_removed +
        " voxels    /    Review " +
        m.review_seconds +
        " s",
    );
  }
  for (const f of rev.findings) {
    if (y < 286) start();
    const img = await pdf.embedJpg(image(vol, mask, f.point[2]));
    page.drawImage(img, { x: 36, y: y - 195, width: 185, height: 185 });
    const rows = [
      "C" + f.id + "   /   " + f.decision,
      "Axial " + (f.point[2] + 1) + "    /    Slices " + f.slices.join("-"),
      f.ml.toFixed(3) + " mL    /    " + f.voxels + " voxels",
      f.long_mm.toFixed(2) + " x " + f.short_mm.toFixed(2) + " mm",
      "3D maximum " + f.max3d_mm.toFixed(2) + " mm",
      "Mean " +
        f.mean_hu.toFixed(1) +
        " HU    /    SD " +
        f.sd_hu.toFixed(1) +
        " HU",
    ];
    rows.forEach((s, i) =>
      page.drawText(s, {
        x: 242,
        y: y - 33 - i * 22,
        font: i ? font : bold,
        size: i ? 11 : 14,
        color: i ? ink : teal,
      }),
    );
    y -= 217;
  }
  if (!rev.findings.length) line("No marked candidates in this revision.");
  for (const m of rev.marks || []) {
    const distance = Math.hypot(
      ...m.start.map((v, k) => (v - m.end[k]) * vol.spacing[k]),
    );
    line(
      (m.kind === "Ruler" ? "Ruler" : "ROI radius") +
        "   /   " +
        distance.toFixed(2) +
        " mm",
    );
  }
  if (rev.notes) {
    line("Reviewer notes", true);
    // Browser text rendering preserves Unicode notes without embedding a font.
    const canvas = document.createElement("canvas");
    canvas.width = 1040;
    canvas.height = 36;
    const ctx = canvas.getContext("2d");
    ctx.font = "22px sans-serif";
    async function draw(s) {
      if (y < 85) start();
      ctx.fillStyle = "white";
      ctx.fillRect(0, 0, 1040, 36);
      ctx.fillStyle = "#132e3b";
      ctx.fillText(s, 0, 26);
      page.drawImage(await pdf.embedPng(canvas.toDataURL()), {
        x: 36,
        y: y - 5,
        width: 520,
        height: 18,
      });
      y -= 18;
    }
    for (const row of rev.notes.split("\n")) {
      let s = "";
      for (const c of row) {
        if (ctx.measureText(s + c).width > 1035) {
          await draw(s);
          s = "";
        }
        s += c;
      }
      await draw(s);
    }
  }
  return pdf.save();
}
