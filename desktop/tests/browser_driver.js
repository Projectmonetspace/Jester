// Drives a real Chromium with the extension loaded, for test_extension.py: one JSON command per line on stdin.
const { chromium } = require("playwright");
const [, , ext, profile] = process.argv;
(async () => {
  const ctx = await chromium.launchPersistentContext(profile, {
    headless: false, viewport: null,
    args: [...(process.env.BROWSER_ARGS || "").split(" ").filter(Boolean), `--disable-extensions-except=${ext}`, `--load-extension=${ext}`, "--window-position=40,30",
      "--window-size=1100,760", "--no-first-run"],
  });
  const worker = ctx.serviceWorkers()[0] || await ctx.waitForEvent("serviceworker", { timeout: 20000 });
  const id = new URL(worker.url()).host;
  ctx.setDefaultTimeout(6000);
  let page = ctx.pages()[0];
  const say = (o) => process.stdout.write(JSON.stringify(o) + "\n");
  const run = {
    async pair({ code, port }) {
      const p = await ctx.newPage();
      await p.goto(`chrome-extension://${id}/popup.html`);
      await p.waitForSelector("#pair:not([hidden])");
      await p.fill("#code", code);
      await p.evaluate((n) => { document.getElementById("port").value = n; }, port);
      await p.click("#pair button");
      await p.waitForFunction(() => document.getElementById("error").textContent || !document.getElementById("on").hidden);
      const out = await p.evaluate(() => ({ error: document.getElementById("error").textContent, state: document.getElementById("state").textContent }));
      if (process.env.POPUP_SHOT) await p.screenshot({ path: process.env.POPUP_SHOT });
      await p.close();
      return out;
    },
    async goto({ url }) { page = ctx.pages()[0]; await page.bringToFront(); await page.goto(url); return {}; },
    async eval({ js }) { return page.evaluate(js); },
    async titles() { return Promise.all(ctx.pages().map((p) => p.title())); },
    async only({ url }) { const [first, ...rest] = ctx.pages(); for (const p of rest) await p.close(); page = first; await first.goto(url); return {}; },
    async close() { await ctx.close(); return {}; },
  };
  say({ ready: true, id });
  let buf = "";
  let chain = Promise.resolve();
  process.stdin.on("data", (d) => {
    buf += d;
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const cmd = JSON.parse(buf.slice(0, i));
      buf = buf.slice(i + 1);
      chain = chain.then(() => run[cmd.do](cmd)).then((v) => say({ ok: v === undefined ? null : v }), (e) => say({ error: String(e) }))
        .then(() => { if (cmd.do === "close") process.exit(0); });
    }
  });
  process.stdin.on("end", () => ctx.close().finally(() => process.exit(0)));
})().catch((e) => { process.stdout.write(JSON.stringify({ error: String(e) }) + "\n"); process.exit(1); });
