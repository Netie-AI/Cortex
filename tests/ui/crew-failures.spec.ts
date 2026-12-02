/**
 * CREW-UI-04 (#522): failing and disabled Crew controls say what to do.
 */
import { test, expect } from "@playwright/test";

test("save fact explains itself", async ({ page }) => {
  await page.goto("/");
  await page.waitForFunction(() => {
    const t = document.getElementById("spaceTitle")?.textContent || "";
    return t.length > 0 && t !== "Select a space";
  });
  await page.locator("#memSave").click();
  await expect(page.locator('[data-field-error="memName"]')).toHaveText(/name/i);
  await page.locator("#memName").fill("color");
  await page.locator("#memBody").fill("blue");
  await page.locator("#memSave").click();
  await expect(page.getByText("Saved to space collection.")).toBeVisible();
});

test("scale with nothing ready says so", async ({ page }) => {
  await page.goto("/");
  await page.waitForFunction(() => {
    const t = document.getElementById("spaceTitle")?.textContent || "";
    return t.length > 0 && t !== "Select a space";
  });
  await page.locator("#tabTickets").click();
  await page.locator("#ticketsScale").click();
  await expect(page.getByText(/No tickets are ready/)).toBeVisible();
});

test("disabled provider pin states its reason", async ({ page }) => {
  await page.goto("/");
  await page.waitForFunction(() => {
    const t = document.getElementById("spaceTitle")?.textContent || "";
    return t.length > 0 && t !== "Select a space";
  });
  await page.locator("#openSettings").click();
  const pins = page.locator(".chain-pick:disabled");
  await expect(pins.first()).toBeVisible();
  for (const b of await pins.all()) {
    await expect(b.locator("xpath=following-sibling::*[1]")).toContainText(/key|add/i);
  }
});
