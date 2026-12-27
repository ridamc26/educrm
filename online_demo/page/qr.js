// Draws a QR code for a short address: byte mode, medium error correction, versions 3 to 6.
const PLAN = { 3: [44, 26, [44]], 4: [64, 18, [32, 32]], 5: [86, 24, [43, 43]], 6: [108, 16, [27, 27, 27, 27]] }; // data bytes, check bytes per block, blocks

const EXP = [], LOG = [];
for (let i = 0, x = 1; i < 255; i += 1) { EXP[i] = EXP[i + 255] = x; LOG[x] = i; x = (x << 1) ^ (x > 127 ? 0x11d : 0); }
const times = (a, b) => (a && b ? EXP[LOG[a] + LOG[b]] : 0);

function checkBytes(data, count) { // Reed-Solomon
  let rule = [1];
  for (let i = 0; i < count; i += 1) rule = [...rule, 0].map((c, k) => c ^ times(rule[k - 1] || 0, EXP[i]));
  const rest = [...data, ...Array(count).fill(0)];
  for (let i = 0; i < data.length; i += 1) { const lead = rest[i]; if (lead) rule.forEach((c, k) => { rest[i + k] ^= times(c, lead); }); }
  return rest.slice(data.length);
}

export function qr(text) {
  const bytes = [...new TextEncoder().encode(text)];
  const version = [3, 4, 5, 6].find((v) => bytes.length <= PLAN[v][0] - 2);
  if (!version) throw new Error("This address is too long for the code");
  const [room, checks, blocks] = PLAN[version], size = 17 + 4 * version;

  // 1. The words: what kind, how long, the text, then padding.
  const bits = [], put = (value, n) => { for (let i = n - 1; i >= 0; i -= 1) bits.push((value >> i) & 1); };
  put(4, 4); put(bytes.length, 8); bytes.forEach((b) => put(b, 8)); put(0, Math.min(4, room * 8 - bits.length));
  while (bits.length % 8) bits.push(0);
  const data = [];
  for (let i = 0; i < bits.length; i += 8) data.push(parseInt(bits.slice(i, i + 8).join(""), 2));
  for (let pad = 0xec; data.length < room; pad ^= 0xec ^ 0x11) data.push(pad);

  // 2. Split into blocks, add the check bytes, and deal them out in turn.
  let from = 0;
  const parts = blocks.map((n) => data.slice(from, (from += n))), extra = parts.map((p) => checkBytes(p, checks)), stream = [];
  for (let i = 0; i < blocks[0]; i += 1) parts.forEach((p) => stream.push(p[i]));
  for (let i = 0; i < checks; i += 1) extra.forEach((p) => stream.push(p[i]));

  // 3. The fixed marks. `fixed` says which squares are not for data.
  const dark = Array.from({ length: size }, () => Array(size).fill(false)), fixed = dark.map((row) => row.map(() => false));
  const set = (x, y, on) => { if (x >= 0 && y >= 0 && x < size && y < size) { dark[y][x] = on; fixed[y][x] = true; } };
  for (let i = 0; i < size; i += 1) { set(6, i, i % 2 === 0); set(i, 6, i % 2 === 0); }
  const square = (cx, cy, reach, rings) => { for (let y = -reach; y <= reach; y += 1) for (let x = -reach; x <= reach; x += 1) set(cx + x, cy + y, rings.includes(Math.max(Math.abs(x), Math.abs(y)))); };
  for (const [x, y] of [[3, 3], [size - 4, 3], [3, size - 4]]) square(x, y, 4, [0, 1, 3]);
  square(size - 7, size - 7, 2, [0, 2]);
  const format = (mask) => { // error level and mask, written twice
    const value = mask; // level M is 00
    let rest = value << 10;
    for (let i = 14; i >= 10; i -= 1) if ((rest >> i) & 1) rest ^= 0x537 << (i - 10);
    const code = ((value << 10) | rest) ^ 0x5412, bit = (i) => ((code >> i) & 1) === 1;
    for (let i = 0; i <= 5; i += 1) set(8, i, bit(i));
    set(8, 7, bit(6)); set(8, 8, bit(7)); set(7, 8, bit(8));
    for (let i = 9; i < 15; i += 1) set(14 - i, 8, bit(i));
    for (let i = 0; i < 8; i += 1) set(size - 1 - i, 8, bit(i));
    for (let i = 8; i < 15; i += 1) set(8, size - 15 + i, bit(i));
    set(8, size - 8, true);
  };
  format(0);

  // 4. The data, in a zigzag from the bottom right.
  const flow = stream.flatMap((b) => [7, 6, 5, 4, 3, 2, 1, 0].map((i) => (b >> i) & 1));
  let n = 0;
  for (let right = size - 1; right > 0; right -= 2) {
    if (right === 6) right = 5;
    for (let step = 0; step < size; step += 1) for (const x of [right, right - 1]) {
      const y = ((right + 1) & 2) === 0 ? size - 1 - step : step;
      if (!fixed[y][x]) { dark[y][x] = flow[n] === 1; n += 1; }
    }
  }

  // 5. Try the eight masks and keep the one that is easiest to read.
  const MASKS = [(x, y) => (x + y) % 2, (x, y) => y % 2, (x) => x % 3, (x, y) => (x + y) % 3, (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2, (x, y) => ((x * y) % 2) + ((x * y) % 3), (x, y) => (((x * y) % 2) + ((x * y) % 3)) % 2, (x, y) => (((x + y) % 2) + ((x * y) % 3)) % 2];
  const flip = (mask) => dark.forEach((row, y) => row.forEach((_, x) => { if (!fixed[y][x] && MASKS[mask](x, y) === 0) row[x] = !row[x]; }));
  const cost = () => {
    let sum = 0;
    const lines = [...dark, ...dark.map((_, x) => dark.map((row) => row[x]))];
    for (const line of lines) {
      const s = line.map(Number).join("");
      for (const run of s.match(/0{5,}|1{5,}/g) || []) sum += run.length - 2;
      sum += 40 * (s.match(/(?=10111010000|00001011101)/g) || []).length;
    }
    for (let y = 1; y < size; y += 1) for (let x = 1; x < size; x += 1) if (dark[y][x] === dark[y - 1][x] && dark[y][x] === dark[y][x - 1] && dark[y][x] === dark[y - 1][x - 1]) sum += 3;
    return sum + 10 * Math.floor(Math.abs((dark.flat().filter(Boolean).length * 20) / (size * size) - 10));
  };
  let best = 0, least = Infinity;
  for (let mask = 0; mask < 8; mask += 1) { format(mask); flip(mask); const c = cost(); if (c < least) [best, least] = [mask, c]; flip(mask); }
  format(best);
  flip(best);
  return dark;
}

/** The code as one drawing, with the white border that cameras need. */
export function drawing(text, label) {
  const dark = qr(text), size = dark.length + 8, svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", dark.map((row, y) => row.map((on, x) => (on ? `M${x + 4} ${y + 4}h1v1h-1z` : "")).join("")).join(""));
  for (const [key, value] of Object.entries({ viewBox: `0 0 ${size} ${size}`, role: "img", "aria-label": label, "shape-rendering": "crispEdges" })) svg.setAttribute(key, value);
  svg.append(path);
  return svg;
}
