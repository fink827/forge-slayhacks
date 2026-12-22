import { expect, test } from "@playwright/test";

// Part families from plain language (new families add their tests here).

test("custom part: shell from plain language, measured wall, feature highlight", async ({ page }) => {
  await page.goto("/parts");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("Make a 60 x 40 x 20 mm block, hollow with 2 mm walls");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible();
  await page.getByRole("tab", { name: "Checks" }).click();
  await expect(page.getByText(/Shell wall \(feature 1\)/)).toBeVisible();
  // measured ray-cast wall agrees with the requested 2 mm shell
  await expect(page.getByText("Min wall (ray-cast)").locator("..")).toContainText(/2\.0\d mm|1\.9\d mm/);
  await page.getByRole("tab", { name: "Steps" }).click();
  await page.locator('[data-feature="1. shell"]').click();
  await expect(page.getByText(/^Feature:/)).toBeVisible();
});

test("timing pulley from plain language; bearing housing restyled via parameters", async ({ page }) => {
  await page.goto("/parts");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("Make a 20-tooth GT2 pulley for a 6 mm belt with a 5 mm D-shaft bore and two M3 set screws.");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible();
  await page.getByRole("tab", { name: "Checks" }).click();
  await expect(page.getByText(/OD Ø12\.224 mm/).first()).toBeVisible();
  await expect(page.getByText("Groove profile is community-measured")).toBeVisible();
  // purchased hardware inferred from the design appears in the in-app BOM
  await page.getByRole("tab", { name: "Print", exact: true }).click();
  await expect(page.getByText(/GT2 2 mm timing belt, 6 mm wide/)).toBeVisible();
  await expect(page.getByText("Set screw (tap Ø2.5)")).toBeVisible();

  await page.getByRole("button", { name: "New Design" }).click();
  await page.getByText("Bearing Housing", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  const style = page.locator("div.grid", { has: page.getByText("Style", { exact: true }) }).locator("select");
  await style.selectOption("pillow_block");
  await expect(page.getByText("v2", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Steps" }).click();
  await expect(page.locator('[data-feature="Base slots"]')).toBeVisible();
});

test("real ISO thread: bolt from plain language, thread feature highlight, simplified drawing note", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("/parts");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("Make an M8 x 30 hex bolt.");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 60_000 });
  await page.getByRole("tab", { name: "Checks" }).click();
  await expect(page.getByText(/Tensile stress area/).first()).toBeVisible();
  await expect(page.getByText(/ISO 68-1 basic profile/)).toBeVisible();
  await page.getByRole("tab", { name: "Steps" }).click();
  await expect(page.locator('[data-feature="Thread"]')).toBeVisible();
  await page.getByRole("tab", { name: "Print", exact: true }).click();
  await expect(page.getByText(/ISO 6410 convention/)).toBeVisible({ timeout: 30_000 });
});

test("belt drive: whole-tooth belt, solved centre distance, motion preview at the right ratio", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("/parts");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("Make a GT2 belt drive with a 20-tooth driver and a 60-tooth driven pulley about 80 mm apart.");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 60_000 });
  await page.getByRole("tab", { name: "Checks" }).click();
  await expect(page.getByText(/closed loops come in whole teeth/)).toBeVisible();
  await page.getByRole("button", { name: "Play motion" }).click();
  await expect(page.getByTestId("motion-rpm")).toHaveText(/Driver pulley 30 rpm · Driven pulley 10 rpm/);
  await expect(page.getByRole("button", { name: "Pause motion" })).toBeVisible();
});

