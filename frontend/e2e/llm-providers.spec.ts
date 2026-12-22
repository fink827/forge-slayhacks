import { expect, test, type Page } from "@playwright/test";

// Settings → AI interpreter: choosing a provider, pasting a key, the "checked / rejected" feedback
// and the chat naming the model that read the request. No real provider is called: the first two
// tests need no network (the key shape is refused by FORGE's server); the last needs the stub
// provider (e2e/stub-openai.mjs) set as the server's own endpoint and is skipped otherwise.

/** Opens Settings and returns the visible sidebar (below 1024 px it is a drawer, and the page
 *  also holds the hidden desktop copy). */
async function openSettings(page: Page) {
  await page.goto("/parts");
  const menu = page.getByRole("button", { name: "Open menu" });
  if (await menu.isVisible()) await menu.click();
  // the sidebar (the Assistant panel is an <aside> too, and shows the same form when keyless)
  const side = page.locator("aside").filter({ visible: true }).filter({ has: page.getByRole("button", { name: "Settings" }) });
  await side.getByRole("button", { name: "Settings" }).click();
  await expect(side.getByText("AI interpreter", { exact: true })).toBeVisible();
  return side;
}

test("a keyless site defaults the provider choice to the free Gemini option and keeps every provider", async ({ page, request }) => {
  const llm = (await (await request.get("/api/health")).json()).llm;
  test.skip(llm.configured || !llm.providers?.some((x: { id: string }) => x.id === "gemini"), "needs a keyless backend that accepts Gemini keys");
  const side = await openSettings(page);
  const pick = side.getByTestId("llm-provider");
  await expect(pick).toHaveValue("gemini");
  await expect(side.getByTestId("llm-free-tier")).toContainText("improve its products");
  await expect(pick.locator("option")).toHaveCount(llm.providers.length);
});

for (const width of [1440, 390]) {
  test(`settings at ${width} px: each free provider says what its free tier means, and a wrong-shaped key is refused`, async ({ page }) => {
    await page.setViewportSize({ width, height: width > 500 ? 900 : 844 });
    const side = await openSettings(page);
    const pick = side.getByTestId("llm-provider");
    await expect(pick.locator("option")).toContainText(["Anthropic Claude (paid)", "Google Gemini (free tier)", "Groq (free tier)", "OpenRouter (free tier)"]);

    await pick.selectOption("gemini");
    await expect(side.getByTestId("llm-free-tier")).toContainText("improve its products");
    await expect(side.getByRole("link", { name: "Google Gemini API key" })).toHaveAttribute("href", "https://aistudio.google.com/apikey");
    await pick.selectOption("openrouter");
    await expect(side.getByTestId("llm-free-tier")).toContainText("50 a day");
    await pick.selectOption("groq");
    await expect(side.getByTestId("llm-free-tier")).toContainText("tokens");
    const key = side.getByLabel("Groq API key");
    await expect(key).toHaveAttribute("placeholder", "gsk_…");
    await key.fill("hunter2");
    await side.getByRole("button", { name: "Use", exact: true }).click();
    await expect(side.getByText("That doesn't look like a Groq API key (expected gsk_…).")).toBeVisible();
    await expect(page.getByText("Your key is active")).toHaveCount(0);
    const box = await pick.boundingBox();
    expect(box!.x + box!.width).toBeLessThanOrEqual(width);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

test("stub provider: a rejected key, then a checked key, and the chat names the model that read the request", async ({ page, request }) => {
  const llm = (await (await request.get("/api/health")).json()).llm;
  test.skip(llm.server_provider !== "custom" || llm.server_model !== "stub-model",
    "needs the backend started with FORGE_LLM_BASE_URL pointing at e2e/stub-openai.mjs and FORGE_LLM_MODEL=stub-model");
  await openSettings(page);
  await expect(page.getByText("This server runs its own model (stub-model).")).toBeVisible();
  const pick = page.getByTestId("llm-provider");
  await pick.selectOption("custom");
  await expect(page.getByTestId("llm-free-tier")).toContainText("nothing is sent to a hosted provider");

  const key = page.getByLabel("This server's model API key");
  await key.fill("stub-bad-key-0001");
  await page.getByRole("button", { name: "Use", exact: true }).click();
  await expect(page.getByText("This server's model rejected this key.")).toBeVisible();
  await expect(page.getByText("Your key is active")).toHaveCount(0);

  await pick.selectOption("custom");
  await key.fill("stub-good-key-0001");
  await page.getByRole("button", { name: "Use", exact: true }).click();
  await expect(page.getByText("Key works — stub-model available.")).toBeVisible();
  await expect(page.getByTestId("llm-active-provider")).toHaveText("This server's model · stub-model");
  await expect(page.getByText("Ready · This server's model (your key)")).toBeVisible();

  await page.getByRole("button", { name: "Projects" }).click();
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("a 72 mm wheel");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible();
  await expect(page.getByText("Stub provider: a 72 mm wheel (scripted reply, not a model).")).toBeVisible();
  await expect(page.getByText("This server's model · stub-model · your key")).toBeVisible();
  await expect(page.getByText("X 72.00 mm")).toBeVisible();
});

test("stub provider: “Design it for me” shows the model's steps, saves a version and lets FORGE judge it", async ({ page, request }) => {
  const llm = (await (await request.get("/api/health")).json()).llm;
  test.skip(llm.server_provider !== "custom" || llm.server_model !== "stub-model", "needs the stub provider (see above)");
  await openSettings(page);
  await page.getByTestId("llm-provider").selectOption("custom");
  await page.getByLabel("This server's model API key").fill("stub-good-key-0001");
  await page.getByRole("button", { name: "Use", exact: true }).click();
  await expect(page.getByText("Key works — stub-model available.")).toBeVisible();
  await page.getByRole("button", { name: "Templates" }).click();
  await page.getByRole("button", { name: /L-Bracket/ }).first().click();
  await expect(page.getByText(/^X \d+\.\d+ mm$/)).toBeVisible({ timeout: 30_000 }); // built
  await page.getByRole("tab", { name: "Goals" }).click();
  await page.getByLabel("What must this part do?").fill("weigh under 8 g");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByTestId("req-headline")).toHaveText("0 of 1 met", { timeout: 30_000 });
  await page.getByTestId("agent-start").click();
  await expect(page.getByTestId("agent-status")).toHaveText("Saved as v2", { timeout: 60_000 });
  await expect(page.getByTestId("agent-step")).toHaveCount(2);
  await expect(page.getByTestId("agent-card")).toContainText("AI model (your key: This server's model)");
  await expect(page.getByTestId("agent-check")).toContainText("Checked by FORGE: 1 of 1 met");
  await expect(page.getByTestId("agent-unknown")).toContainText("99.9 kg");
  await expect(page.getByTestId("req-headline")).toHaveText("1 of 1 met");
});
