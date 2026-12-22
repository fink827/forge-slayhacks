// A stub vision provider for e2e/sketch.spec.ts. It is NOT an AI and does not look at the picture: it checks
// that a JPEG without EXIF arrived and answers with a scripted reading: a plate for a picture 1400 pixels wide
// (the test's sketch), "none" for any other width. Start it, then the backend with
//   FORGE_LLM_BASE_URL=http://127.0.0.1:8397/v1 FORGE_LLM_MODEL=stub-vision FORGE_LLM_VISION=1
import http from "node:http";

const dim = (name, value, written, source = "read") => ({ name, value, written, source });
const READING = {
  kind: "plate", reason: "A plate with a hole in each corner.", unit_written: "", unreadable: ["a smudge by the edge"], not_included: ["a slot on the left"],
  dimensions: [dim("length", 100, "100"), dim("width", 60, "60"), dim("thickness", 5, ""), dim("corner_holes", 1, "", "drawn"), dim("corner_hole_diameter", 5, "4x Ø5")],
};
/** Width from a baseline JPEG's SOF0 header. */
const widthOf = (b) => { const i = b.indexOf(Buffer.from([0xff, 0xc0])); return i < 0 ? 0 : b.readUInt16BE(i + 7); };

http.createServer((req, res) => {
  let raw = "";
  req.on("data", (c) => { raw += c; });
  req.on("end", () => {
    const url = JSON.parse(raw || "{}").messages?.at(-1)?.content?.[0]?.image_url?.url || "";
    const jpeg = Buffer.from(url.split(",")[1] || "", "base64");
    const ok = url.startsWith("data:image/jpeg;base64,") && jpeg[0] === 0xff && jpeg[1] === 0xd8 && !jpeg.includes("Exif");
    const reading = widthOf(jpeg) !== 1400 ? { ...READING, kind: "none", reason: "A cat.", dimensions: [], not_included: [], unreadable: [] } : READING;
    res.writeHead(ok ? 200 : 400, { "Content-Type": "application/json" });
    res.end(JSON.stringify(ok ? { choices: [{ finish_reason: "stop", message: { content: JSON.stringify(reading) } }] } : { error: { message: "bad picture" } }));
  });
}).listen(Number(process.env.STUB_PORT || 8397), "127.0.0.1");
