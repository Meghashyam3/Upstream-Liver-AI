import { gzipSync, unzipSync, Zip, ZipDeflate, strToU8 } from "fflate";
import { included } from "./regions";
import { report } from "./pdf";

function nifti(vol, mask, bit, digest) {
  const raw = new Uint8Array(mask.length + 352),
    view = new DataView(raw.buffer);
  const short = (p, x) => view.setInt16(p, x, true),
    float = (p, x) => view.setFloat32(p, x, true);
  view.setInt32(0, 348, true);
  [3, ...vol.dim, 1, 1, 1, 1].forEach((n, i) => short(40 + 2 * i, n));
  short(70, 2);
  short(72, 8);
  [1, ...vol.spacing, 1, 1, 1, 1].forEach((n, i) => float(76 + i * 4, n));
  float(108, 352);
  float(112, 1);
  raw[123] = 2;
  raw.set(strToU8("SHA256 " + digest), 148);
  short(254, 1);
  vol.spacing.forEach((n, i) => float(280 + i * 20, n));
  raw.set([110, 43, 49, 0], 344);
  for (let i = 0; i < mask.length; i++)
    raw[352 + i] = Number(Boolean(mask[i] & bit));
  return gzipSync(raw, { level: 1 });
}

function csv(rows) {
  const keys = Object.keys(rows[0]);
  return (
    [
      keys.join(","),
      ...rows.map((r) => keys.map((k) => JSON.stringify(r[k] ?? "")).join(",")),
    ].join("\r\n") + "\r\n"
  );
}
const pause = () => new Promise((resolve) => setTimeout(resolve, 0));

// These are pixel-free headers produced from the bundled grid by the
// workspace's highdicom exporter. Keep the frame table and references intact.
async function dicom(add, demo, rev, vol, mask, digest) {
  const response = await fetch(demo.root + "crlm-1072/headers.zip");
  if (!response.ok) throw Error("DICOM templates unavailable. Please retry.");
  const headers = unzipSync(new Uint8Array(await response.arrayBuffer()));
  const folder = rev.number ? "1/" : "0/",
    ids = new Map();
  const plane = vol.dim[0] * vol.dim[1];
  function file(name, bytes) {
    const head = headers[folder + name],
      data = new Uint8Array(head.length + bytes);
    data.set(head);
    // Fixed-width substitutions preserve all explicit VR lengths.
    let s = "";
    for (let i = 0; i < head.length; i += 8192)
      s += String.fromCharCode(...head.subarray(i, i + 8192));
    for (const hit of s.matchAll(
      /1\.2\.826\.0\.1\.3680043\.8\.498\.\d{30,38}/g,
    )) {
      const uid = hit[0];
      if (!ids.has(uid)) {
        const random = crypto.getRandomValues(new Uint8Array(uid.length - 26));
        ids.set(
          uid,
          "1.2.826.0.1.3680043.8.498." +
            Array.from(random, (v, i) => (i ? v % 10 : 1 + (v % 9))).join(""),
        );
      }
      data.set(strToU8(ids.get(uid)), hit.index);
    }
    return { data, start: head.length };
  }
  for (let z = 0; z < vol.dim[2]; z++) {
    const name = "CT/" + String(z).padStart(4, "0") + ".dcm";
    const { data, start } = file(name, plane * 2);
    data.set(
      new Uint8Array(
        vol.ct.buffer,
        vol.ct.byteOffset + z * plane * 2,
        plane * 2,
      ),
      start,
    );
    add(name, data);
    if (z % 8 === 0) await pause();
  }
  const order = JSON.parse(
    new TextDecoder().decode(headers[folder + "order.json"]),
  );
  const { data, start } = file("SEG.dcm", (plane * order.length) / 8);
  order.forEach(([bit, z], frame) => {
    const offset = start + (frame * plane) / 8;
    for (let j = 0; j < plane; j++)
      if (mask[z * plane + j] & bit) data[offset + (j >> 3)] |= 1 << (j % 8);
  });
  if (!mask.includes(3)) {
    const tag = new TextDecoder("latin1")
      .decode(data.subarray(0, start))
      .indexOf("\x62\x00\x13\x00CS\x04\x00YES ");
    if (tag >= 0) data.set(strToU8("NO  "), tag + 8);
  }
  add("SEG.dcm", data);
  add("manifest.sha256", digest);
}

export async function download(kind, demo, rev, vol, mask, job) {
  const prefix = "CRLM-CT-1072_rev" + rev.number + "_";
  const subject = "CRLM-CT-1072",
    study = 1072,
    revision = rev.number;
  const digest = job.manifest,
    manifest = JSON.stringify(demo.manifest);
  const { patch, draft, ...saved } = rev;
  const meta = { subject, study, revision };
  const json = JSON.stringify(
    { ...meta, ...saved, manifest_sha256: digest, research_only: true },
    null,
    2,
  );
  const exportMask = included(mask, rev, vol.dim);
  const agreement = () => csv([{ ...meta, ...rev.metrics }]);
  const candidates = () => {
    const rows = rev.findings
      .filter((f) => f.decision !== "Dismissed")
      .map((f) => ({
        ...meta,
        manifest_sha256: digest,
        id: f.id,
        decision: f.decision,
        slices: f.slices.join("-"),
        long_mm: f.long_mm,
        short_mm: f.short_mm,
        max3d_mm: f.max3d_mm,
        ml: f.ml,
        diameter: f.diameter,
        mean_hu: f.mean_hu,
        sd_hu: f.sd_hu,
        voxels: f.voxels,
      }));
    return rows.length
      ? csv(rows)
      : "subject,study,revision,manifest_sha256,id,decision,slices,long_mm,short_mm,max3d_mm,ml,diameter,mean_hu,sd_hu,voxels\r\n";
  };
  const files = {
    report: ["report.pdf", () => report(vol, exportMask, rev, demo.manifest)],
    csv: ["candidates.csv", candidates],
    json: ["review.json", () => json],
    agreement: ["agreement.csv", agreement],
    manifest: ["manifest.json", () => manifest],
    liver: ["liver.nii.gz", () => nifti(vol, exportMask, 1, digest)],
    lesion: ["lesion.nii.gz", () => nifti(vol, exportMask, 2, digest)],
  };
  let name, blob;
  if (kind === "bundle" || kind === "dicom") {
    name = kind + ".zip";
    const parts = [];
    const archive = new Zip((err, chunk) => {
      if (err) throw err;
      parts.push(chunk);
    });
    const add = (path, content) => {
      const stream = new ZipDeflate(path, { level: 1 });
      archive.add(stream);
      stream.push(
        typeof content === "string" ? strToU8(content) : content,
        true,
      );
    };
    if (kind === "bundle")
      for (const [key, [path, make]] of Object.entries(files)) {
        if (key !== "agreement" || rev.metrics) add(path, await make());
      }
    add(
      "CREDITS.txt",
      "CRLM-CT-1072. Simpson et al. (2023), TCIA. https://doi.org/10.7937/QXK2-QG03\nCC BY 4.0 https://creativecommons.org/licenses/by/4.0/\nReoriented CT, generated overlays and derived research segmentation. Not for clinical use.",
    );
    await dicom(
      (path, data) => add((kind === "bundle" ? "dicom/" : "") + path, data),
      demo,
      rev,
      vol,
      exportMask,
      digest,
    );
    archive.end();
    blob = new Blob(parts, { type: "application/zip" });
  } else {
    const [path, make] = files[kind];
    name = path;
    blob = new Blob([await make()]);
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = prefix + name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}
