// A QR code for an address, made here: no service is asked and nothing leaves the page (ISO/IEC 18004, byte mode, error
// correction level M, versions 1 to 10: up to 213 bytes). e2e/table.spec.ts reads the codes back with its own decoder.

/** By version 1…10 at level M: error-correction bytes a block, then [blocks, data bytes] of each kind of block. */
const M: [number, [number, number][]][] = [
  [10, [[1, 16]]], [16, [[1, 28]]], [26, [[1, 44]]], [18, [[2, 32]]], [24, [[2, 43]]],
  [16, [[4, 27]]], [18, [[4, 31]]], [22, [[2, 38], [2, 39]]], [22, [[3, 36], [2, 37]]], [26, [[4, 43], [1, 44]]]];
/** Centres of the small squares that keep the grid straight. */
const ALIGN = [[], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34], [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50]];
const MASKS: ((r: number, c: number) => boolean)[] = [
  (r, c) => (r + c) % 2 === 0, (r) => r % 2 === 0, (_, c) => c % 3 === 0, (r, c) => (r + c) % 3 === 0,
  (r, c) => ((r >> 1) + Math.floor(c / 3)) % 2 === 0, (r, c) => ((r * c) % 2) + ((r * c) % 3) === 0,
  (r, c) => (((r * c) % 2) + ((r * c) % 3)) % 2 === 0, (r, c) => (((r + c) % 2) + ((r * c) % 3)) % 2 === 0];

// arithmetic in GF(256) with the polynomial 0x11d
const EXP: number[] = [], LOG: number[] = [];
for (let i = 0, x = 1; i < 255; i++) { EXP[i] = x; LOG[x] = i; x = (x << 1) ^ (x & 128 ? 0x11d : 0); }
const mul = (a: number, b: number) => (a && b ? EXP[(LOG[a] + LOG[b]) % 255] : 0);

/** The error-correction bytes of one block: the remainder of its data by the generator polynomial. */
function correction(data: number[], n: number): number[] {
  let gen = [1];
  for (let i = 0; i < n; i++) {
    const next: number[] = new Array(gen.length + 1).fill(0);
    gen.forEach((g, j) => { next[j] ^= g; next[j + 1] ^= mul(g, EXP[i]); });
    gen = next;
  }
  const rest = [...data, ...new Array(n).fill(0)];
  for (let i = 0; i < data.length; i++) {
    const f = rest[i];
    if (f) gen.forEach((g, j) => { rest[i + j] ^= mul(g, f); });
  }
  return rest.slice(data.length);
}

/** `value` with the check bits of a BCH code behind it. */
function checked(value: number, bits: number, poly: number): number {
  let r = value << bits;
  for (let top = 1 << 31 - Math.clz32(r), p = 1 << 31 - Math.clz32(poly); top >= p; top >>= 1) if (r & top) r ^= poly * (top / p);
  return (value << bits) | r;
}

const capacity = (v: number) => M[v - 1][1].reduce((n, [k, d]) => n + k * d, 0);

