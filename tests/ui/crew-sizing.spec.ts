/**
 * CREW-UI-02 (#520): one control-height scale and a 12px type floor.
 * Desktop project: height >= 32, font >= 12, memBody is not white.
 * Touch project (hasTouch, 390x844): visible controls height >= 44.
 */
import { test, expect } from "@playwright/test";

test("controls meet the size scale", async ({ page }, info) => {
  await page.goto("/");
  await page.waitForFunction(() => {
    const t = document.getElementById("spaceTitle")?.textContent || "";
    return t.length > 0 && t !== "Select a space";
  });
  const minH = info.project.name === "touch" ? 44 : 32;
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
