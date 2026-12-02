/**
 * CREW-UI-01 (#519): Crew chat is usable at 390px. Rails sit behind labelled
 * drawers. Composer stays in view (100dvh). No horizontal scroll.
 */
import { test, expect } from "@playwright/test";

test("chat is usable at phone width", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.waitForFunction(() => {
    const t = document.getElementById("spaceTitle")?.textContent || "";
    return t.length > 0 && t !== "Select a space";
  });
  const chat = page.locator("#input");
  const box = await chat.boundingBox();
  expect(box).toBeTruthy();
  expect(box!.width).toBeGreaterThanOrEqual(330);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
    ),
  ).toBe(true);
  for (const id of ["#openSpacesDrawer", "#openWorkDrawer", "#shellMenu"]) {
    await page.locator(id).click();
    await expect(page.locator('[data-drawer-open="true"]')).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.locator('[data-drawer-open="true"]')).toHaveCount(0);
  }
  for (const b of await page.locator("button:visible").all()) {
    const r = await b.boundingBox();
    expect(r).toBeTruthy();
    expect(Math.min(r!.width, r!.height)).toBeGreaterThanOrEqual(44);
  }
});
