// Jester's browser extension: asks Jester (127.0.0.1 only) whether a task needs the page, and does what it says.
// Every message is signed with the key from pairing, in both directions. Nothing is read or sent on its own.
"use strict";

const VERSION = chrome.runtime.getManifest().version;
const enc = new TextEncoder();
let running = false;

const settings = () => chrome.storage.local.get({ id: "", key: "", port: 47831, paused: false });
const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
const unhex = (s) => new Uint8Array(s.match(/../g).map((h) => parseInt(h, 16)));

async function mac(key, ...parts) {
  const k = await crypto.subtle.importKey("raw", unhex(key), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return hex(await crypto.subtle.sign("HMAC", k, enc.encode(parts.join("\n"))));
}

async function state(value) {
  await chrome.storage.session.set({ state: value });
  chrome.action.setBadgeText({ text: value === "on" ? "" : value === "unpaired" ? "!" : "" });
}

/** One signed request. Returns Jester's message, or throws. */
async function send(s, path, doc) {
  const body = JSON.stringify(doc);
  const ts = String(Math.floor(Date.now() / 1000));
  const nonce = hex(crypto.getRandomValues(new Uint8Array(16)));
  const r = await fetch(`http://127.0.0.1:${s.port}${path}`, {
    method: "POST", body, cache: "no-store", credentials: "omit",
    headers: { "X-Jester": [s.id, ts, nonce, await mac(s.key, "ask", path, ts, nonce, body)].join(".") },
    signal: AbortSignal.timeout(28000),
  });
  if (r.status === 401) throw Object.assign(new Error("not paired"), { unpaired: true });
  if (!r.ok) throw new Error(`Jester answered ${r.status}`);
  const got = await r.json();
  if (got.mac !== await mac(s.key, "answer", nonce, String(got.msg))) throw new Error("that is not Jester");
  return JSON.parse(got.msg);
}

/** Ask for work until Jester is gone. Woken by the alarm, a tab or window change, and the popup. */
async function loop() {
  if (running) return;
  running = true;
  let misses = 0, hello = true;  // the first question is answered at once: it only finds out who is there
  try {
    while (true) {
      const s = await settings();
      if (!s.key) { await state("unpaired"); return; }
      if (s.paused) { await state("paused"); return; }
      let cmd;
      try {
        cmd = await send(s, "/next", { version: VERSION, hello });
        misses = 0;
        hello = false;
        await state("on");
      } catch (e) {
        await state(e.unpaired ? "unpaired" : "off");
        hello = true;
        if (e.unpaired || ++misses > 3) return;  // the alarm tries again
        await new Promise((r) => setTimeout(r, 1500));
        continue;
      }
      if (!cmd.op) continue;
      if (cmd.op === "reload") { chrome.runtime.reload(); return; }
      const work = (async () => {
        let reply;
        try {
          const run = OPS[cmd.op];
          if (!run) throw new Error(`this version of the extension can't do "${cmd.op}"`);
          reply = { id: cmd.id, ok: true, data: await run(cmd.args || {}) };
        } catch (e) {
          reply = { id: cmd.id, ok: false, error: String(e && e.message || e).slice(0, 300) };
        }
        await send(s, "/reply", reply).catch(() => {});
      })();
      if (!cmd.op.startsWith("bg_")) await work;  // a slow page in the background never holds up the one in front
    }
  } finally {
    running = false;
  }
}

// ------------------------------------------------------------------------------------ what Jester can ask for

async function front(mustBeFocused) {
  const win = await chrome.windows.getLastFocused({ windowTypes: ["normal", "popup"] });
  if (mustBeFocused && !win.focused) throw new Error("another program is in front");
  const [tab] = await chrome.tabs.query({ active: true, windowId: win.id });
  if (!tab) throw new Error("no page is open");
  return tab;
}

/** Run one operation of page.js in the page, putting page.js there first if it isn't yet. */
async function inPage(tabId, op, args) {
  const call = async () => (await chrome.scripting.executeScript({
    target: { tabId }, args: [op, args],
    func: async (op, args) => {
      if (!globalThis.__jesterPage) return { missing: true };
      try { return { data: await globalThis.__jesterPage(op, args) }; } catch (e) { return { error: String(e.message || e) }; }
    },
  }))[0].result;
  let r = await call();
  if (r && r.missing) {
    await chrome.scripting.executeScript({ target: { tabId }, files: ["page.js"] });
    r = await call();
  }
  if (!r) throw new Error("the page went away");
  if (r.error) throw new Error(r.error);
  return r.data;
}

/** The tab an element was seen in must still be the one in front. ref = "tab:document:number". */
async function onElement(op, args) {
  const tab = await front(true);
  if (args.ref !== undefined && Number(String(args.ref).split(":")[0]) !== tab.id) throw new Error("another tab is in front now; look again");
  return inPage(tab.id, op, args);
}

async function loaded(tabId, ms) {
  const end = Date.now() + ms;
  let tab = await chrome.tabs.get(tabId);
  while (tab.status !== "complete" && Date.now() < end) {
    await new Promise((r) => setTimeout(r, 100));
    tab = await chrome.tabs.get(tabId);
  }
  return { id: tab.id, title: tab.title || "", url: tab.url || tab.pendingUrl || "" };
}

// Background tasks work in tabs Jester opened itself, never in yours.
const ours = async () => (await chrome.storage.session.get({ ours: [] })).ours;

async function own(tab) {
  if (!(await ours()).includes(tab)) throw new Error("that tab isn't Jester's");
  try { return await chrome.tabs.get(tab); } catch { throw new Error("Jester's tab was closed"); }
}

async function onOurs(op, { tab, ...args }) {
  await own(tab);
  if (args.ref !== undefined && Number(String(args.ref).split(":")[0]) !== tab) throw new Error("that was in another tab; look again");
  const r = await inPage(tab, op, { ...args, bg: true });
  if (r && r.go) await chrome.tabs.update(tab, { url: r.go });
  return r;
}

// Parallel bg_open calls must not overwrite each other's tab registration.
let registering = Promise.resolve();
async function rememberTab(id) {
  const saved = registering.then(async () => {
    await chrome.storage.session.set({ ours: [...(await ours()).slice(-20), id] });
  });
  registering = saved.catch(() => {});
  await saved;
}

// The errors of one site, for a program you allowed it to. The pages of that site are listened to from their start, so a reload shows
// what goes wrong while it loads. Nothing is there before the first question, and nothing after "errors_off".
const LISTEN = "jester-errors";

async function stopListening() {
  const { heard = [] } = await chrome.storage.session.get({ heard: [] });
  await chrome.scripting.unregisterContentScripts({ ids: [LISTEN] }).catch(() => {});
  for (const tabId of heard) await chrome.scripting.executeScript({ target: { tabId }, world: "MAIN",
    func: () => window.__jesterErrors && window.__jesterErrors.off() }).catch(() => {});
  await chrome.storage.session.set({ heard: [], site: "" });
}

async function pageErrors() {
  const tab = await front(false);
  const site = new URL(tab.url).origin;
  if (!/^https?:/.test(site)) throw new Error("this kind of page can't be read");
  const now = await chrome.storage.session.get({ heard: [], site: "" });
  if (now.site !== site) {
    await stopListening();
    const u = new URL(site);                 // a pattern has no port: every port of that name
    await chrome.scripting.registerContentScripts([{ id: LISTEN, matches: [`${u.protocol}//${u.hostname}/*`], js: ["errors.js"],
      runAt: "document_start", world: "MAIN", persistAcrossSessions: false }]);
    now.heard = [];
  }
  await chrome.storage.session.set({ site, heard: [...new Set([...now.heard, tab.id])].slice(-20) });
  const read = async () => (await chrome.scripting.executeScript({ target: { tabId: tab.id }, world: "MAIN",
    func: () => window.__jesterErrors ? { errors: [...window.__jesterErrors.list], since: window.__jesterErrors.early ? "load" : "asked" } : null }))[0].result;
  let got = await read();
  if (!got) {
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, world: "MAIN", files: ["errors.js"] });
    got = await read();
  }
  return { ...got, url: tab.url, title: tab.title || "" };
}

