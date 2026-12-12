/**
 * CREW-UI-03 (#521): every visible control has a plain accessible name.
 * Fold hides the spaces rail on desktop. Empty send tells the person to type first.
 */
import { test, expect } from "@playwright/test";
import { ready, fire } from "./helpers";

test("every control has an accessible name and no bare glyph labels", async ({ page }) => {
  await ready(page);
  for (const b of await page.locator("button:visible").all()) {
    const name = await b.evaluate((e) => (e.getAttribute("aria-label") || e.textContent || "").trim());
    expect(name.length).toBeGreaterThan(1);
  }
  const phone = (page.viewportSize()?.width || 1280) <= 720;
  if (phone) {
    await page.locator("#openSpacesDrawer").click();
    await expect(page.locator("#rail")).toHaveAttribute("data-drawer-open", "true");
    await page.keyboard.press("Escape");
    await expect(page.locator('[data-drawer-open="true"]')).toHaveCount(0);
  } else {
    await page.locator("#toggleRail").click();
    await expect(page.locator("#rail")).toBeHidden();
    await page.locator("#toggleRail").click();
    await expect(page.locator("#rail")).toBeVisible();
  }
  await fire(page, "#send");
  await expect(page.getByText("Type a message first")).toBeVisible();
  await fire(page, "[data-nav=liberty]");
  await expect(page.getByRole("heading", { name: "Goals" })).toBeVisible();
  await expect(page.getByText("Ask for a goal and see the next predicted step")).toBeVisible();
  await expect(page.getByText("G2.1 governed proactive seek")).toHaveCount(0);
});
