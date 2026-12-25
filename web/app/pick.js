// Match the saved region using 26-connectivity. Bound work on the UI thread.
// If the search budget is exhausted, leave the probe at the clicked voxel.
export function pickFinding(mask, [w, h, d], point, findings) {
  const at = ([x, y, z]) => x + w * (y + h * z),
    start = at(point);
  if (!(mask[start] & 2) || !findings.length) return;
  const targets = new Map(findings.map((f) => [at(f.point), f]));
  const seen = new Set([start]);
  for (const i of seen) {
    if (targets.has(i)) return targets.get(i);
    const x = i % w,
      y = Math.floor(i / w) % h,
      z = Math.floor(i / (w * h));
    for (let k = Math.max(0, z - 1); k <= Math.min(d - 1, z + 1); k++)
      for (let j = Math.max(0, y - 1); j <= Math.min(h - 1, y + 1); j++)
        for (let l = Math.max(0, x - 1); l <= Math.min(w - 1, x + 1); l++) {
          const n = l + w * (j + h * k);
          if (mask[n] & 2) seen.add(n);
        }
    if (seen.size > 100000) return;
  }
}
