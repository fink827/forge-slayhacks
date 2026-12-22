// The buttons offered under a part's conversation (src/lib/suggest.ts), and a size's name inside a sentence (src/lib/format.ts).
import test from "node:test";
import assert from "node:assert/strict";
import { suggestionsFor } from "../src/lib/suggest.ts";
import { inSentence } from "../src/lib/format.ts";

test("a part is never offered the size or the form it already has", () => {
  const bolt = { kind: "hex_bolt", size: "m8", length: 40, clearance: 0.15 };
  assert.deepEqual(suggestionsFor("threaded_fastener", bolt), ["Make it M6", "Make it a nut", "Use nominal size, no clearance"]);
  assert.ok(suggestionsFor("threaded_fastener", { ...bolt, length: 30 }).includes("Make it 40 mm long"));
  assert.ok(!suggestionsFor("threaded_fastener", { ...bolt, kind: "hex_nut", length: 30 }).some((t) => /long|nut/.test(t)));
  assert.deepEqual(suggestionsFor("standoff", { kind: "spacer", shape: "round", size: "m4", length: 20 }), []);
  assert.ok(!suggestionsFor("gear_pair", { pinion_teeth: 18, gear_teeth: 72, helix_angle: 0, module: 1.5, base_plate: true }).includes("Make it a 4:1 ratio"));
  assert.equal(suggestionsFor("sheet_metal_bracket", { form: "u_channel" })[0], "Make it a Z-bracket");
  assert.equal(suggestionsFor("sheet_metal_bracket", { form: "l_bracket" })[0], "Make it a U-channel");
  assert.deepEqual(suggestionsFor("no_such_type", {}), []);
});

test("a size's name in a sentence keeps its symbols and capitals", () => {
  assert.equal(inSentence("Across flats / Ø"), "across flats / Ø");
  assert.equal(inSentence("D-flat depth"), "D-flat depth");
  assert.equal(inSentence("Bore A Ø"), "bore A Ø");
});
