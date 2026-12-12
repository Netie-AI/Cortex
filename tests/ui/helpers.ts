import { expect, type Page } from "@playwright/test";

export async function ready(page: Page): Promise<void> {
  await page.goto("/");
  await page.waitForFunction(() => {
    const t = document.getElementById("spaceTitle")?.textContent || "";
    return t.length > 0 && t !== "Select a space";
  });
  await page.waitForSelector("[data-open=panel]", { state: "attached" });
}

/** Hidden / off-canvas controls still need a real click (drawers at 390px). */
export async function fire(page: Page, sel: string): Promise<void> {
  await page.locator(sel).first().evaluate((el: HTMLElement) => el.click());
}

export async function assertFriendlyErrors(page: Page): Promise<void> {
  const toasts = await page.locator("#toasts .toast").allTextContents();
  for (const t of toasts) {
    expect(t, "raw toast: " + t).not.toMatch(/HTTP \d{3}/);
    expect(t, "raw toast: " + t).not.toMatch(/Internal Server Error/i);
    expect(t, "raw toast: " + t).not.toMatch(/Traceback/i);
    expect(t, "raw toast: " + t).not.toMatch(/TypeError/i);
  }
  const notice = page.locator("#crewNoticeText");
  if (await notice.isVisible()) {
    const text = (await notice.textContent()) || "";
    expect(text).not.toMatch(/HTTP \d{3}/);
    expect(text).not.toMatch(/Internal Server Error/i);
  }
}

export function isPhone(page: Page): boolean {
  return (page.viewportSize()?.width || 1280) <= 720;
}