test("assembly: motor mount from plain language, measured mates, exploded view, and a deliberate clash", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("/parts");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("Make a NEMA 17 motor mount assembly with a 4 mm plate and an 8 mm output shaft 60 mm long.");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("tab", { name: "Checks" }).click();
  await expect(page.getByTestId("assembly-interference")).toContainText("No two parts overlap: 36 pairs");
  const mates = page.getByTestId("assembly-mates").locator("tbody tr");
  // 17 mates in 8 rows: the four screws' three mates each hold with the same measurement, so they share rows
  await expect(mates).toHaveCount(8);
  await expect(page.getByTestId("assembly-mates").getByText("✓")).toHaveCount(8);   // every row shows a tick
  await expect(page.getByTestId("assembly-mates")).toContainText("Screws 1 to 4, each through its clearance hole");
  await expect(page.getByTestId("assembly-mates")).toContainText("Screws 1 to 4, each in line with its tapped hole");
  await expect(page.getByTestId("assembly-mates")).toContainText("Ø5.000 in Ø5.150: 0.150 mm diametral clearance");
  await expect(page.getByText("4 × ISO 4762 M3×8").first()).toBeVisible();  // the screws FORGE picked
  // exploded view: the slider is there for an assembly and moves
  const explode = page.getByTestId("explode-slider");
  await explode.fill("1");
  await expect(explode).toHaveValue("1");
  await explode.fill("0");
  // the BOM counts the purchased screws together and lists the motor once
  await page.getByRole("tab", { name: "Print", exact: true }).click();
  await expect(page.getByText("ISO 4762 M3×8 socket head cap screw")).toBeVisible();
  await expect(page.getByText(/NEMA 17 stepper motor/)).toBeVisible();
  // a screw that is too long runs into the motor: found, measured and failed
  await page.getByRole("tab", { name: "Sizes" }).click();
  const len = page.locator("div.grid", { has: page.getByText("Motor screw length", { exact: true }) }).locator("input").first();
  await len.fill("12");
  await len.press("Enter");
  await expect(page.getByText("v2", { exact: true })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("tab", { name: "Checks" }).click();
  await expect(page.getByTestId("assembly-interference")).toContainText("4 overlaps between parts");
  await expect(page.getByTestId("assembly-interference")).toContainText("Motor × Screw 1: 24.41 mm³");
  await expect(page.getByText(/the screw bottoms out before it clamps/)).toBeVisible();
});

test("sheet metal: bracket from plain language, flat pattern, verified DXF export", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("/parts");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("Make a sheet metal bracket from 2 mm aluminium, 40 mm and 30 mm flanges, 50 mm wide, with two M4 holes in each flange.");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("tab", { name: "Checks" }).click();
  // L = 40 + 30 − BD, BD = 2·(2+2) − (π/2)·(2 + 0.44·2) = 3.476
  await expect(page.getByText(/L = 40 \+ 30 − 3\.476 = 66\.524 mm/)).toBeVisible();
  await page.getByRole("tab", { name: "Print", exact: true }).click();
  const flat = page.getByTestId("flat-pattern");
  await expect(flat).toContainText("66.52 × 50.0 mm");
  await expect(flat.locator("svg circle")).toHaveCount(4);
  await page.getByRole("button", { name: "Export" }).click();
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: /DXF flat pattern/ }).click()]);
  expect(download.suggestedFilename()).toMatch(/_flat\.dxf$/);
  await expect(page.getByText(/read back: 66\.52 × 50\.00 mm, 4 holes, 1 bend line/)).toBeVisible();
});

test("snap-fit strain, an ISO 286 fit lookup, and a hinge with measured clearances", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("/parts");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("Make a snap-fit clip 20 mm long, 2 mm thick and 8 mm wide with a 1.5 mm hook in PETG.");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("tab", { name: "Checks" }).click();
  await expect(page.getByText(/ε = 1\.5 × 2 × 1\.5 \/ 20² = 1\.12 %, within PETG's 2\.38 %/)).toBeVisible();
  await expect(page.getByText(/P = 6\.30 N/)).toBeVisible();
  // the ISO 286 lookup lives in the same tab
  const fit = page.getByTestId("fit-advisor");
  await fit.getByLabel("ISO 286 fit").fill("40 H7/p6");
  await fit.getByRole("button", { name: "Look up" }).click();
  await expect(page.getByTestId("fit-result")).toContainText("interference fit");
  await expect(page.getByTestId("fit-result")).toContainText("40.026 to 40.042 mm");
  await expect(page.getByTestId("fit-result")).toContainText("1 to 42 µm");
  await fit.getByLabel("ISO 286 fit").fill("25 H7/z6");
  await fit.getByRole("button", { name: "Look up" }).click();
  await expect(page.getByTestId("fit-error")).toContainText("isn't tabulated");

  await page.getByRole("button", { name: "New Design" }).click();
  const p2 = page.getByPlaceholder(/Say what you want to make/).first();
  await p2.fill("Make a hinge 40 mm long with 25 mm leaves, 3 mm thick, 5 knuckles and a 3 mm pin.");
  await p2.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("tab", { name: "Checks" }).click();
  await expect(page.getByTestId("assembly-interference")).toContainText("No two parts overlap: 3 pairs");
  await expect(page.getByTestId("assembly-mates")).toContainText("smallest gap 0.3000 mm");
  await expect(page.getByText(/4 shear planes/)).toBeVisible();
});

test("inch and fine threads: a 1/4-20 UNC bolt from plain language, then an M8×1 from the size menu", async ({ page }) => {
  test.setTimeout(150_000);
  await page.goto("/parts");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("Make a 1/4-20 bolt 1 inch long");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 60_000 });
  await page.getByRole("tab", { name: "Checks" }).click();
  await expect(page.getByText("1/4-20 UNC (UNC)")).toBeVisible();
  await expect(page.getByText(/1\.27 mm \(20 threads per inch\)/)).toBeVisible();
  await expect(page.getByText(/ASME B1\.1 basic profile/)).toBeVisible();
  await page.getByRole("tab", { name: "Sizes" }).click();
  const size = page.locator("div.grid", { has: page.getByText("Thread size", { exact: true }) }).locator("select");
  await expect(size.locator("option", { hasText: "1/4-20 UNC" })).toHaveCount(1);
  await size.selectOption({ label: "M8×1" });
  await expect(page.getByText("v2", { exact: true })).toBeVisible({ timeout: 60_000 });
  await page.getByRole("tab", { name: "Checks" }).click();
  await expect(page.getByText("M8×1 (ISO fine)")).toBeVisible();
});

