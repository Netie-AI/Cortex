// Drives Ask in a real browser for test_crew_ask_ui.py: node crew_ask_ui.cjs '<json>'. Prints one JSON line with what a person would see.
const at = JSON.parse(process.argv[2]), { chromium } = require(at.playwright);
const QUESTION = "Compare these three supplier quotes: price, delivery and payment terms";
(async () => {
  const b = await chromium.launch({ executablePath: at.chromium, args: ["--no-sandbox", "--disable-gpu", "--no-proxy-server"] });
  const errors = [], outside = [], open = async (width = 1366, height = 860, more = {}) => {
    const c = await b.newContext({ viewport: { width, height }, reducedMotion: "reduce", ...more }); await c.addCookies(at.cookies);
    const p = await c.newPage(); p.on("pageerror", (e) => errors.push(String(e))); p.on("request", (r) => { if (!r.url().startsWith(at.base) && !/^(data|blob):/.test(r.url())) outside.push(r.url()); }); p.setDefaultTimeout(20000); return p;
  };
  const go = async (p, to) => { await p.goto(at.base + "/app#/" + to); await p.waitForSelector(".page--ask"); };
  const add = async (p, files) => { await p.setInputFiles(".ak-chat input[type=file]", files); await p.waitForFunction((n) => document.querySelectorAll(".ak-file:not(.is-busy)").length >= n, files.length); };
  const ask = async (p, text) => { await p.fill(".ms-write textarea", text); await p.keyboard.press("Enter"); await p.waitForSelector(".ak-live"); await p.waitForSelector(".ak-live", { state: "detached" }); };
  const run = {
    async flow() {
      const p = await open(), out = {}; await go(p, "ask/new"); await p.waitForSelector(".ak-hello"); out.hello = await p.innerText(".ak-hello"); out.top = await p.innerText(".ms-top"); out.web = [await p.isChecked("#akWeb"), await p.innerText(".ak-web")];
      await add(p, at.files); out.chips = await p.locator(".ak-file").allInnerTexts(); await ask(p, QUESTION);
      out.answer = await p.innerText(".ak-a .ms-said__t"); out.marks = await p.locator(".ak-no").evaluateAll((x) => x.map((e) => [e.textContent, e.getAttribute("aria-label"), e.dataset.tip])); out.warn = await p.innerText(".ak-warn");
      out.names = await p.locator(".ak-src").evaluateAll((x) => x.map((e) => e.getAttribute("aria-label")));
      await p.locator(".ak-src").first().press("Enter"); await p.waitForSelector(".ak-side:not([hidden]) .ak-text"); out.side = await p.innerText(".ak-side"); out.lit = await p.locator(".ak-hit").allInnerTexts(); out.focusIn = await p.evaluate(() => !!document.activeElement.closest(".ak-side"));
      await p.keyboard.press("Escape"); out.closed = await p.evaluate(() => [document.querySelector(".ak-side").hidden, document.activeElement.className.includes("ak-src")]);
      await p.locator('.ak-q [aria-label="Change this question"]').focus(); await p.keyboard.press("Enter"); await p.fill(".ak-edit textarea", "Compare them in one line"); await p.keyboard.press("Enter"); await p.waitForSelector(".ak-live"); await p.waitForSelector(".ak-live", { state: "detached" });
      out.versions = await p.innerText(".ak-v"); await p.click('[aria-label="The version before"]'); await p.waitForFunction(() => document.querySelector(".ak-v").innerText.includes("1 of 2")); out.first = await p.innerText(".ak-q .ms-you__b");
      await p.click('.ak-do button:has-text("Make tasks")'); await p.waitForSelector("dialog[open]"); out.sheet = await p.innerText("dialog[open]"); out.tasks = await p.locator("dialog[open] .ak-tasks input.input").evaluateAll((x) => x.map((e) => e.value));
      await p.keyboard.press("Escape"); await p.goto(at.base + "/app#/today"); await p.waitForSelector(".page--today"); out.left = await p.evaluate(() => document.body.dataset.chat || ""); return out;
    },
    async hostile() {   /* a file and an answer full of markup are only words */
      const p = await open(), out = {}; await go(p, "ask/new"); await p.waitForSelector(".ak-hello");
      await p.evaluate(() => { const d = new DataTransfer(); d.items.add(new File(["Price RM 5 <img src=x onerror=window.bad=1> <script>window.bad=1</script>"], "<b>price<b>.txt", { type: "text/plain" })); const el = document.querySelector(".ak-log"); el.dispatchEvent(new DragEvent("dragenter", { bubbles: true, cancelable: true, dataTransfer: d })); window.over = document.querySelector(".ak-chat").classList.contains("is-over"); el.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: d })); });
      await p.waitForSelector(".ak-file:not(.is-busy)"); out.over = await p.evaluate(() => window.over && !document.querySelector(".ak-chat").classList.contains("is-over")); out.chip = await p.innerText(".ak-file b");
      await ask(p, "markup please"); out.answer = await p.innerText(".ak-a .ms-said__t"); await p.click(".ak-file__b"); await p.waitForSelector(".ak-side .ak-text"); out.side = await p.innerText(".ak-side .ak-text"); out.bad = await p.evaluate(() => [window.bad ?? null, document.querySelectorAll(".page--ask img, .page--ask script").length]); return out;
    },
    async sizes() {
      const out = {}; let id = "";
      for (const colorScheme of ["light", "dark"]) for (const [w, h] of [[1440, 900], [1280, 800], [768, 1024], [390, 844]]) {
        const p = await open(w, h, { colorScheme }); await go(p, id ? "ask/" + id : "ask/new"); if (!id) { await p.waitForSelector(".ak-hello"); await add(p, at.files); await ask(p, QUESTION); id = p.url().split("/").pop(); } await p.waitForSelector(".ak-do"); await p.waitForTimeout(150);
        const look = () => p.evaluate(() => {
          const bad = [], seen = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; }; if (document.documentElement.scrollWidth > innerWidth) bad.push("the page is wider than the window");
          for (const e of document.querySelectorAll(".ak-chat *, .ak-side *")) { if (!seen(e) || e.closest(".ms-table, .ak-files, .sr, svg, pre")) continue; const r = e.getBoundingClientRect(), box = e.closest(".ak-side, .ak-chat").getBoundingClientRect(); if (r.right > box.right + 1 || r.left < box.left - 1) bad.push("out of its column: " + e.className); if (e.children.length === 0 && e.tagName !== "TEXTAREA" && e.scrollWidth > e.clientWidth + 2 && getComputedStyle(e).overflow === "visible" && getComputedStyle(e).display !== "inline") bad.push("words cut: " + e.className + e.textContent.slice(0, 30)); }
          const log = document.querySelector(".ms-log").getBoundingClientRect(), foot = document.querySelector(".ak-foot").getBoundingClientRect(); if (seen(document.querySelector(".ak-foot")) && log.bottom > foot.top + 1) bad.push("the writing box lies over the answer");
          for (const e of document.querySelectorAll(".page--ask :is(button, input, textarea, a)")) if (seen(e) && !(e.getAttribute("aria-label") || e.title || e.textContent.trim() || e.labels?.length)) bad.push("no name: " + e.outerHTML.slice(0, 80));
          const col = document.querySelector(".ms-log__in").getBoundingClientRect().width; if (col < 340) bad.push("the answer has only " + col + " px"); return bad;
        });
        const bad = await look(); await p.locator(".ak-src").first().click(); await p.waitForSelector(".ak-side:not([hidden]) .ak-side__b"); await p.waitForTimeout(100); const more = innerSide(await p.evaluate(() => { const s = document.querySelector(".ak-side").getBoundingClientRect(), c = document.querySelector(".ak-chat").getBoundingClientRect(); return { beside: s.left >= c.right - 1, full: s.width >= innerWidth - 1 }; }), w);
        out[`${colorScheme} ${w}`] = [...bad, ...(await look()).filter((x) => !x.startsWith("the answer has")), ...more]; if (at.shots) await p.screenshot({ path: `${at.shots}/ask-ui-${colorScheme}-${w}.png` }); await p.context().close();
      }
      return out;
    },
    async marks() {   /* every reason for a mark, in words and in a table, at two widths in light and dark */
      const out = { seen: {} }; let id = "";
      for (const colorScheme of ["light", "dark"]) for (const [w, h] of [[1440, 900], [390, 844]]) {
        const p = await open(w, h, { colorScheme }); await go(p, id ? "ask/" + id : "ask/new");
        if (!id) {
          await p.waitForSelector(".ak-hello"); await add(p, at.rows); out.chip = await p.innerText('.ak-file:has-text("sales.csv") small'); await ask(p, "Were sales RM 5,000,000?"); id = p.url().split("/").pop();
          out.marks = await p.locator(".ak-no").evaluateAll((x) => x.map((e) => [e.textContent, e.getAttribute("aria-label"), e.className])); out.lines = await p.locator(".ak-a > .ak-warn, .ak-a > .ak-asked").allInnerTexts();
          out.looks = await p.evaluate(() => { const by = (s) => { const c = getComputedStyle(document.querySelector(s)); return [c.backgroundColor, c.textDecorationStyle, c.color]; }; return { asked: by(".ak-no.is-asked"), wrong: by(".ak-no:not(.is-asked)"), plain: getComputedStyle(document.querySelector(".ak-a .ms-said__t")).color }; });
          await p.click('.ak-file:has-text("sales.csv") .ak-file__b'); await p.waitForSelector(".ak-side .ak-asked"); out.card = await p.innerText(".ak-side"); await p.keyboard.press("Escape"); await p.click('label[for="akWeb"]'); out.web = await p.innerText(".ak-web");
        }
        await p.waitForSelector(".ak-do"); await p.waitForTimeout(150); out.seen[`${colorScheme} ${w}`] = await p.evaluate(() => [document.documentElement.scrollWidth <= innerWidth, document.querySelectorAll(".ak-no").length, [...document.querySelectorAll(".ak-a > .ak-warn, .ak-a > .ak-asked, .ak-web")].every((e) => { const r = e.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth + 1 && e.scrollWidth <= e.clientWidth + 1; })]);
        if (at.shots) { await p.screenshot({ path: `${at.shots}/ask-marks-${colorScheme}-${w}.png` }); await p.locator(".ms-log").evaluate((e) => { e.scrollTop = e.scrollHeight; }); await p.waitForTimeout(100); await p.screenshot({ path: `${at.shots}/ask-marks-${colorScheme}-${w}-end.png` }); await p.locator(".ak-no.is-asked").first().focus(); await p.waitForTimeout(150); await p.screenshot({ path: `${at.shots}/ask-marks-${colorScheme}-${w}-tip.png` }); await p.click('.ak-file:has-text("sales.csv") .ak-file__b'); await p.waitForSelector(".ak-side .ak-asked"); await p.waitForTimeout(150); await p.screenshot({ path: `${at.shots}/ask-marks-${colorScheme}-${w}-card.png` }); }
        await p.context().close();
      }
      return out;
    },
    async bare() { const p = await open(), out = {}; await go(p, "ask/new"); await p.waitForSelector(".ak-hello"); out.top = await p.innerText(".ms-top p"); await add(p, at.files); await p.fill(".ms-write textarea", "Bestari delivery"); await p.keyboard.press("Enter"); await p.waitForSelector(".ak-pass"); out.answer = await p.innerText(".ak-a"); out.makes = await p.locator(".ak-do").count(); if (at.shots) await p.screenshot({ path: at.shots + "/ask-ui-no-model.png" }); return out; },
    async shut() { const p = await open(); await p.goto(at.base + "/app#/ask"); await p.waitForSelector(".page--ask .blank"); if (at.shots) await p.screenshot({ path: at.shots + "/ask-ui-viewer.png" }); return { said: await p.innerText(".page--ask") }; },
  };
  const innerSide = ({ beside, full }, w) => w >= 1280 && !beside ? ["the source is not beside the answer"] : w < 760 && !full ? ["the source is not in full"] : [];
  const got = await run[at.do](); await b.close(); console.log(JSON.stringify({ ...got, errors, outside }));
})().catch((e) => { console.error(e); process.exit(1); });
