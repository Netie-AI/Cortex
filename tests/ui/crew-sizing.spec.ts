/**
 * CREW-UI-02 (#520): one control-height scale and a 12px type floor.
 * Desktop 1280: height >= 32, font >= 12, memBody is not white.
 * Phone 390 / touch: visible controls height >= 44.
 */
import { test, expect } from "@playwright/test";
import { ready } from "./helpers";

test("controls meet the size scale", async ({ page }) => {
  await ready(page);
  const wide = (page.viewportSize()?.width || 1280) > 720;
  const minH = wide ? 32 : 44;
  for (const b of await page.locator("button:visible, select:visible, input:visible, textarea:visible").all()) {
    const hint = await b.evaluate((e) => e.outerHTML.slice(0, 80));
    const r = await b.boundingBox();
    expect(r, hint).toBeTruthy();
    expect(r!.height, hint).toBeGreaterThanOrEqual(minH);
    const fs = await b.evaluate((e) => parseFloat(getComputedStyle(e).fontSize));
    expect(fs, hint).toBeGreaterThanOrEqual(12);
  }
  const bg = await page.locator("#memBody").evaluate((e) => getComputedStyle(e).backgroundColor);
  expect(bg).not.toBe("rgb(255, 255, 255)");
});
