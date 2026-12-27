import { gzipSync, gunzipSync } from "fflate";
import { components, measure, agreement, surface } from "./regions";
import manifest from "../../public/crlm-1072/manifest.json";

const key = "upstream.trial.1072.v1";
let base,
  revisions = [],
  backup = null;

function flags(mask, volume) {
  const [w, h] = volume.dim,
    section = w * h;
  let liver = 0,
    lesion = 0,
    boundary = false;
  for (let i = 0; i < mask.length; i++) {
    if (mask[i] & 2) lesion++;
    if (!(mask[i] & 1)) continue;
    liver++;
    const j = i % section;
    boundary ||=
      i < section ||
      i >= mask.length - section ||
      j % w === 0 ||
      j % w === w - 1 ||
      j < w ||
      j >= section - w;
  }
  const messages = [],
    ml = (liver * volume.spacing.reduce((a, b) => a * b)) / 1000;
  if (!liver) messages.push("Empty liver mask.");
  else if (ml < 500 || ml > 3500)
    messages.push(
      "Liver mask " +
        Math.round(ml) +
        " mL outside the configured research range (500-3500 mL).",
    );
  if (boundary)
    messages.push("Liver mask touches the scan boundary. Check coverage.");
  if (lesion > 0.4 * liver)
    messages.push("Candidate mask exceeds 40% of liver volume.");
  return messages;
}

function store(list, draft) {
  try {
    sessionStorage.setItem(key, JSON.stringify({ list, draft }));
    revisions = list;
    backup = draft;
  } catch {
    throw Error(
      "Cannot save in this tab. Check browser storage or export a saved revision before resetting.",
    );
  }
}
function pack(mask) {
  const delta = new Uint8Array(mask.length);
  for (let i = 0; i < mask.length; i++) delta[i] = base[i] ^ mask[i];
  const bytes = gzipSync(delta, { level: 1 });
  let text = "";
  for (let i = 0; i < bytes.length; i += 16384)
    text += String.fromCharCode(...bytes.subarray(i, i + 16384));
  return btoa(text);
}
function restore(r) {
  const result = base.slice();
  if (r.patch) {
    const delta = gunzipSync(
      Uint8Array.from(atob(r.patch), (c) => c.charCodeAt(0)),
    );
    if (delta.length !== result.length) throw Error("Invalid saved mask");
    for (let i = 0; i < result.length; i++) result[i] ^= delta[i];
  }
  return result;
}
function history() {
  return revisions.map((r, i) => ({ ...r, draft: i === 0 ? backup : null }));
}
export const review = {
  init(mask, findings, volume) {
    base = mask;
    let saved;
    try {
      saved = JSON.parse(sessionStorage.getItem(key));
    } catch {}
    revisions = saved?.list || [
      {
        number: 0,
        status: "Draft",
        notes: "",
        findings,
        marks: [],
        flags: flags(mask, volume),
      },
    ];
    backup = saved?.draft || null;
    return history();
  },
  manifest,
  restore,
  persist(values) {
    store(revisions, values);
  },
  reset() {
    if (!confirm("Clear this tab’s demo reviews, notes and edits?")) return;
    sessionStorage.removeItem(key);
    location.reload();
  },
  save(rev, vol, mask, edited, decisions, notes, marks, finalize, seconds) {
    const findings = edited
      ? components(mask, vol.dim).map((vox, i) =>
          measure(vox, i + 1, vol, base),
        )
      : rev.findings.map((f) => ({ ...f, decision: decisions[f.id] }));
    const next = {
      number: rev.number + 1,
      status: finalize ? "Finalized" : "Draft",
      flags: edited ? flags(mask, vol) : rev.flags,
      created: new Date().toISOString(),
      notes,
      marks,
      findings,
      patch: edited ? pack(mask) : rev.patch,
    };
    next.metrics = agreement(
      base,
      mask,
      vol,
      next,
      (rev.metrics?.review_seconds || 0) + seconds,
    );
    store([next, ...revisions], null);
    return history();
  },
  revisedSurface(revision, signal) {
    if (signal.aborted) throw signal.reason;
    return surface(restore(revision), [512, 512, 240]);
  },
  async download(...args) {
    const { download } = await import("./exports");
    return download(...args);
  },
};
