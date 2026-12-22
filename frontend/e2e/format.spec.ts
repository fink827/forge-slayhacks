import { expect, test } from "@playwright/test";
import { loadText, sig } from "../src/lib/format";

// A pure-function check: no page is opened. Judge pass of 13 December 2026, finding 10.
test("a load is shown to two or three figures, in tonnes from a tonne up", () => {
  expect(loadText(16909)).toBe("16900 N (≈ 1.7 t)");
  expect(loadText(49.05)).toBe("49 N (≈ 5 kg)");
  expect(loadText(981)).toBe("981 N (≈ 100 kg)");
  expect(loadText(150)).toBe("150 N (≈ 15 kg)");
  expect(sig(0.0123456, 2)).toBe("0.012");
  expect(sig(0)).toBe("0");
});
