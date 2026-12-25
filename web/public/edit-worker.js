// All edits are restricted to the selected plane and layer.
function connected(input, w, h, holes) {
  const seen = new Uint8Array(input.length),
    queue = new Int32Array(input.length);
  const output = holes ? input.slice() : new Uint8Array(input.length);
  let largest = 0;
  for (let i = 0; i < input.length; i++) {
    if (seen[i] || Boolean(input[i]) === holes) continue;
    let head = 0,
      tail = 1,
      edge = false;
    queue[0] = i;
    seen[i] = 1;
    while (head < tail) {
      const p = queue[head++],
        x = p % w,
        y = Math.floor(p / w);
      if (!x || !y || x === w - 1 || y === h - 1) edge = true;
      for (const j of [x ? p - 1 : -1, x < w - 1 ? p + 1 : -1, p - w, p + w]) {
        if (
          j < 0 ||
          j >= input.length ||
          seen[j] ||
          Boolean(input[j]) === holes
        )
          continue;
        seen[j] = 1;
        queue[tail++] = j;
      }
    }
    if (holes ? !edge : tail > largest) {
      if (!holes) {
        output.fill(0);
        largest = tail;
      }
      for (let k = 0; k < tail; k++) output[queue[k]] = 1;
    }
  }
  return output;
}
function smooth(input, w, h, sx, sy) {
  // Separable Gaussian, sigma 1 mm, truncated at 3 mm.
  for (const [stride, span, step] of [
    [1, w, sx],
    [w, h, sy],
  ]) {
    const n = Math.max(1, Math.min(48, Math.ceil(3 / step)));
    const weights = Array.from({ length: 2 * n + 1 }, (_, j) =>
      Math.exp(-0.5 * ((j - n) * step) ** 2),
    );
    const out = new Float32Array(input.length);
    for (let i = 0; i < input.length; i++) {
      const pos = Math.floor(i / stride) % span;
      let sum = 0,
        den = 0;
      for (let k = Math.max(-n, -pos); k <= Math.min(n, span - 1 - pos); k++) {
        sum += input[i + k * stride] * weights[k + n];
        den += weights[k + n];
      }
      out[i] = sum / den;
    }
    input = out;
  }
  return Uint8Array.from(input, (v) => v >= 0.5);
}
self.onmessage = ({ data: { op, input, ct, lo, hi, w, h, sx, sy } }) => {
  const result =
    op === "Threshold"
      ? input.map((v, i) => v && ct[i] >= lo && ct[i] <= hi)
      : op === "Smooth"
        ? smooth(input, w, h, sx, sy)
        : connected(input, w, h, op === "Fill holes");
  self.postMessage(result, [result.buffer]);
};