test("standoff from plain language: the template parses its own phrases", async ({ page }) => {
  await page.goto("/parts");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("male-female M4 standoff 12 mm long");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("tab", { name: "Steps" }).click();
  await expect(page.locator('[data-feature="Stud"]')).toBeVisible();
  await expect(page.locator('[data-feature="Body"]')).toContainText("hex 7 mm A/F × 12 mm");
  await page.getByRole("tab", { name: "Checks" }).click();
  await expect(page.getByText(/Ø3\.3 is the tap-drill size for M4×0\.7/)).toBeVisible();
});

test("STEP import: a motor's bolt pattern is recognised and a plate is designed to fit it", async ({ page }) => {
  test.setTimeout(120_000);
  // the file to import: a NEMA 17 motor exported by FORGE itself, so its holes are known exactly
  const exported = await page.request.post("/api/export/step?component=Motor", { data: { spec: { template: "motor_mount" } } });
  expect(exported.ok()).toBeTruthy();
  await page.goto("/parts");
  await page.getByTestId("step-file").setInputFiles({ name: "nema17.step", mimeType: "model/step", buffer: await exported.body() });
  const result = page.getByTestId("step-result");
  await expect(result).toContainText("4 × Ø3 holes on a 31 mm square", { timeout: 60_000 });
  await expect(result).toContainText("blind 4.50 mm");
  await expect(result).toContainText("Found 4 round holes and 1 round boss");
  await expect(result).toContainText("Ø22 boss stands 2 mm out of the mounting face");
  await expect(page.getByTestId("step-checks")).toContainText("Plate 44.6 × 44.6 × 5 mm, measured against the imported solid: no overlap, seated on the face, all 4 holes in line.");
  // overrule the inferred screw: M4 gives Ø4.5 clearance holes, still measured against the part
  await page.getByTestId("step-screw").selectOption("m4");
  await expect(result).toContainText("M4 as requested; the plate gets Ø4.5 clearance holes", { timeout: 60_000 });
  await expect(page.getByTestId("step-checks")).toContainText("no overlap, seated on the face, all 4 holes in line.");
  await page.getByTestId("step-screw").selectOption("");
  await expect(result).toContainText("Ø3.4 clearance holes", { timeout: 60_000 });
  await expect(page.getByTestId("step-checks")).toContainText("Plate 44.6 × 44.6 × 5 mm");
  await page.getByTestId("step-build").click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("reference-toggle")).toContainText("Show the imported part (nema17.step)");
  await expect(page.getByText(/Imported nema17\.step: 4 round holes, 4 × Ø3 holes on a 31 mm square \(blind, 4\.50 mm deep\)/)).toBeVisible();
  await expect(page.getByText("STEP import · OpenCascade")).toBeVisible();
  await page.getByRole("tab", { name: "Checks" }).click();
  await expect(page.getByText("44.60 × 44.60 × 5.00")).toBeVisible();
  // a file that isn't STEP is refused with a reason
  await page.getByRole("button", { name: "New Design" }).click();
  await page.getByTestId("step-file").setInputFiles({ name: "notes.step", mimeType: "text/plain", buffer: Buffer.from("hello") });
  await expect(page.getByTestId("step-error")).toContainText("doesn't look like a STEP file");
});
