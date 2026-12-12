/**
 * CREW-UI-04 (#522): failing and disabled Crew controls say what to do.
 */
import { test, expect } from "@playwright/test";
import { ready, fire, assertFriendlyErrors, isPhone } from "./helpers";

test("save fact explains itself", async ({ page }) => {
  await ready(page);
  if (isPhone(page)) await page.locator("#openWorkDrawer").click();
  await fire(page, "#memSave");
  await expect(page.locator('[data-field-error="memName"]')).toHaveText(/name/i);
  await page.locator("#memName").fill("color");
  await page.locator("#memBody").fill("blue");
  await fire(page, "#memSave");
  await expect(page.getByText("Saved to space collection.")).toBeVisible();
  await assertFriendlyErrors(page);
});

test("scale with nothing ready says so", async ({ page }) => {
  await ready(page);
  if (isPhone(page)) await page.locator("#openWorkDrawer").click();
  await fire(page, "#tabTickets");
  await fire(page, "#ticketsScale");
  await expect(page.getByText(/No tickets are ready/)).toBeVisible();
  await assertFriendlyErrors(page);
});

test("disabled provider pin states its reason", async ({ page }) => {
  await ready(page);
  await fire(page, "#openSettings");
  const pins = page.locator(".chain-pick:disabled");
  await expect(pins.first()).toBeVisible();
  for (const b of await pins.all()) {
    await expect(b.locator("xpath=following-sibling::*[1]")).toContainText(/key|add/i);
  }
  await assertFriendlyErrors(page);
});

test("send error offers retry", async ({ page }) => {
  await ready(page);
  await page.locator("#input").fill("ping");
  await page.route("**/crew/spaces/**/messages", (route) =>
    route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({ detail: "upstream down" }),
    }),
  );
  await fire(page, "#send");
  await expect(page.locator("#crewNotice")).toBeVisible();
  await expect(page.locator("#crewNoticeText")).toContainText(/Something went wrong|Copy this id/);
  await expect(page.locator("#crewNoticeRetry")).toBeVisible();
  await assertFriendlyErrors(page);
});
