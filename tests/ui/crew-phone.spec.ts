/**
 * CREW-UI-01 (#519): Crew chat is usable at 390px. Rails sit behind labelled
 * drawers. Composer stays in view (100dvh). No horizontal scroll.
 */
import { test, expect } from "@playwright/test";
import { ready, fire, assertFriendlyErrors } from "./helpers";

test("chat is usable at phone width", async ({ page }) => {
  test.skip((page.viewportSize()?.width || 1280) > 720, "phone layout only");
  await page.setViewportSize({ width: 390, height: 844 });
  await ready(page);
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
  // Tapping outside a drawer (on the mask, away from the drawer edge) closes it.
  for (const [id, x] of [["#openSpacesDrawer", 375], ["#openWorkDrawer", 15], ["#shellMenu", 375]] as const) {
    await page.locator(id).click();
    await expect(page.locator('[data-drawer-open="true"]')).toBeVisible();
    await expect(page.locator("#drawerMask")).toBeVisible();
    await page.mouse.click(x, 420);
    await expect(page.locator('[data-drawer-open="true"]')).toHaveCount(0);
    await expect(page.locator("#drawerMask")).toBeHidden();
  }
  for (const b of await page.locator("button:visible").all()) {
    const r = await b.boundingBox();
    expect(r).toBeTruthy();
    expect(Math.min(r!.width, r!.height)).toBeGreaterThanOrEqual(44);
  }
  await fire(page, "#send");
  await expect(page.getByText("Type a message first")).toBeVisible();
  await assertFriendlyErrors(page);
});
