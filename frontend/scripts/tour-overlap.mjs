// Draws the solids backend/scripts/tour_overlap.py wrote: the two motors see-through, what they would share in red, the rest
// of the machine faint round them.   node scripts/tour-overlap.mjs solids.json out.webp
import { chromium } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const [job, out] = process.argv.slice(2);
const three = fileURLToPath(new URL("../node_modules/three/", import.meta.url));
const browser = await chromium.launch({ args: ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist"] });
const page = await browser.newPage();
page.on("pageerror", (e) => { console.error(e); process.exitCode = 1; });
await page.route("http://pictures.test/**", async (r) => {
  const p = new URL(r.request().url()).pathname;
  if (p === "/") return r.fulfill({ contentType: "text/html", body: `<script type="importmap">{"imports":{"three":"/three/build/three.module.js"}}</script>` });
  if (p === "/solids.json") return r.fulfill({ contentType: "application/json", body: await readFile(job) });
  if (p.startsWith("/three/")) return r.fulfill({ contentType: "text/javascript", body: await readFile(three + p.slice(7)) });
  return r.fulfill({ status: 404 });
});
await page.goto("http://pictures.test/");
const url = await page.evaluate(async () => {
  const T = await import("three");
  const solids = await (await fetch("/solids.json")).json();
  const W = 960, H = 640;
  const gl = new T.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  gl.setSize(W, H, false); gl.setPixelRatio(1);
  const scene = new T.Scene();
  scene.add(new T.HemisphereLight(0xffffff, 0x555560, 2.2));
  const lamp = new T.DirectionalLight(0xffffff, 1.6); lamp.position.set(0.6, -0.85, 1.1); scene.add(lamp);
  const look = { motor_l: [0xf0692d, 0.5, 0xffb08a], motor_r: [0x6fa8dc, 0.5, 0xc4def5], shared: [0xe5202a, 1, 0xffffff] };
  const box = new T.Box3();
  solids.forEach((s) => {
    const [color, opacity, line] = look[s.part] ?? [0xdfe6ee, 0.1, 0x8b94a0];
    const g = new T.BufferGeometry();
    g.setAttribute("position", new T.Float32BufferAttribute(s.p, 3)); g.setIndex(s.i); g.computeVertexNormals();
    const flat = g.toNonIndexed(); flat.computeVertexNormals();
    const mesh = new T.Mesh(flat, new T.MeshStandardMaterial({ color, transparent: opacity < 1, opacity, depthWrite: opacity >= 1, side: T.DoubleSide, roughness: 0.7,
      // its faces lie in the motors' own: drawn a hair in front, so that they do not flicker into each other
      polygonOffset: s.part === "shared", polygonOffsetFactor: -4, polygonOffsetUnits: -4 }));
    mesh.renderOrder = s.part === "shared" ? 0 : look[s.part] ? 2 : 1;
    scene.add(mesh);
    let edges = s.e.length ? new T.BufferGeometry().setAttribute("position", new T.Float32BufferAttribute(s.e, 3)) : new T.EdgesGeometry(flat, 30);
    scene.add(new T.LineSegments(edges, new T.LineBasicMaterial({ color: line, transparent: true, opacity: look[s.part] ? 0.95 : 0.3 })));
    if (look[s.part]) box.expandByObject(mesh);
  });
  // framed on the two motors, seen from the front and above so that what each reaches into the other shows
  const c = box.getCenter(new T.Vector3()), r = box.getSize(new T.Vector3()).length() / 2;
  const cam = new T.OrthographicCamera(-r * 1.7, r * 1.7, r * 1.7 * H / W, -r * 1.7 * H / W, 0.1, r * 20);
  cam.up.set(0, 0, 1);
  const az = T.MathUtils.degToRad(-28), el = T.MathUtils.degToRad(34);
  cam.position.set(Math.cos(el) * Math.cos(az), Math.cos(el) * Math.sin(az), Math.sin(el)).multiplyScalar(r * 8).add(c); cam.lookAt(c);
  gl.render(scene, cam);
  return gl.domElement.toDataURL("image/webp", 0.9);
});
await writeFile(out, Buffer.from(url.split(",")[1], "base64"));
await browser.close();
