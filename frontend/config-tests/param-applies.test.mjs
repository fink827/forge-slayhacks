// Which values a Custom part lists for its base shape on the single-part page (src/lib/paramApplies.ts).
import test from "node:test";
import assert from "node:assert/strict";
import { paramApplies } from "../src/lib/paramApplies.ts";

test("a box lists length, width, height and no diameters; a cylinder the reverse", () => {
  const shown = (p) => ["length", "width", "height", "diameter", "inner_diameter"].filter((n) => paramApplies("custom", p, n));
  assert.deepEqual(shown({ base_shape: "box" }), ["length", "width", "height"]);
  assert.deepEqual(shown({ base_shape: "cylinder" }), ["height", "diameter"]);
  assert.deepEqual(shown({ base_shape: "tube" }), ["height", "diameter", "inner_diameter"]);
  assert.deepEqual(shown({ base_shape: "revolve" }), ["length", "width", "height", "diameter", "inner_diameter"]);
  assert.equal(paramApplies("spur_gear", {}, "length"), true);
});
