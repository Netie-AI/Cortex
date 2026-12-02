/**
 * CREW-UI-05 (#523): every Crew control does something real.
 *
 * Run (venv python on PATH, Chromium installed):
 *   PYTHON=/path/to/venv/bin/python npx playwright test
 *
 * Against a Crew started with no provider and no engine (this config uses
 * tests/ui/start_crew.py: CREW_OPENVAULT=0, closed ports, scratch data dir).
 */
import { test, expect, type Page, type Request } from "@playwright/test";

type Row = {
  sel: string;
  /** Effect issues the click itself (needs a request listener first). */
  selfClick?: boolean;
  setup?: (page: Page) => Promise<void>;
  effect: (page: Page) => Promise<void>;
};

async function ready(page: Page): Promise<void> {
  await page.goto("/");
  await page.waitForFunction(() => {
    const t = document.getElementById("spaceTitle")?.textContent || "";
    return t.length > 0 && t !== "Select a space";
  });
}

async function toastHas(page: Page, re: RegExp): Promise<void> {
  await expect(page.locator("#toasts .toast").filter({ hasText: re })).toBeVisible();
}

function watch(page: Page): string[] {
  const seen: string[] = [];
  page.on("request", (r: Request) => {
    try {
      seen.push(r.method() + " " + new URL(r.url()).pathname);
    } catch {
      /* ignore */
    }
  });
  return seen;
}

async function clickNav(page: Page, id: string): Promise<void> {
  await page.locator(`[data-nav=${id}]`).first().click();
}

/** Hidden controls have no layout box; Playwright force still refuses them. */
async function fire(page: Page, sel: string): Promise<void> {
  await page.locator(sel).first().evaluate((el: HTMLElement) => el.click());
}

