// The front page's still pictures, made from FORGE's own solids and files.
//
//   node scripts/home-pictures.mjs http://localhost:3000 DIR
//
// Needs the site running at that address, and DIR from `python backend/scripts/home_machines.py --results DIR`.
//   public/home/<machine>.webp        what stands in for the moving machine until it is there: same solids, same place
//   public/home/<machine>-card.webp   the same, wider
//   public/home/finger.webp           a gripper finger, coloured by the stress FORGE's finite-element analysis found
//   public/home/print.webp            the package's print files, as they lie in the files, set out side by side
//   public/home/drawing.webp          the package's second drawing sheet
import { chromium } from "@playwright/test";
import { readdir, readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const [base = "http://localhost:3000", dir] = process.argv.slice(2);
if (!dir) throw new Error("give the folder home_machines.py --results wrote");
const here = (p) => fileURLToPath(new URL(p, import.meta.url)), out = here("../public/home/");
const browser = await chromium.launch({ args: ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist"] });
const save = async (name, url) => { const b = Buffer.from(url.split(",")[1], "base64"); await writeFile(`${out}${name}.webp`, b); console.log(name, b.length, "bytes"); };

// ---- the machines, by the page's own view
const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" })).newPage();
await page.goto(base);
await page.locator("[data-testid='home-canvas'][data-live]").waitFor({ state: "attached", timeout: 60_000 });
for (const id of ["gear_reduction", "gripper", "robot_chassis"]) {
  for (const [name, w, h] of [[id, 900, 900], [`${id}-card`, 960, 640]]) {
    await save(name, await page.evaluate(async ([id, w, h, card]) => {
      const c = document.querySelector("[data-testid='home-canvas']"), s = c.__forgeStage;
      s.bare = true;
      await s.show(id, true);
      s.place(w, h, { x: 0, y: 0, w, h }, 1);
      s.still = { value: card && id === "gripper" ? 1 : 0, apart: 0 };
      return c.toDataURL("image/webp", 0.86);
    }, [id, w, h, name.endsWith("-card")]));
  }
}

// ---- a finger and the print files, in a page of their own
const lone = await browser.newPage();
const three = here("../node_modules/three/");
await lone.route("http://pictures.test/**", async (r) => {
  const p = new URL(r.request().url()).pathname;
  if (p === "/") return r.fulfill({ contentType: "text/html", body: `<script type="importmap">{"imports":{"three":"/three/build/three.module.js","three/addons/":"/three/examples/jsm/"}}</script>` });
  const file = p.startsWith("/three/") ? three + p.slice(7) : `${dir}/${p.slice(1)}`;
  return r.fulfill({ contentType: p.endsWith(".js") ? "text/javascript" : "application/octet-stream", body: await readFile(file) });
});
await lone.goto("http://pictures.test/");
const prints = (await readdir(`${dir}/package/print`)).filter((f) => f.endsWith(".stl")).sort();
const shots = await lone.evaluate(async (prints) => {
  const T = await import("three"), { STLLoader } = await import("three/addons/loaders/STLLoader.js"), { RoomEnvironment } = await import("three/addons/environments/RoomEnvironment.js");
  const { mergeVertices, toCreasedNormals } = await import("three/addons/utils/BufferGeometryUtils.js");
  const W = 960, H = 640, gl = new T.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  gl.setPixelRatio(2); gl.setSize(W, H, false); gl.toneMapping = T.NeutralToneMapping; gl.shadowMap.enabled = true; gl.shadowMap.type = T.PCFSoftShadowMap;
  const env = new T.PMREMGenerator(gl).fromScene(new RoomEnvironment(), 0.04).texture;
  const draw = (things, from, fill, up = [0, 0, 1], shadowAt = null) => {
    const s = new T.Scene(), box = new T.Box3();
    s.environment = env; s.environmentIntensity = 0.45;
    for (const t of things) { s.add(t); box.expandByObject(t); }
    const c = box.getCenter(new T.Vector3()), r = box.getSize(new T.Vector3()).length() / 2;
    const key = new T.DirectionalLight("#fff4ea", 1.7);
    key.position.copy(c).add(new T.Vector3(0.6, -0.5, 1.3).multiplyScalar(r * 3)); key.target.position.copy(c); key.castShadow = true; key.shadow.mapSize.set(2048, 2048); key.shadow.normalBias = r * 0.004;
    Object.assign(key.shadow.camera, { left: -r * 1.6, right: r * 1.6, top: r * 1.6, bottom: -r * 1.6, near: 1, far: r * 8 });
    s.add(key, key.target);
    if (shadowAt !== null) { const f = new T.Mesh(new T.PlaneGeometry(r * 12, r * 12), new T.ShadowMaterial({ opacity: 0.5 })); f.position.set(c.x, c.y, shadowAt); f.receiveShadow = true; s.add(f); }
    const cam = new T.PerspectiveCamera(2 * Math.atan(1 / (6 * fill)) * 180 / Math.PI * 1, W / H, r, r * 20);
    cam.up.set(...up); cam.position.copy(c).add(new T.Vector3(...from).normalize().multiplyScalar(r * 6)); cam.lookAt(c); cam.updateProjectionMatrix();
    gl.render(s, cam);
    const small = document.createElement("canvas"); small.width = W; small.height = H;
    small.getContext("2d").drawImage(gl.domElement, 0, 0, W, H);
    return small.toDataURL("image/webp", 0.88);
  };
  // the finger: the analysis's own surface and stresses, in the colours of the app's strength view (src/lib/colormap.ts)
  const f = (await (await fetch("/finger.json")).json()).surface, raw = (b) => Uint8Array.from(atob(b), (c) => c.charCodeAt(0)).buffer;
  const g = new T.BufferGeometry(), vm = new Float32Array(raw(f.von_mises)), top = [...vm].sort((a, b) => a - b)[Math.floor(vm.length * 0.995)];
  g.setAttribute("position", new T.BufferAttribute(new Float32Array(raw(f.positions)), 3)); g.setIndex(new T.BufferAttribute(new Uint32Array(raw(f.indices)), 1));
  const turbo = (t) => { const x = Math.min(1, Math.max(0, t)); return [
    0.13572138 + x * (4.6153926 + x * (-42.66032258 + x * (132.13108234 + x * (-152.94239396 + x * 59.28637943)))),
    0.09140261 + x * (2.19418839 + x * (4.84296658 + x * (-14.18503333 + x * (4.27729857 + x * 2.82956604)))),
    0.1066733 + x * (12.64194608 + x * (-60.58204836 + x * (110.36276771 + x * (-89.90310912 + x * 27.34824973))))].map((v) => Math.min(1, Math.max(0, v))); };
  const col = new Float32Array(vm.length * 3), k = new T.Color();
  vm.forEach((v, i) => { k.setRGB(...turbo(v / top), T.SRGBColorSpace); col.set([k.r, k.g, k.b], 3 * i); });
  g.setAttribute("color", new T.BufferAttribute(col, 3));
  const creased = toCreasedNormals(g, 0.6);
  const finger = new T.Mesh(creased, new T.MeshStandardMaterial({ vertexColors: true, roughness: 0.6, envMapIntensity: 0.8 }));
  const lines = new T.LineSegments(new T.EdgesGeometry(mergeVertices(g.clone().deleteAttribute("color")), 30), new T.LineBasicMaterial({ color: "#141312", transparent: true, opacity: 0.55 }));
  const fingerShot = draw([finger, lines], [1, -0.75, 1.05], 1.3);
  // the print files: each as many times as its name says; none of them is turned
  const stl = new STLLoader(), all = [];
  for (const name of prints) {
    const p = stl.parse(await (await fetch(`/package/print/${name}`)).arrayBuffer()); p.computeBoundingBox();
    for (let i = 0; i < Number(/_(\d+)x_/.exec(name)[1]); i++) all.push({ name, geometry: p, size: p.boundingBox.getSize(new T.Vector3()), min: p.boundingBox.min });
  }
  // the two plates behind, the gears in front of them, the fingers one behind the other and the spacers before those
  const named = (w) => all.filter((a) => a.name.includes(w)), placed = [], gap = 8;
  let x = 0;
  for (const a of [...named("back"), ...named("front")]) { placed.push({ a, x, y: 0 }); x += a.size.x + gap; }
  const row = placed[0].a.size.y + gap;
  x = 0;
  for (const a of named("gear")) { placed.push({ a, x, y: row }); x += a.size.x + gap; }
  named("finger").forEach((a, i) => placed.push({ a, x: x + 14, y: row + i * (a.size.y + gap) }));
  named("spacer").forEach((a, i) => placed.push({ a, x: x + 14 + i * (a.size.x + 14), y: row + 40 }));
  if (placed.length !== all.length) throw new Error("a print file has no place in the picture");
  const meshes = placed.flatMap(({ a, x, y }) => {
    const moves = /gear|finger/.test(a.name), m = new T.Mesh(a.geometry, new T.MeshStandardMaterial({ color: moves ? "#f0692d" : "#cfd6da", roughness: 0.62, envMapIntensity: 0.8 }));
    m.castShadow = m.receiveShadow = true;
    const l = new T.LineSegments(new T.EdgesGeometry(a.geometry, 30), new T.LineBasicMaterial({ color: "#141312", transparent: true, opacity: 0.45 }));
    for (const o of [m, l]) o.position.set(x - a.min.x, -y - a.size.y - a.min.y, -a.min.z);
    return [m, l];
  });
  return { finger: fingerShot, print: draw(meshes, [0.3, -1, 0.95], 1.42, [0, 0, 1], -0.05) };
}, prints);
await save("finger", shots.finger);
await save("print", shots.print);

// ---- the drawing sheet, as the package's PDF has it
const sheet = `data:image/png;base64,${(await readFile(`${dir}/drawing.png`)).toString("base64")}`;
await save("drawing", await lone.evaluate(async (src) => {
  const i = new Image(); i.src = src; await i.decode();
  const c = document.createElement("canvas"); c.width = 1100; c.height = Math.round(1100 * i.height / i.width);
  const x = c.getContext("2d"); x.imageSmoothingQuality = "high"; x.drawImage(i, 0, 0, c.width, c.height);
  return c.toDataURL("image/webp", 0.85);
}, sheet));
await browser.close();