/** The squares of the code, true where it is dark, without the light border it needs (4 squares). */
export function qr(text: string): boolean[][] {
  const bytes = [...new TextEncoder().encode(text)];
  const version = M.findIndex((_, i) => bytes.length * 8 + (i + 1 > 9 ? 20 : 12) <= capacity(i + 1) * 8) + 1;
  if (!version) throw new Error("This address is too long for a QR code.");
  const total = capacity(version), bits: number[] = [];
  const put = (v: number, n: number) => { for (let i = n - 1; i >= 0; i--) bits.push((v >> i) & 1); };
  put(4, 4); put(bytes.length, version > 9 ? 16 : 8); bytes.forEach((b) => put(b, 8));
  put(0, Math.min(4, total * 8 - bits.length)); put(0, (8 - (bits.length % 8)) % 8);
  const words: number[] = [];
  for (let i = 0; i < bits.length; i += 8) words.push(parseInt(bits.slice(i, i + 8).join(""), 2));
  for (let i = 0; words.length < total; i++) words.push(i % 2 ? 0x11 : 0xec);

  const [ec, kinds] = M[version - 1], data: number[][] = [];
  let at = 0;
  for (const [k, d] of kinds) for (let i = 0; i < k; i++, at += d) data.push(words.slice(at, at + d));
  const fix = data.map((d) => correction(d, ec)), stream: number[] = [];
  for (let i = 0; i < Math.max(...data.map((d) => d.length)); i++) data.forEach((d) => { if (i < d.length) stream.push(d[i]); });
  for (let i = 0; i < ec; i++) fix.forEach((f) => stream.push(f[i]));

  const n = 17 + 4 * version;
  const dark: boolean[][] = Array.from({ length: n }, () => new Array(n).fill(false)), fixed: boolean[][] = dark.map((r) => [...r]);
  const set = (r: number, c: number, on: boolean) => { if (r >= 0 && c >= 0 && r < n && c < n) { dark[r][c] = on; fixed[r][c] = true; } };
  for (let i = 0; i < n; i++) { set(6, i, i % 2 === 0); set(i, 6, i % 2 === 0); }
  for (const [r, c] of [[3, 3], [3, n - 4], [n - 4, 3]])
    for (let y = -4; y <= 4; y++) for (let x = -4; x <= 4; x++) { const d = Math.max(Math.abs(x), Math.abs(y)); set(r + y, c + x, d !== 2 && d !== 4); }
  const a = ALIGN[version - 1];
  for (const r of a) for (const c of a) {
    if ((r === 6 && (c === 6 || c === n - 7)) || (c === 6 && r === n - 7)) continue;
    for (let y = -2; y <= 2; y++) for (let x = -2; x <= 2; x++) set(r + y, c + x, Math.max(Math.abs(x), Math.abs(y)) !== 1);
  }
  if (version > 6) {
    const v = checked(version, 12, 0x1f25);
    for (let i = 0; i < 18; i++) { const on = ((v >> i) & 1) === 1, p = Math.floor(i / 3), q = n - 11 + (i % 3); set(p, q, on); set(q, p, on); }
  }
  /** Level M is 00; written twice, once round the top left corner and once along the other two. */
  const format = (mask: number) => {
    const f = checked(mask, 10, 0x537) ^ 0x5412, bit = (i: number) => ((f >> i) & 1) === 1;
    for (let i = 0; i < 15; i++) {
      const near = i < 6 ? i : i < 8 ? i + 1 : -1;       // rows 0…5, 7, 8 of column 8
      if (near >= 0) set(near, 8, bit(i)); else set(8, i === 8 ? 7 : 14 - i, bit(i));
      if (i < 8) set(8, n - 1 - i, bit(i)); else set(n - 15 + i, 8, bit(i));
    }
    set(n - 8, 8, true);
  };
  format(0);      // keeps its place free of data
  let k = 0;
  for (let right = n - 1; right > 0; right -= 2) {
    if (right === 6) right = 5;
    const up = ((right + 1) & 2) === 0;
    for (let i = 0; i < n; i++) for (const c of [right, right - 1]) {
      const r = up ? n - 1 - i : i;
      if (!fixed[r][c]) { dark[r][c] = ((stream[k >> 3] ?? 0) >> (7 - (k & 7)) & 1) === 1; k++; }
    }
  }
  const flip = (m: number) => { for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) if (!fixed[r][c] && MASKS[m](r, c)) dark[r][c] = !dark[r][c]; };
  let best = 0, least = Infinity;
  for (let m = 0; m < 8; m++) { flip(m); format(m); const p = trouble(dark); if (p < least) { least = p; best = m; } flip(m); }
  flip(best); format(best);
  return dark;
}

/** How hard a pattern is to read: long runs, blocks of one colour, what looks like a corner, too much of one colour. */
function trouble(d: boolean[][]): number {
  const n = d.length;
  let p = 0, on = 0;
  for (const line of [...d, ...d.map((_, c) => d.map((r) => r[c]))]) {
    let run = 1;
    for (let i = 1; i <= n; i++) if (i < n && line[i] === line[i - 1]) run++; else { if (run >= 5) p += run - 2; run = 1; }
    const s = line.map(Number).join("");
    for (let i = 0; i + 11 <= n; i++) { const w = s.slice(i, i + 11); if (w === "10111010000" || w === "00001011101") p += 40; }
  }
  for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) {
    if (d[r][c]) on++;
    if (r && c && d[r][c] === d[r - 1][c] && d[r][c] === d[r][c - 1] && d[r][c] === d[r - 1][c - 1]) p += 3;
  }
  return p + 10 * Math.floor(Math.abs((on / (n * n)) * 100 - 50) / 5);
}
