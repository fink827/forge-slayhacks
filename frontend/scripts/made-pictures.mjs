// The pictures of the page /made, by the front page's own 3D code (src/lib/stage.ts) from the solids FORGE built.
//
//   node scripts/made-pictures.mjs DIR      called by backend/scripts/made_machines.py, which writes DIR/job.json
//
// For each machine it finds the side from which most of its parts are seen, first of all those that move; where a plate still
// hides them, that plate is drawn see-through, as the machine's page does while gears run. Then it draws DIR/<id>.webp and
// writes the looks to DIR/looks.json, so that the page shows the moving machine from exactly the same place. No site is needed.
import { chromium } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const dir = process.argv[2];
const job = JSON.parse(await readFile(`${dir}/job.json`, "utf8"));
const here = (p) => fileURLToPath(new URL(p, import.meta.url)), three = here("../node_modules/three/");
const stage = ts.transpileModule(await readFile(here("../src/lib/stage.ts"), "utf8"), { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const browser = await chromium.launch({ args: ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist"] });
const page = await browser.newPage();
page.on("pageerror", (e) => { console.error(e); process.exitCode = 1; });
await page.route("http://pictures.test/**", async (r) => {
  const p = new URL(r.request().url()).pathname;
  if (p === "/") return r.fulfill({ contentType: "text/html", body: `<script type="importmap">{"imports":{"three":"/three/build/three.module.js"}}</script>` });
  if (p === "/stage.js") return r.fulfill({ contentType: "text/javascript", body: stage });
  if (p.startsWith("/three/")) return r.fulfill({ contentType: "text/javascript", body: await readFile(three + p.slice(7)) });
  const one = job.find((j) => p === `/made/${j.id}.bin`);
  return one ? r.fulfill({ contentType: "application/octet-stream", body: await readFile(one.bin) }) : r.fulfill({ status: 404 });
});
await page.goto("http://pictures.test/");
const looks = {};
for (const j of job) {
  const { look, url } = await page.evaluate(async ({ id, parts, look: asked }) => {
    const T = await import("three"), { Stage } = await import("/stage.js");
    const W = 960, H = 640;

    // ---- where to look from: every part in a colour of its own, small, from all round
    const c = document.createElement("canvas"), plain = { az: -54, el: 28, fill: 1 };
    const s = new Stage(c, { [id]: plain }, { onShown() {} }, "/made/");
    await s.show(id, true);
    const m = s.now.m, names = Object.keys(parts), moves = (x) => !!x.turn;
    const file = await s.load(id);
    const solids = file.solids.map((x, i) => ({ ...x, i, part: file.names[i] }));
    const sw = 180, sh = 120, gl = new T.WebGLRenderer({ antialias: false, preserveDrawingBuffer: true });
    gl.setSize(sw, sh, false); gl.outputColorSpace = T.LinearSRGBColorSpace;
    const flat = new T.Scene(); flat.background = new T.Color(0, 0, 0);
    const copies = solids.map((x) => { const q = new T.Mesh(x.node.children[0].geometry, new T.MeshBasicMaterial({ color: new T.Color((x.i + 1) / 255, 0, 0), toneMapped: false })); q.matrixAutoUpdate = false; q.matrix.copy(x.own); flat.add(q); return q; });
    const cam = new T.OrthographicCamera(-m.radius * 1.5, m.radius * 1.5, m.radius, -m.radius, 0.1, m.radius * 8); cam.up.set(0, 0, 1);
    const buf = new Uint8Array(sw * sh * 4), g = gl.getContext();
    const counts = (az, el, only) => {
      const a = T.MathUtils.degToRad(az), e = T.MathUtils.degToRad(el);
      cam.position.set(Math.cos(e) * Math.cos(a), Math.cos(e) * Math.sin(a), Math.sin(e)).multiplyScalar(m.radius * 4).add(m.centre); cam.lookAt(m.centre);
      copies.forEach((q, i) => { q.visible = only(i); });
      gl.render(flat, cam); g.readPixels(0, 0, sw, sh, g.RGBA, g.UNSIGNED_BYTE, buf);
      const n = new Array(copies.length + 1).fill(0);
      for (let k = 0; k < buf.length; k += 4) n[buf[k]]++;
      return n;
    };
    const screw = (x) => x.part.startsWith("screw_") || /nut|washer/.test(x.part);
    const weight = solids.map((x) => (moves(x) ? 3 : screw(x) ? 0.05 : 1));
    const alone = new Map();
    const free = (i, az, el) => { const k = `${i} ${az} ${el}`; if (!alone.has(k)) alone.set(k, counts(az, el, (j) => j === i)[i + 1]); return alone.get(k); };
    const score = (az, el, without = null) => {
      const n = counts(az, el, (i) => solids[i].part !== without);
      let got = 0, of = 0, seen = 0, all = 0;
      solids.forEach((x, i) => {
        if (screw(x) || x.part === without) return;
        const f = free(i, az, el); if (!f) return;
        got += weight[i] * Math.sqrt(n[i + 1] / f); of += weight[i];
        if (moves(x)) { seen += n[i + 1]; all += f; }
      });
      return { got: got / Math.max(of, 1e-9), moving: all ? seen / all : 1, area: n.slice(1).reduce((p, q) => p + q, 0) / (sw * sh) };
    };
    let best = null;
    for (const el of asked.el !== undefined ? [asked.el] : [20, 30]) for (const az of asked.az !== undefined ? [asked.az] : [-125, -58, -32, 32, 58, 122, 148, -148]) {
      const r = score(az, el), front = Math.sin(T.MathUtils.degToRad(-az)) * 0.05;      // the lamp stands at the front left
      const w = r.got + 0.15 * Math.min(1, r.area / 0.3) + front;
      if (!best || w > best.w) best = { az, el, w, ...r };
    }
    let glass = asked.glass ?? [];
    if (asked.glass === undefined && best.moving < 0.5 && solids.some(moves)) {
      let top = null;
      for (const p of names.filter((n) => parts[n] && !solids.some((x) => x.part === n && moves(x)))) {
        for (const el of asked.el !== undefined ? [asked.el] : [30, 42]) for (const az of asked.az !== undefined ? [asked.az] : [-58, -32, 32, 58, 122, -125]) {
          const r = score(az, el, p), w = r.got + 0.6 * r.moving;
          if (r.moving > best.moving + 0.25 && (!top || w > top.w)) top = { p, az, el, w };
        }
      }
      if (top) { glass = [top.p]; best = { ...best, ...top }; }
    }
    gl.dispose();

    // ---- how large: standing still it fills the picture; running, nothing of it leaves the picture
    const look = { az: best.az, el: best.el, fill: 1, glass, shown: 100 };
    s.dispose();
    const c2 = document.createElement("canvas"), t = new Stage(c2, { [id]: look }, { onShown() {} }, "/made/");
    t.bare = true;
    await t.show(id, true);
    t.place(W, H, { x: 0, y: 0, w: W, h: H }, 1);
    const v = new T.Vector3(), bounds = (value, box) => {
      t.still = { value, apart: 0 };
      t.scene.updateMatrixWorld(true);
      for (const x of t.now.m.solids) {
        const p = x.node.children[0].geometry.getAttribute("position"), step = Math.max(1, Math.floor(p.count / 1500));
        for (let k = 0; k < p.count; k += step) { v.fromBufferAttribute(p, k).applyMatrix4(x.node.matrix).project(t.camera); box[0] = Math.min(box[0], v.x); box[1] = Math.max(box[1], v.x); box[2] = Math.min(box[2], v.y); box[3] = Math.max(box[3], v.y); }
      }
      return box;
    };
    const none = () => [9, -9, 9, -9], quiet = bounds(0, none()), all = none(), swing = t.now.m.run.kind === "swing";
    for (let k = 0; k <= 12; k++) bounds(swing ? k / 12 : k * 30, all);
    const mid = [(quiet[0] + quiet[1]) / 2, (quiet[2] + quiet[3]) / 2];
    const fits = (b, room) => Math.min(room / Math.max(b[1] - mid[0], mid[0] - b[0]), room / Math.max(b[3] - mid[1], mid[1] - b[2]));
    look.fill = Math.min(fits(quiet, 0.86), fits(all, 0.97)) * (asked.zoom ?? 1);
    look.at = [-mid[0] * look.fill / 2, mid[1] * look.fill / 2].map((x) => Math.round(x * 1e4) / 1e4);      // of the picture's width and height
    look.fill = Math.round(look.fill * 1e4) / 1e4;
    t.now.m.look = look;
    t.place(W, H, { x: look.at[0] * W, y: look.at[1] * H, w: W, h: H }, 2);
    t.still = { value: swing ? (asked.value ?? 0) : 0, apart: 0 };
    const small = document.createElement("canvas"); small.width = W; small.height = H;
    const pen = small.getContext("2d"); pen.imageSmoothingQuality = "high"; pen.drawImage(c2, 0, 0, W, H);
    const url = small.toDataURL("image/webp", 0.86);
    t.dispose(); t.gl.forceContextLoss(); s.gl.forceContextLoss(); gl.forceContextLoss();
    return { look, url };
  }, j);
  looks[j.id] = look;
  await writeFile(`${dir}/${j.id}.webp`, Buffer.from(url.split(",")[1], "base64"));
}
await writeFile(`${dir}/looks.json`, JSON.stringify(looks));
await browser.close();
console.log(`${job.length} pictures`);
