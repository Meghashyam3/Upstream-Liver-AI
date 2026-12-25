// One millimetre per sample. Index axes run right to left, anterior to posterior, superior to inferior.
export const regions = [
  [91, 104, 62, 11, 9, 10],
  [140, 84, 87, 6, 6, 5],
];
export const liver = [118, 97, 76, 80, 48, 60];
export function warp(x, y, z) {
  return y - 0.26 * (x - 118) + 0.003 * (x - 118) ** 2 + 0.001 * (z - 76) ** 2;
}
export function contains([cx, cy, cz, a, b, c], x, y, z) {
  return ((x - cx) / a) ** 2 + ((y - cy) / b) ** 2 + ((z - cz) / c) ** 2 <= 1;
}
export function regionAt(x, y, z) {
  return regions.findIndex((r) => contains(r, x, y, z));
}
export function volume(r) {
  const [x, y, z, a, b, c] = r;
  let n = 0;
  for (let k = z - c; k <= z + c; k++)
    for (let j = y - b; j <= y + b; j++)
      for (let i = x - a; i <= x + a; i++) if (contains(r, i, j, k)) n++;
  return (n / 1000).toFixed(3);
}
export function sample(x, y, z) {
  const body =
    ((x - 176) / 163) ** 2 + ((y - 128) / 111) ** 2 + ((z - 80) / 290) ** 2;
  if (body > 1) return [-1000, 0];
  const noise =
    ((Math.imul(x + 353 * y + 90731 * z, 1597334677) >>> 23) % 21) - 10;
  if (contains(liver, x, 2 * y - warp(x, y, z), z)) {
    const id = regionAt(x, y, z);
    return [(id < 0 ? 92 : 48) + noise, id + 2];
  }
  const dx = Math.abs(x - 176);
  let v = body > 0.79 ? -100 : 30;
  if ((dx / 23) ** 2 + ((y - 182) / 23) ** 2 < 1)
    v = (dx / 18) ** 2 + ((y - 182) / 18) ** 2 < 1 ? 148 : 600;
  else if (contains([68, 162, 95, 27, 27, 48], dx, y, z)) v = 73;
  else if (contains([250, 100, 70, 40, 35, 44], x, y, z)) v = 56;
  else if ((x - 188) ** 2 + (y - 147) ** 2 < 100) v = 163;
  else if (body > 0.65 && body < 0.71 && Math.cos(z * 0.27 + y * 0.03) > 0.4)
    v = 470;
  else if (
    y > 69 &&
    y < 150 &&
    Math.sin(x * 0.1 + z * 0.04) + Math.cos(y * 0.14) > 1.48
  )
    v = -740;
  return [v + noise, 0];
}
