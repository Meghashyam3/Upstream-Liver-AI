export function plane(vol, axis, position) {
  const [a, b, c] = [
    [0, 1, 2],
    [0, 2, 1],
    [1, 2, 0],
  ][axis];
  const { dim, spacing } = vol;
  const strides = [1, dim[0], dim[0] * dim[1]];
  const index = (x, y) =>
    x * strides[a] + y * strides[b] + position[c] * strides[c];
  return { a, b, w: dim[a], h: dim[b], sx: spacing[a], sy: spacing[b], index };
}
export function brush(vol, mask, axis, point, radius, bit, paint, first) {
  const { a, b, w, h, sx, sy, index } = plane(vol, axis, point);
  const rx = Math.min(w, Math.floor(radius / sx)),
    ry = Math.min(h, Math.floor(radius / sy));
  const delta = [];
  for (
    let y = Math.max(0, point[b] - ry);
    y <= Math.min(h - 1, point[b] + ry);
    y++
  )
    for (
      let x = Math.max(0, point[a] - rx);
      x <= Math.min(w - 1, point[a] + rx);
      x++
    ) {
      if (((x - point[a]) * sx) ** 2 + ((y - point[b]) * sy) ** 2 > radius ** 2)
        continue;
      const i = index(x, y);
      if (Boolean(mask[i] & bit) !== paint) delta.push(i);
    }
  return { bit, first, delta: Uint32Array.from(delta) };
}
export function invert(mask, changes) {
  for (const edit of changes) for (const i of edit.delta) mask[i] ^= edit.bit;
}
export function packed(strokes) {
  const edits = [];
  for (const bit of [1, 2]) {
    const changed = new Set();
    for (const s of strokes)
      if (s.bit === bit)
        for (const i of s.delta) {
          if (changed.has(i)) changed.delete(i);
          else changed.add(i);
        }
    const runs = [];
    for (const i of Uint32Array.from(changed).sort()) {
      const last = runs.at(-1);
      if (last && last[0] + last[1] === i) last[1]++;
      else runs.push([i, 1]);
    }
    if (runs.length) edits.push({ bit, runs });
  }
  return edits;
}
export async function operation(op, vol, mask, axis, pos, bit, lo, hi, workerUrl = "/portal/edit-worker.js") {
  const { w, h, sx, sy, index } = plane(vol, axis, pos);
  const input = new Uint8Array(w * h),
    ct = new Int16Array(w * h);
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) {
      const i = index(x, y);
      input[y * w + x] = Boolean(mask[i] & bit);
      ct[y * w + x] = vol.ct[i];
    }
  const worker = new Worker(workerUrl);
  try {
    const result = await new Promise((resolve, reject) => {
      worker.onmessage = (e) => resolve(e.data);
      worker.onerror = () =>
        reject(Error("Edit failed. Retry on a smaller slice."));
      worker.postMessage({ op, w, h, sx, sy, input, ct, lo, hi }, [ct.buffer]);
    });
    const delta = [];
    for (let i = 0; i < result.length; i++)
      if (input[i] !== result[i]) delta.push(index(i % w, Math.floor(i / w)));
    return { delta: Uint32Array.from(delta), bit, first: true };
  } finally {
    worker.terminate();
  }
}
