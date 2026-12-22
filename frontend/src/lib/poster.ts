// "Save a picture": the machine on screen as a PNG to keep. The 3D view as it is turned, its name, the sentence that asked for
// it when there is one, its size and parts, and what its checks say in the page's own words, every warning named. Drawn in the
// browser on a 2D canvas; nothing is sent anywhere.

/** A clean drawing of the machine's view, `width` × `height` pixels; null while there is no view. */
export type Shot = (width: number, height: number) => HTMLCanvasElement | null;

export interface PosterFacts {
  name: string;
  /** The sentence that asked for the machine. */
  sentence?: string;
  /** Said under the sentence: the machine was changed after it. */
  since?: string;
  /** "170 × 160 × 90 mm", "25 parts", "143 g". */
  figures: string[];
  /** The checks' line, exactly as the page has it. */
  verdict: string;
  tone: "pass" | "warn" | "fail" | "unknown";
  /** One line for each check that does not pass. */
  notes: { text: string; tone: "warn" | "fail" | "unknown" }[];
  /** The view shows it taken apart. */
  apart: boolean;
  by: string;
}

const W = 1600, VIEW = 1120, EDGE = 90;
// globals.css
const INK = "#f6f4f0", SOFT = "#c8c4bd", MUTED = "#aca8a0", DIM = "#979389", GROUND = "#161513", ACCENT = "#f0692d";
const TONE = { pass: "#34d399", warn: "#fbbf24", fail: "#f87171", unknown: "#aca8a0" };

/** At most `most` lines; what does not fit ends in an ellipsis. */
export function wrap(measure: (s: string) => number, text: string, width: number, most = Infinity): string[] {
  const lines: string[] = [];
  let line = "";
  for (let word of text.split(/\s+/).filter(Boolean)) {
    while (measure(word) > width && word.length > 1) {   // a word wider than a line is cut
      let k = word.length - 1;
      while (k > 1 && measure(word.slice(0, k)) > width) k--;
      if (line) { lines.push(line); line = ""; }
      lines.push(word.slice(0, k));
      word = word.slice(k);
    }
    const joined = line ? `${line} ${word}` : word;
    if (measure(joined) <= width) line = joined;
    else { lines.push(line); line = word; }
  }
  if (line) lines.push(line);
  if (lines.length <= most) return lines;
  let last = lines[most - 1];
  while (last && measure(`${last}…`) > width) last = last.slice(0, -1);
  return [...lines.slice(0, most - 1), `${last.replace(/[ ,.;:]+$/, "")}…`];
}

export function poster(view: Shot, facts: PosterFacts): HTMLCanvasElement | null {
  const drawing = view(W, VIEW);
  if (!drawing) return null;
  const family = getComputedStyle(document.body).fontFamily || "sans-serif";
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const font = (size: number, weight = 400) => { ctx.font = `${weight} ${size}px ${family}`; };
  const lines = (text: string, size: number, weight: number, width: number, most?: number) => {
    font(size, weight);
    return wrap((s) => ctx.measureText(s).width, text, width, most);
  };

  // the words first: the picture is as tall as they need
  const wide = W - 2 * EDGE;
  const name = lines(facts.name, 68, 700, wide, 2);
  const sentence = facts.sentence ? lines(`“${facts.sentence}”`, 36, 400, wide - 40, 6) : [];
  const figures = lines(facts.figures.join("  ·  "), 36, 500, wide);
  const verdict = lines(facts.verdict, 46, 650, wide - 44);
  const notes = facts.notes.map((n) => ({ tone: n.tone, lines: lines(n.text, 32, 500, wide) }));
  const by = lines(facts.by, 28, 400, wide);
  const head = 196 + name.length * 80 + (sentence.length ? 20 + sentence.length * 50 : 0) + (facts.since ? 44 : 0);
  const foot = 40 + figures.length * 50 + 22 + verdict.length * 60 + notes.reduce((n, x) => n + x.lines.length * 44, 0) + 34 + by.length * 40 + 60;
  canvas.width = W;
  canvas.height = head + VIEW + foot;

  ctx.fillStyle = GROUND;
  ctx.fillRect(0, 0, W, canvas.height);
  ctx.drawImage(drawing, 0, head);
  ctx.textBaseline = "top";
  const draw = (text: string, x: number, y: number, size: number, weight: number, colour: string) => {
    font(size, weight);
    ctx.fillStyle = colour;
    ctx.fillText(text, x, y);
  };

  ctx.save();   // SiteNav.tsx's mark
  ctx.translate(EDGE - 8, 66);
  ctx.scale(2.1, 2.1);
  ctx.fillStyle = ACCENT;
  ctx.fill(new Path2D("M6 4h20l-4 7H13l-1.5 4H20l-3.5 6H9.2L7 28H3z"));
  ctx.restore();
  draw("FORGE", EDGE + 66, 76, 46, 750, INK);

  let y = 172;
  for (const l of name) { draw(l, EDGE, y, 68, 700, INK); y += 80; }
  if (sentence.length) {
    y += 16;
    ctx.fillStyle = ACCENT;
    ctx.fillRect(EDGE, y + 2, 5, sentence.length * 50 - 8);
    for (const l of sentence) { draw(l, EDGE + 32, y + 4, 36, 400, MUTED); y += 50; }
  }
  if (facts.since) draw(facts.since, EDGE, y + 10, 28, 400, "#fbbf24");
  if (facts.apart) {
    font(28);
    draw("Shown taken apart. The size is the machine’s, put together.", EDGE, head + VIEW - 40, 28, 400, DIM);
  }

  y = head + VIEW + 40;
  ctx.fillStyle = "rgba(255,255,255,0.09)";
  ctx.fillRect(EDGE, y - 30, wide, 2);
  for (const l of figures) { draw(l, EDGE, y, 36, 500, SOFT); y += 50; }
  y += 22;
  ctx.fillStyle = TONE[facts.tone];
  ctx.beginPath();
  ctx.arc(EDGE + 12, y + 26, 12, 0, 2 * Math.PI);
  ctx.fill();
  for (const l of verdict) { draw(l, EDGE + 44, y, 46, 650, INK); y += 60; }
  for (const n of notes) for (const l of n.lines) { draw(l, EDGE, y + 4, 32, 500, TONE[n.tone]); y += 44; }
  y += 34;
  for (const l of by) { draw(l, EDGE, y, 28, 400, DIM); y += 40; }
  return canvas;
}

/** The poster as a file, made at once: a phone's share sheet only opens straight from the press of a button. */
export function pngFile(canvas: HTMLCanvasElement, name: string): File {
  const data = atob(canvas.toDataURL("image/png").split(",")[1]);
  const bytes = new Uint8Array(data.length);
  for (let i = 0; i < data.length; i++) bytes[i] = data.charCodeAt(i);
  const slug = name.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-+|-+$/g, "").slice(0, 60);
  return new File([bytes], `${slug || "machine"}-forge.png`, { type: "image/png" });
}

export function download(file: File): void {
  const url = URL.createObjectURL(file);
  const a = document.createElement("a");
  a.href = url;
  a.download = file.name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