const OPS = {
  errors: pageErrors,
  async errors_off() { await stopListening(); return {}; },
  async bg_open({ url, tab }) {
    if (!/^https?:\/\//i.test(url)) throw new Error("only http and https addresses can be opened");
    let t = null;
    if (tab !== undefined && tab !== null) t = await own(tab).then(() => chrome.tabs.update(tab, { url }), () => null);
    if (!t) {
      const open = (await chrome.windows.getAll({ windowTypes: ["normal"] })).length > 0;
      t = open ? await chrome.tabs.create({ url, active: false }) : (await chrome.windows.create({ url, focused: false })).tabs[0];
      await rememberTab(t.id);
    }
    await new Promise((r) => setTimeout(r, 150));  // until then it still shows the old page as complete
    return loaded(t.id, 12000);
  },
  async bg_page({ tab, ...args }) {
    await own(tab);
    const t = await loaded(tab, 4000);
    const page = await inPage(tab, "page", { ...args, tab });
    return { ...page, title: t.title, url: t.url };
  },
  bg_click: (args) => onOurs("click", args),
  bg_type: (args) => onOurs("type", args),
  bg_enter: (args) => onOurs("enter", args),
  bg_scroll: (args) => onOurs("scroll", args),
  bg_text: (args) => onOurs("text", args),
  async bg_back({ tab }) { await own(tab); await inPage(tab, "back", {}); await new Promise((r) => setTimeout(r, 150)); return loaded(tab, 8000); },
  async bg_show({ tab }) { const t = await own(tab); await chrome.tabs.update(tab, { active: true }); await chrome.windows.update(t.windowId, { focused: true }); return {}; },
  async bg_close({ tab }) { const t = await own(tab); if (!t.active) await chrome.tabs.remove(tab); return {}; },  // not while you look at it
  async page(args) {
    const tab = await front(true);
    const page = await inPage(tab.id, "page", { ...args, tab: tab.id });
    page.zoom = await chrome.tabs.getZoom(tab.id);
    const brands = (navigator.userAgentData && navigator.userAgentData.brands || []).map((b) => b.brand);
    page.browser = brands.find((b) => /Edge|Google Chrome|Brave|Opera|Vivaldi/.test(b)) || "Chromium";
    return page;
  },
  click: (args) => onElement("click", args),
  type: (args) => onElement("type", args),
  scroll: (args) => onElement("scroll", args),
  hovered: (args) => onElement("hovered", args),
  async text() { return inPage((await front(false)).id, "text", {}); },
  async outline() { return inPage((await front(false)).id, "outline", {}); },
  async tabs() {
    const win = await chrome.windows.getLastFocused({ windowTypes: ["normal", "popup"] });
    return (await chrome.tabs.query({})).filter((t) => !t.incognito).map((t) => ({
      id: t.id, title: t.title || "", url: t.url || "", active: t.active && t.windowId === win.id }));
  },
  async switch({ tab }) {
    const t = await chrome.tabs.update(tab, { active: true });
    await chrome.windows.update(t.windowId, { focused: true });
    return loaded(tab, 3000);
  },
  async open({ url }) {
    if (!/^https?:\/\//i.test(url)) throw new Error("only http and https addresses can be opened");
    const t = await chrome.tabs.create({ url, active: true });
    await chrome.windows.update(t.windowId, { focused: true });
    return loaded(t.id, 12000);
  },
};

// ------------------------------------------------------------------------------------ staying reachable

chrome.alarms.get("jester").then((a) => a || chrome.alarms.create("jester", { periodInMinutes: 0.5 }));
chrome.alarms.onAlarm.addListener(loop);
chrome.runtime.onStartup.addListener(loop);
chrome.runtime.onInstalled.addListener(loop);
chrome.tabs.onActivated.addListener(loop);
chrome.windows.onFocusChanged.addListener(loop);

// The popup: pair, pause, status.
chrome.runtime.onMessage.addListener((m, sender, done) => {
  if (sender.id !== chrome.runtime.id || !String(sender.url).startsWith(chrome.runtime.getURL(""))) return false;  // never from a page
  (async () => {
    if (m.do === "pair") {
      const port = Number(m.port) || 47831;
      const brands = (navigator.userAgentData && navigator.userAgentData.brands || []).map((b) => b.brand);
      const name = brands.find((b) => /Edge|Google Chrome|Brave|Opera|Vivaldi/.test(b)) || "Chromium";
      let r;
      try {
        r = await fetch(`http://127.0.0.1:${port}/pair`, { method: "POST", body: JSON.stringify({ code: String(m.code).replace(/\D/g, ""), name }) });
      } catch { return { error: "Jester isn't running, or uses another port." }; }
      if (!r.ok) return { error: "Wrong or expired code. Get a new one from Jester." };
      const { id, key } = await r.json();
      await chrome.storage.local.set({ id, key, port, paused: false });
    } else if (m.do === "pause") {
      await chrome.storage.local.set({ paused: !!m.on });
    } else if (m.do === "forget") {
      await chrome.storage.local.set({ id: "", key: "" });
    }
    loop();
    await new Promise((r) => setTimeout(r, 400));
    const s = await settings();
    const { state: now } = await chrome.storage.session.get({ state: "off" });
    return { state: !s.key ? "unpaired" : s.paused ? "paused" : now === "on" ? "on" : "off", port: s.port };
  })().then(done, (e) => done({ error: String(e.message || e) }));
  return true;
});

loop();
