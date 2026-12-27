// Same x-fastest grid as the trial CT. Components use 26-neighbour connectivity.
export function components(mask, [w, h, d]) {
  const seen = new Set(),
    result = [],
    slice = w * h;
  for (let i = 0; i < mask.length; i++) {
    if (!(mask[i] & 2) || seen.has(i)) continue;
    const vox = [i];
    seen.add(i);
    for (let n = 0; n < vox.length; n++) {
      const j = vox[n],
        x = j % w,
        y = Math.floor(j / w) % h,
        z = Math.floor(j / slice);
      for (let a = Math.max(0, z - 1); a <= Math.min(d - 1, z + 1); a++)
        for (let b = Math.max(0, y - 1); b <= Math.min(h - 1, y + 1); b++)
          for (let c = Math.max(0, x - 1); c <= Math.min(w - 1, x + 1); c++) {
            const k = c + w * b + slice * a;
            if (mask[k] & 2 && !seen.has(k)) {
              seen.add(k);
              vox.push(k);
              if (seen.size > 1500000)
                throw Error(
                  "Edit too large for this browser demo. Undo the last change.",
                );
            }
          }
    }
    result.push(vox);
  }
  // scipy labels the original x,y,z array with z varying fastest.
  const key = (i) =>
    ((i % w) * h + (Math.floor(i / w) % h)) * d + Math.floor(i / slice);
  return result
    .map((vox) => ({
      vox,
      min: vox.reduce((m, i) => Math.min(m, key(i)), Infinity),
    }))
    .sort((a, b) => a.min - b.min)
    .map((r) => r.vox);
}

export function included(mask, rev, dim) {
  const out = mask.slice();
  if (rev.findings.some((f) => f.decision === "Dismissed")) {
    components(mask, dim).forEach((vox, k) => {
      if (rev.findings[k].decision === "Dismissed")
        for (const i of vox) out[i] &= 1;
    });
  }
  return out;
}

// Farthest axis-midpoint pair for equal-sized voxels. Prune interior points
// by keeping only row endpoints, then bounds on opposite face distances.
function spans(rows, spacing) {
  const pts = [];
  for (const [key, [lo, hi]] of rows) {
    const yz = key.split(",").map(Number);
    for (const x of new Set([lo, hi]))
      pts.push([x, ...yz].map((a, k) => a * spacing[k]));
  }
  const axes = spacing.flatMap((s, k) =>
    [1, -1].map((sign) =>
      spacing.map((_, j) => (j === k ? (sign * s) / 2 : 0)),
    ),
  );
  let best = -1,
    dx = 0,
    dy = 0;
  for (let a = 0; a < pts.length; a++)
    for (let b = 0; b <= a; b++) {
      const u = pts[a],
        v = pts[b],
        x = u[0] - v[0],
        y = u[1] - v[1],
        z = (u[2] || 0) - (v[2] || 0);
      const base = x * x + y * y + z * z;
      if ((Math.sqrt(base) + Math.max(...spacing)) ** 2 <= best) continue;
      for (const l of axes)
        for (const r of axes) {
          const i = x + l[0] - r[0],
            j = y + l[1] - r[1],
            k = z + (l[2] || 0) - (r[2] || 0);
          const dist = i * i + j * j + k * k;
          if (dist > best) {
            best = dist;
            dx = i;
            dy = j;
          }
        }
    }
  const length = Math.sqrt(best);
  let low = Infinity,
    high = -Infinity;
  for (const p of pts)
    for (const a of axes) {
      const proj = ((p[0] + a[0]) * dy - (p[1] + a[1]) * dx) / length;
      low = Math.min(low, proj);
      high = Math.max(high, proj);
    }
  return [length, high - low];
}
export function measure(vox, id, { dim: [w, h], ct, spacing }, original) {
  const rows = new Map(),
    planes = new Map(),
    center = [0, 0, 0];
  let sum = 0,
    squares = 0,
    edited = false;
  for (const i of vox) {
    const x = i % w,
      y = Math.floor(i / w) % h,
      z = Math.floor(i / (w * h));
    center[0] += x;
    center[1] += y;
    center[2] += z;
    sum += ct[i];
    squares += ct[i] ** 2;
    edited ||= !(original[i] & 2);
    const key = y + "," + z,
      range = rows.get(key) || [x, x];
    rows.set(key, [Math.min(range[0], x), Math.max(range[1], x)]);
    planes.set(z, (planes.get(z) || 0) + 1);
  }
  const zs = [...planes.keys()].sort((a, b) => a - b),
    mid = zs.reduce((a, b) => (planes.get(b) > planes.get(a) ? b : a));
  const plane = new Map(
    [...rows]
      .filter(([k]) => k.endsWith("," + mid))
      .map(([k, v]) => [k.split(",")[0], v]),
  );
  const [long_mm, short_mm] = spans(plane, spacing.slice(0, 2));
  const n = vox.length,
    ml = (n * spacing.reduce((a, b) => a * b)) / 1000,
    mean = sum / n;
  return {
    id,
    decision: "Pending",
    point: center.map((a) => Math.round(a / n)),
    slices: [zs[0] + 1, zs.at(-1) + 1],
    voxels: n,
    ml,
    long_mm,
    short_mm,
    max3d_mm: spans(rows, spacing)[0],
    edited,
    diameter: Math.cbrt((6000 * ml) / Math.PI),
    mean_hu: mean,
    sd_hu: Math.sqrt(Math.max(0, squares / n - mean ** 2)),
  };
}