const rows: Row[] = [
  {
    sel: "#openSettings",
    effect: async (p) => expect(p.locator("#settings")).toBeVisible(),
  },
  {
    sel: "#closeSettings",
    setup: async (p) => {
      await p.locator("#openSettings").click();
    },
    effect: async (p) => expect(p.locator("#settings")).toBeHidden(),
  },
  {
    sel: "#openPlugins",
    effect: async (p) => expect(p.locator("#plugins")).toBeVisible(),
  },
  {
    sel: "#closePlugins",
    setup: async (p) => {
      await p.locator("#openPlugins").click();
    },
    effect: async (p) => expect(p.locator("#plugins")).toBeHidden(),
  },
  {
    sel: "#openSearch",
    effect: async (p) => expect(p.locator("#palette")).toHaveClass(/open/),
  },
  {
    sel: "#openHost",
    effect: async (p) => expect(p.locator("#host")).toBeVisible(),
  },
  {
    sel: "#hostThis",
    selfClick: true,
    setup: async (p) => {
      await p.locator("#openHost").click();
    },
    effect: async (p) => {
      const seen = watch(p);
      await p.locator("#hostThis").click();
      await expect.poll(() => seen.some((s) => s === "POST /crew/computer")).toBeTruthy();
    },
  },
  {
    sel: "#hostOff",
    selfClick: true,
    setup: async (p) => {
      await p.locator("#openHost").click();
    },
    effect: async (p) => {
      const seen = watch(p);
      await p.locator("#hostOff").click();
      await expect.poll(() => seen.some((s) => s === "POST /crew/computer")).toBeTruthy();
      await expect(p.locator("#host")).toBeHidden();
    },
  },
  {
    sel: "#openTeach",
    effect: async (p) => expect(p.locator("#teach")).toBeVisible(),
  },
  {
    sel: "#closeTeach",
    setup: async (p) => {
      await p.locator("#openTeach").click();
    },
    effect: async (p) => expect(p.locator("#teach")).toBeHidden(),
  },
  {
    sel: "#saveSkill",
    selfClick: true,
    setup: async (p) => {
      await p.locator("#openTeach").click();
      await p.locator("#skillName").fill("click-test-skill");
      await p.locator("#skillBody").fill("Goal:\nSteps:\nDo not:\n");
    },
    effect: async (p) => {
      const seen = watch(p);
      await p.locator("#saveSkill").click();
      await expect.poll(() => seen.some((s) => s === "POST /crew/skills")).toBeTruthy();
      await toastHas(p, /Skill saved/);
    },
  },
  {
    sel: "#openVoice",
    selfClick: true,
    effect: async (p) => {
      const seen = watch(p);
      await p.locator("#openVoice").click();
      await expect(p.locator("#voice")).toBeVisible();
      await expect.poll(() => seen.some((s) => s === "GET /crew/voice")).toBeTruthy();
    },
  },
  {
    sel: "#closeVoice",
    setup: async (p) => {
      await p.locator("#openVoice").click();
    },
    effect: async (p) => expect(p.locator("#voice")).toBeHidden(),
  },
  {
    sel: "#tabTickets",
    effect: async (p) => {
      await expect(p.locator("#ticketPane")).toBeVisible();
      await expect(p.locator("#workPane")).toBeHidden();
    },
  },
  {
    sel: "#tabWork",
    setup: async (p) => {
      await p.locator("#tabTickets").click();
    },
    effect: async (p) => {
      await expect(p.locator("#workPane")).toBeVisible();
      await expect(p.locator("#ticketPane")).toBeHidden();
    },
  },
  {
    sel: "#toggleRail",
    effect: async (p) => expect(p.locator("#rail")).toHaveClass(/spaces--shut/),
  },
  {
    sel: "#toggleInsp",
    effect: async (p) => expect(p.locator("#insp")).toHaveClass(/belt--shut/),
  },
  {
    sel: "#toggleActivity",
    effect: async (p) => expect(p.locator("#toggleActivity")).toHaveClass(/on/),
  },
  {
    sel: "#uiBigger",
    selfClick: true,
    effect: async (p) => {
      const before = await p.evaluate(
        () => parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--ui-scale")) || 1,
      );
      await p.locator("#uiBigger").click();
      const after = await p.evaluate(
        () => parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--ui-scale")) || 1,
      );
      expect(after).toBeGreaterThan(before);
    },
  },
  {
    sel: "#uiSmaller",
    selfClick: true,
    effect: async (p) => {
      await p.locator("#uiBigger").click();
      const before = await p.evaluate(
        () => parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--ui-scale")) || 1,
      );
      await p.locator("#uiSmaller").click();
      const after = await p.evaluate(
        () => parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--ui-scale")) || 1,
      );
      expect(after).toBeLessThan(before);
    },
  },
  {
    sel: "#newSpace",
    selfClick: true,
    effect: async (p) => {
      p.once("dialog", (d) => {
        void d.accept("Click test space");
      });
      const seen = watch(p);
      await p.locator("#newSpace").click();
      await expect.poll(() => seen.some((s) => s === "POST /crew/spaces")).toBeTruthy();
      await expect(p.getByRole("heading", { name: "Click test space" })).toBeVisible();
    },
  },
  {
    sel: "#clearChat",
    selfClick: true,
    effect: async (p) => {
      const seen = watch(p);
      await p.locator("#clearChat").click();
      await expect.poll(() => seen.some((s) => s.includes("/clear"))).toBeTruthy();
      await toastHas(p, /Chat cleared/);
    },
  },
  {
    sel: "#send",
    selfClick: true,
    effect: async (p) => {
      const seen = watch(p);
      await p.locator("#send").click();
      await p.waitForTimeout(250);
      expect(seen.some((s) => s.includes("/messages"))).toBeFalsy();
    },
  },
  {
    sel: "#spawnTeammate",
    effect: async (p) => toastHas(p, /Name the teammate/),
  },
  {
    sel: "#assignGo",
    setup: async (p) => {
      await p.locator("#tabTickets").click();
    },
    effect: async (p) => toastHas(p, /Assign needs a brief/),
  },
  {
    sel: "#ticketsScale",
    selfClick: true,
    setup: async (p) => {
      await p.locator("#tabTickets").click();
    },
    effect: async (p) => {
      const seen = watch(p);
      await p.locator("#ticketsScale").click();
      await expect.poll(() => seen.some((s) => s === "POST /crew/tickets/scale")).toBeTruthy();
      await toastHas(p, /./);
    },
  },
  {
    sel: "#memSave",
    selfClick: true,
    effect: async (p) => {
      const seen = watch(p);
      await p.locator("#memSave").click();
      await expect.poll(() => seen.some((s) => s.includes("/memory"))).toBeTruthy();
      await toastHas(p, /./);
    },
  },
  {
    sel: "#memExport",
    selfClick: true,
    effect: async (p) => {
      const [download] = await Promise.all([
        p.waitForEvent("download"),
        p.locator("#memExport").click(),
      ]);
      expect(download.suggestedFilename()).toMatch(/facts/i);
    },
  },
  {
    sel: "#insightsOntology",
    setup: async (p) => clickNav(p, "insights"),
    effect: async (p) => toastHas(p, /Insights needs an intent/),
  },
  {
    sel: "#insightsAsk",
    setup: async (p) => clickNav(p, "insights"),
    effect: async (p) => toastHas(p, /Insights needs an intent/),
  },
  {
    sel: "#insightsGenerate",
    setup: async (p) => clickNav(p, "insights"),
    effect: async (p) => toastHas(p, /Insights needs an intent/),
  },
  {
    sel: "#libertySeek",
    selfClick: true,
    setup: async (p) => clickNav(p, "liberty"),
    effect: async (p) => {
      const seen = watch(p);
      await p.locator("#libertySeek").click();
      await expect.poll(() => seen.some((s) => s === "POST /crew/liberty/seek")).toBeTruthy();
    },
  },
  {
    sel: "#libertyPredict",
    selfClick: true,
    setup: async (p) => clickNav(p, "liberty"),
    effect: async (p) => {
      const seen = watch(p);
      await p.locator("#libertyPredict").click();
      await expect
        .poll(() => seen.some((s) => s === "POST /crew/liberty/predict-goal"))
        .toBeTruthy();
    },
  },
  {
    sel: "#revokeStanding",
    selfClick: true,
    setup: async (p) => {
      await p.locator("#openSettings").click();
    },
    effect: async (p) => {
      const seen = watch(p);
      await p.locator("#revokeStanding").click();
      await expect.poll(() => seen.some((s) => s === "POST /crew/approvals/revoke")).toBeTruthy();
      await toastHas(p, /Standing allowlist revoked/);
    },
  },
  {
    sel: "#saveKeys",
    selfClick: true,
    setup: async (p) => {
      await p.locator("#openSettings").click();
    },
    effect: async (p) => {
      const seen = watch(p);
      await p.locator("#saveKeys").click();
      await expect.poll(() => seen.some((s) => s === "POST /crew/keys")).toBeTruthy();
    },
  },
  {
    sel: "#shellMenu",
    selfClick: true,
    effect: async (p) => {
      await fire(p, "#shellMenu");
      await expect(p.locator("#appshell")).toHaveClass(/appshell--open/);
      await expect(p.locator('[data-drawer-open="true"]')).toBeVisible();
    },
  },
  {
    sel: "#openSpacesDrawer",
    selfClick: true,
    effect: async (p) => {
      await fire(p, "#openSpacesDrawer");
      await expect(p.locator("#rail")).toHaveAttribute("data-drawer-open", "true");
    },
  },
  {
    sel: "#openWorkDrawer",
    selfClick: true,
    effect: async (p) => {
      await fire(p, "#openWorkDrawer");
      await expect(p.locator("#insp")).toHaveAttribute("data-drawer-open", "true");
    },
  },
  {
    sel: "#cancelRun",
    selfClick: true,
    effect: async (p) => {
      const seen = watch(p);
      await fire(p, "#cancelRun");
      await p.waitForTimeout(200);
      expect(seen.some((s) => s.includes("/cancel"))).toBeFalsy();
    },
  },
  {
    sel: "#jump",
    selfClick: true,
    effect: async (p) => {
      await fire(p, "#jump");
      await expect(p.locator("#jump")).toBeHidden();
    },
  },
  {
    sel: "#takeoverDone",
    selfClick: true,
    effect: async (p) => {
      const seen = watch(p);
      await fire(p, "#takeoverDone");
      await p.waitForTimeout(200);
      expect(seen.some((s) => s.includes("/confirms"))).toBeFalsy();
    },
  },
  {
    sel: "#takeoverApprove",
    selfClick: true,
    effect: async (p) => {
      const seen = watch(p);
      await fire(p, "#takeoverApprove");
      await p.waitForTimeout(200);
      expect(seen.some((s) => s.includes("/confirms"))).toBeFalsy();
    },
  },
  {
    sel: "#takeoverDeny",
    selfClick: true,
    effect: async (p) => {
      const seen = watch(p);
      await fire(p, "#takeoverDeny");
      await p.waitForTimeout(200);
      expect(seen.some((s) => s.includes("/confirms"))).toBeFalsy();
    },
  },
  {
    sel: "[data-nav=home]",
    effect: async (p) => {
      await expect(p.locator("#plane-home")).toHaveClass(/on/);
      await expect(p).toHaveURL(/#\/home/);
    },
  },
  {
    sel: "[data-nav=crew]",
    setup: async (p) => clickNav(p, "home"),
    effect: async (p) => {
      await expect(p.locator("#plane-crew")).toHaveClass(/on/);
      await expect(p).toHaveURL(/#\/crew/);
    },
  },
  {
    sel: "[data-nav=agents]",
    effect: async (p) => {
      await expect(p.locator("#plane-crew")).toHaveClass(/on/);
      await expect(p.locator("#insp")).toHaveClass(/belt--pinned/);
      await expect(p).toHaveURL(/#\/agents/);
    },
  },
  {
    sel: "[data-nav=control]",
    effect: async (p) => {
      await expect(p.locator("#plane-control")).toHaveClass(/on/);
      await expect(p).toHaveURL(/control|#control/);
    },
  },
  {
    sel: "[data-nav=apps]",
    effect: async (p) => {
      await expect(p.locator("#plane-apps")).toHaveClass(/on/);
      await expect(p).toHaveURL(/#\/apps/);
    },
  },
  {
    sel: "[data-nav=audit]",
    effect: async (p) => {
      await expect(p.locator("#plane-audit")).toHaveClass(/on/);
      await expect(p).toHaveURL(/#\/audit/);
    },
  },
  {
    sel: "[data-nav=assign]",
    effect: async (p) => {
      await expect(p.locator("#ticketPane")).toBeVisible();
      await expect(p).toHaveURL(/#\/assign/);
    },
  },
  {
    sel: "[data-nav=insights]",
    effect: async (p) => {
      await expect(p.locator("#plane-insights")).toHaveClass(/on/);
      await expect(p).toHaveURL(/#\/insights/);
    },
  },
  {
    sel: "[data-nav=liberty]",
    effect: async (p) => {
      await expect(p.locator("#plane-liberty")).toHaveClass(/on/);
      await expect(p).toHaveURL(/#\/liberty/);
    },
  },
  {
    sel: "[data-nav=memory]",
    effect: async (p) => {
      await expect(p.locator("#memoryPanel")).toHaveClass(/block--focus/);
      await expect(p).toHaveURL(/#\/memory/);
    },
  },
  {
    sel: "[data-nav=settings]",
    effect: async (p) => {
      await expect(p.locator("#settings")).toBeVisible();
      await expect(p).toHaveURL(/#\/settings/);
    },
  },
  {
    sel: "[data-scope=user]",
    effect: async (p) => expect(p.locator("[data-scope=user]")).toHaveClass(/on/),
  },
  {
    sel: "[data-scope=agent]",
    effect: async (p) => expect(p.locator("[data-scope=agent]")).toHaveClass(/on/),
  },
  {
    sel: "[data-scope=run]",
    effect: async (p) => expect(p.locator("[data-scope=run]")).toHaveClass(/on/),
  },
  {
    sel: "[data-scope=space]",
    setup: async (p) => {
      await p.locator("[data-scope=user]").click();
    },
    effect: async (p) => expect(p.locator("[data-scope=space]")).toHaveClass(/on/),
  },
  {
    sel: "[data-open=iframe]",
    setup: async (p) => clickNav(p, "apps"),
    effect: async (p) => expect(p.locator("#appFrame")).toBeVisible(),
  },
  {
    sel: "[data-open=panel]",
    setup: async (p) => clickNav(p, "apps"),
    effect: async (p) => expect(p.locator("#appFrame")).toBeVisible(),
  },
  {
    sel: "[data-open=deep-link]",
    selfClick: true,
    setup: async (p) => {
      await clickNav(p, "apps");
      await p.evaluate(() => {
        (window as Window & { __crewOpened?: string }).__crewOpened = "";
        window.open = ((url?: string | URL) => {
          (window as Window & { __crewOpened?: string }).__crewOpened = String(url || "");
          return null;
        }) as typeof window.open;
      });
    },
    effect: async (p) => {
      await p.locator("[data-open=deep-link]").first().click();
      await expect
        .poll(async () =>
          p.evaluate(
            () => (window as Window & { __crewOpened?: string }).__crewOpened || "",
          ),
        )
        .not.toBe("");
    },
  },
];

test("table covers every button id after boot", async ({ page }) => {
  await ready(page);
  const ids = await page
    .locator("button[id]")
    .evaluateAll((els) => els.map((e) => "#" + (e as HTMLElement).id));
  const sels = rows.map((r) => r.sel);
  for (const id of ids) expect(sels, "missing row for " + id).toContain(id);
});

for (const row of rows) {
  test(`click ${row.sel}`, async ({ page }) => {
    await ready(page);
    if (row.setup) await row.setup(page);
    if (!row.selfClick) {
      await page.locator(row.sel).first().click();
    }
    await row.effect(page);
  });
}
