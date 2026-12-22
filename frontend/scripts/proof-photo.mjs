// The photo of the printed bracket under load (components/home/Proof.tsx): cropped to the bracket, the board and the bag,
// a little lighter (it was taken at dusk), made small, and written without any metadata (no EXIF, no place, no camera).
// Run:  node scripts/proof-photo.mjs <the original photo>
import { fileURLToPath } from "node:url";
import sharp from "sharp";

const from = process.argv[2];
if (!from) { console.error("usage: node scripts/proof-photo.mjs <photo>"); process.exit(1); }
const to = fileURLToPath(new URL("../public/home/proof-bracket.webp", import.meta.url));
const info = await sharp(from).rotate().extract({ left: 806, top: 0, width: 1769, height: 2211 })
  .modulate({ brightness: 1.3 }).resize(720, 900).webp({ quality: 80 }).toFile(to);      // toFile keeps no metadata unless asked
console.log(info);
const back = await sharp(to).metadata();
console.log("metadata kept:", Object.keys(back).filter((k) => ["exif", "icc", "xmp", "iptc"].includes(k)));
