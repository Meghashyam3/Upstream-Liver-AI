// The CT remains in memory. Transfer the final array without structured-clone copies.
self.onmessage = async ({ data: { sid } }) => {
  try {
    const r = await fetch("/studies/" + sid + "/0/ct", {
      cache: "no-store",
      credentials: "same-origin",
    });
    if (!r.ok) throw Error("Study unavailable. Sign in again or retry.");
    const dim = r.headers.get("x-dim").split(",").map(Number);
    const unit = r.headers.get("x-unit"),
      scale = { mm: 1, meter: 1000, micron: 0.001 }[unit];
    const spacing = r.headers
      .get("x-spacing")
      .split(",")
      .map((x) => Number(x) * (scale || 1));
    const count = dim.reduce((n, v) => n * v, 1);
    if (
      dim.length !== 3 ||
      !Number.isSafeInteger(count) ||
      count <= 0 ||
      count > 160000000
    )
      throw Error("Invalid CT dimensions");
    const shared =
      self.crossOriginIsolated && typeof SharedArrayBuffer !== "undefined";
    const bytes = new Uint8Array(
        shared ? new SharedArrayBuffer(count * 2) : new ArrayBuffer(count * 2),
      ),
      reader = r.body.getReader();
    let offset = 0,
      last = -1;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      bytes.set(value, offset);
      offset += value.length;
      const progress = Math.floor((offset * 100) / bytes.length);
      if (progress !== last) {
        self.postMessage({ progress });
        last = progress;
      }
    }
    if (offset !== bytes.length) throw Error("Incomplete CT download. Retry.");
    const ct = new Int16Array(bytes.buffer);
    if (shared) {
      const cache = new Map();
      self.onmessage = ({ data: { axis, slice, id } }) => {
        const key = axis + "-" + slice;
        let plane = cache.get(key);
        if (!plane) {
          const [a, b, c] = [
              [0, 1, 2],
              [0, 2, 1],
              [1, 2, 0],
            ][axis],
            strides = [1, dim[0], dim[0] * dim[1]];
          plane = new Int16Array(dim[a] * dim[b]);
          for (let y = 0; y < dim[b]; y++)
            for (let x = 0; x < dim[a]; x++)
              plane[y * dim[a] + x] =
                ct[x * strides[a] + y * strides[b] + slice * strides[c]];
        }
        cache.delete(key);
        cache.set(key, plane);
        if (cache.size > 8) cache.delete(cache.keys().next().value);
        self.postMessage({ plane, id });
      };
    }
    self.postMessage(
      { dim, spacing, physical: !!scale, ct, shared },
      shared ? [] : [bytes.buffer],
    );
  } catch (e) {
    self.postMessage({ error: e.message });
  }
};
