/**
 * CREW-UI-03 (#521): every visible control has a plain accessible name.
 * Fold hides the spaces rail. Empty send tells the person to type first.
 */
import { test, expect } from "@playwright/test";

test("every control has an accessible name and no bare glyph labels", async ({ page }) => {
  await page.goto("/");
  await page.waitForFunction(() => {
    const t = document.getElementById("spaceTitle")?.textContent || "";
    return t.length > 0 && t !== "Select a space";
  });
  for (const b of await page.locator("button:visible").all()) {
    const name = await b.evaluate((e) => (e.getAttribute("aria-label") || e.textContent || "").trim());
    expect(name.length).toBeGreaterThan(1);
  }
  await page.locator("#toggleRail").click();
  await expect(page.locator("#rail")).toBeHidden();
  await page.locator("#toggleRail").click();
  await expect(page.locator("#rail")).toBeVisible();
  await page.locator("#send").click();
  await expect(page.getByText("Type a message first")).toBeVisible();
  await page.locator("[data-nav=liberty]").first().click();
  await expect(page.getByRole("heading", { name: "Goals" })).toBeVisible();
  await expect(page.getByText("Ask for a goal and see the next predicted step")).toBeVisible();
  await expect(page.getByText("G2.1 governed proactive seek")).toHaveCount(0);
});
