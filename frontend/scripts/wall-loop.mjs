// The wide loop for the README and the gallery: machines of the wall moving one after the other, each with its sentence and what
// FORGE's checks say. Drawn by the page's own 3D code (src/lib/stage.ts) from the solids FORGE built, moved as the page moves them.
//
//   node scripts/wall-loop.mjs              writes docs/screenshots/own-model/wall-loop.gif and .mp4
//   node scripts/wall-loop.mjs id id id id  these machines, in this order
//
// Needs ffmpeg. backend/scripts/wall.py runs it after the wall has changed. No site is needed.
import { chromium } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdir, mkdtemp, readFile, rm, stat, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const FPS = 15, EACH = 2.7, COUNT = 4, W = 1200, H = 675;
const here = (p) => fileURLToPath(new URL(p, import.meta.url));
const out = here("../../docs/screenshots/own-model/"), three = here("../node_modules/three/");
const { machines } = JSON.parse(await readFile(here("../src/data/made-machines.json"), "utf8"));
const stage = ts.transpileModule(await readFile(here("../src/lib/stage.ts"), "utf8"), { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;

/** Ones that move: one of each way of moving, of those that turn the one with the most parts; then the shortest sentences, since
 *  they have to be read in a few seconds. No two of the same name. */
function pick() {
  const asked = process.argv.slice(2);
  if (asked.length) return asked.map((id) => machines.find((m) => m.id === id) ?? fail(`no machine "${id}" on the wall`));
  const moving = machines.filter((m) => m.moves).sort((a, b) => a.request.length - b.request.length), chosen = [], names = new Set();
  const take = (m) => { if (m && chosen.length < COUNT && !names.has(m.name)) { chosen.push(m); names.add(m.name); } };
  for (const way of ["grips", "drives"]) take(moving.find((m) => m.moves === way));
  take(moving.filter((m) => m.moves === "turns" && m.request.length <= 170).sort((a, b) => b.parts - a.parts)[0]);
  moving.forEach(take);
  return chosen;
}
function fail(why) { console.error(why); process.exit(1); }

/** The words of the page's own cards (src/lib/made.ts `verdict`): a warning is named. */
function verdict({ checks: c, warnings }) {
  const all = c.pass + c.warn + c.fail + c.unknown;
  if (c.pass === all) return [`All ${all} checks pass`, ""];
  const named = warnings.length === 1 ? `1 warns: ${warnings[0].toLowerCase()}` : warnings.length ? `${warnings.length} warn: ${warnings.map((w) => w.toLowerCase()).join(", ")}` : "";
  return [`${c.pass} of ${all} checks pass`, [named, c.fail ? `${c.fail} fail` : "", c.unknown ? `${c.unknown} without a result` : ""].filter(Boolean).join(" · ")];
}

try { execFileSync("ffmpeg", ["-version"], { stdio: "ignore" }); } catch { fail("ffmpeg is needed to write the loop"); }
const job = pick().map((m) => ({ ...m, said: verdict(m) }));
const frames = await mkdtemp(join(tmpdir(), "forge-wall-"));
const browser = await chromium.launch({ args: ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist"] });
try {
  const page = await browser.newPage();
  page.on("pageerror", (e) => { console.error(e); process.exitCode = 1; });
  await page.route("http://pictures.test/**", async (r) => {
    const p = new URL(r.request().url()).pathname;
    if (p === "/") return r.fulfill({ contentType: "text/html", body: `<script type="importmap">{"imports":{"three":"/three/build/three.module.js"}}</script>` });
    if (p === "/stage.js") return r.fulfill({ contentType: "text/javascript", body: stage });
    if (p === "/font.woff2") return r.fulfill({ contentType: "font/woff2", body: await readFile(here("../../backend/forge/systems/card_fonts/LibreFranklin-latin.woff2")) });
    if (p.startsWith("/three/")) return r.fulfill({ contentType: "text/javascript", body: await readFile(three + p.slice(7)) });
    if (p.startsWith("/made/")) return r.fulfill({ contentType: "application/octet-stream", body: await readFile(here(`../public${p}`)) });
    return r.fulfill({ status: 404 });
  });
  await page.goto("http://pictures.test/");
  await page.evaluate(async ({ job, W, H }) => {
    const { Stage } = await import("/stage.js");
    const font = new FontFace("Franklin", "url(/font.woff2)", { weight: "100 900" });
    document.fonts.add(await font.load());
    const view = document.createElement("canvas"), sheet = document.createElement("canvas");
    sheet.width = W; sheet.height = H;
    const s = new Stage(view, Object.fromEntries(job.map((m) => [m.id, m.look])), { onShown() {} }, "/made/");
    s.bare = true;
    const pen = sheet.getContext("2d");
    pen.imageSmoothingQuality = "high";
    const set = (size, weight) => { pen.font = `${weight} ${size}px Franklin`; };
    const lines = (text, width) => {
      const rows = [""];
      for (const word of text.split(/\s+/)) {
        const more = rows.at(-1) ? `${rows.at(-1)} ${word}` : word;
        if (pen.measureText(more).width <= width || !rows.at(-1)) rows[rows.length - 1] = more; else rows.push(word);
      }
      return rows;
    };
    const write = (rows, x, y, step, color) => { pen.fillStyle = color; rows.forEach((r, i) => pen.fillText(r, x, y + i * step)); return y + rows.length * step; };
    // the machine's place: as the wall's pictures, three wide to two high
    const box = { x: 476, y: 90, w: 690, h: 460 };

    window.draw = async (n, seconds) => {
      const m = job[n], [dx, dy] = m.look.at ?? [0, 0];
      if (s.state.id !== m.id) { await s.show(m.id, true); s.again(); s.place(box.w, box.h, { x: dx * box.w, y: dy * box.h, w: box.w, h: box.h }, 2); }
      const run = s.now.m.run;
      let value;
      if (run.kind === "turn") value = (run.unit_per_s ?? m.look.shown ?? 120) * seconds;
      else { const at = seconds % 4.2, ease = (x) => { const t = Math.min(Math.max(x, 0), 1); return t * t * (3 - 2 * t); }; value = at < 1.4 ? ease(at / 1.4) : at < 2.5 ? 1 : at < 3.6 ? 1 - ease((at - 2.5) / 1.1) : 0; }
      s.still = { value, apart: 0 };
      pen.fillStyle = "#161412"; pen.fillRect(0, 0, W, H);
      pen.drawImage(view, box.x, box.y, box.w, box.h);
      pen.textBaseline = "alphabetic";
      pen.fillStyle = "#f0692d"; set(30, 750); pen.fillText("FORGE", 56, 74);
      set(29, 500);
      let size = 29, said = lines(`“${m.request}”`, 400);
      while (said.length > 9 && size > 19) { size -= 2; set(size, 500); said = lines(`“${m.request}”`, 400); }
      let y = write(said, 56, 150, Math.round(size * 1.28), "#f1ede6") + 24;
      set(21, 500); y = write([`${m.parts} parts`], 56, y, 30, "#b9b3a9");
      set(23, 650); y = write(lines(m.said[0], 420), 56, y + 4, 30, "#f1ede6");
      set(19, 500); if (m.said[1]) write(lines(m.said[1], 420), 56, y, 26, "#fbbf24");
      set(17, 400); write(["Proposed by FORGE’s own small AI model. Built in CAD and checked by ordinary code."], 56, H - 34, 22, "#8f897f");
      if (job.length > 1) job.forEach((_, i) => { pen.fillStyle = i === n ? "#f0692d" : "#3b3834"; pen.fillRect(W - 56 - (job.length - i) * 30, 62, 22, 4); });
      return sheet.toDataURL("image/png");
    };
  }, { job, W, H });

  const per = Math.round(EACH * FPS);
  for (let n = 0; n < job.length; n++) {
    for (let k = 0; k < per; k++) {
      const url = await page.evaluate(([n, t]) => window.draw(n, t), [n, k / FPS]);
      await writeFile(join(frames, `${String(n * per + k).padStart(4, "0")}.png`), Buffer.from(url.split(",")[1], "base64"));
    }
  }
} finally {
  await browser.close();
}

await mkdir(out, { recursive: true });
const from = ["-y", "-loglevel", "error", "-framerate", String(FPS), "-i", join(frames, "%04d.png")];
execFileSync("ffmpeg", [...from, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "22", "-preset", "slow", "-movflags", "+faststart", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", `${out}wall-loop.mp4`], { stdio: "inherit" });
execFileSync("ffmpeg", [...from, "-vf", "split[a][b];[a]palettegen=stats_mode=full[p];[b][p]paletteuse=dither=none:diff_mode=rectangle", "-loop", "0", `${out}wall-loop.gif`], { stdio: "inherit" });
await rm(frames, { recursive: true, force: true });
for (const f of ["wall-loop.gif", "wall-loop.mp4"]) console.log(`${out}${f}: ${((await stat(out + f)).size / 1e6).toFixed(2)} MB`);
console.log(`${job.map((m) => m.id).join(" ")}, ${(job.length * EACH).toFixed(1)} s`);