export function agreement(base, mask, vol, rev, seconds) {
  let plus = 0,
    minus = 0,
    both = 0,
    added = 0;
  const reviewed = included(mask, rev, vol.dim);
  for (let i = 0; i < base.length; i++) {
    if (base[i] & 2) {
      if (reviewed[i] & 2) both++;
      else minus++;
    } else if (reviewed[i] & 2) plus++;
  }
  for (const vox of components(reviewed, vol.dim))
    if (!vox.some((i) => base[i] & 2)) added++;
  return {
    review_seconds: seconds,
    lesion_dice: (2 * both) / (2 * both + plus + minus),
    volume_change_ml:
      ((plus - minus) * vol.spacing.reduce((a, b) => a * b)) / 1000,
    voxels_added: plus,
    voxels_removed: minus,
    candidates_added: added,
    candidates_dismissed: rev.findings.filter((f) => f.decision === "Dismissed")
      .length,
  };
}

// Pack the exposed faces of the revised mask in the viewer's surface format.
// Merge contiguous faces along each row to bound memory on the liver.
export function surface(mask, dim) {
  const [w, h] = dim,
    stride = [1, w, w * h],
    parts = [];
  function build(id, indices) {
    const points = [],
      faces = [];
    const bit = id ? 2 : 1;
    function addFace(j, a, sign) {
      const b = (a + 1) % 3,
        c = (a + 2) % 3;
      const x = Math.floor(j / stride[a]) % dim[a],
        y = Math.floor(j / stride[b]) % dim[b];
      const edge = x + sign < 0 || x + sign >= dim[a];
      const visible = (k) =>
        mask[k] & bit && (edge || !(mask[k + sign * stride[a]] & bit));
      if (y && visible(j - stride[b])) return;
      const z = Math.floor(j / stride[c]) % dim[c];
      let end = y + 1;
      while (end < dim[b] && visible(j + (end - y) * stride[b])) end++;
      const n = points.length / 3,
        p = [0, 0, 0];
      p[a] = x + sign * 0.5;
      for (const [u, v] of [
        [y, z],
        [end, z],
        [end, z + 1],
        [y, z + 1],
      ]) {
        p[b] = u - 0.5;
        p[c] = v - 0.5;
        points.push(...p);
      }
      if (sign > 0) faces.push(n, n + 1, n + 2, n, n + 2, n + 3);
      else faces.push(n, n + 2, n + 1, n, n + 3, n + 2);
    }
    function inspect(j) {
      for (let a = 0; a < 3; a++) {
        const x = Math.floor(j / stride[a]) % dim[a];
        if (!x || !(mask[j - stride[a]] & bit)) addFace(j, a, -1);
        if (x === dim[a] - 1 || !(mask[j + stride[a]] & bit)) addFace(j, a, 1);
      }
    }
    if (id) {
      for (const j of indices) inspect(j);
    } else for (let j = 0; j < mask.length; j++) if (mask[j] & 1) inspect(j);
    if (points.length)
      parts.push(
        new Uint32Array([id, points.length / 3, faces.length]),
        new Float32Array(points),
        new Uint32Array(faces),
      );
  }
  build(0);
  components(mask, dim).forEach((v, i) => build(i + 1, v));
  return new Response(new Blob(parts));
}
