// The soft copies shown where a picture has not arrived yet (components/Soft.tsx): each a few hundred bytes, in the page itself.
// Run again when one of these pictures is made again:  node scripts/thumbs.mjs
import { readdirSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import sharp from "sharp";

const at = (p) => fileURLToPath(new URL(`../public/${p}`, import.meta.url));
const all = (dir) => readdirSync(at(dir)).filter((f) => f.endsWith(".webp")).map((f) => `${dir}/${f}`);
const files = [...all("home").filter((f) => !/home\/(gear_reduction|gripper|robot_chassis)\.webp$/.test(f)), ...all("made"), ...all("start")].sort();
const out = {};
for (const f of files) out[`/${f}`] = `data:image/webp;base64,${(await sharp(at(f)).resize(24).webp({ quality: 40, alphaQuality: 60 }).toBuffer()).toString("base64")}`;
writeFileSync(fileURLToPath(new URL("../src/data/thumbs.json", import.meta.url)), JSON.stringify(out, null, 0).replaceAll('","', '",\n"') + "\n");
console.log(`${files.length} pictures`);
