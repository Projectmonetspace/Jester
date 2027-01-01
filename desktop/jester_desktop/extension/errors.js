// In the page's own world, and only while you let a connected program read this site's errors (Tools, External agents).
// It keeps the last 50 errors in the page; background.js takes it out again when that ends.
(() => {
  if (window.__jesterErrors) return;
  const list = [];
  const say = (v) => {
    if (v instanceof Error) return String(v.stack || v);
    if (typeof v === "string") return v;
    try { return JSON.stringify(v) ?? String(v); } catch { return String(v); }
  };
  const keep = (text) => { list.push(String(text).slice(0, 600)); if (list.length > 50) list.shift(); };
  const was = console.error;
  const ours = function (...a) { keep(a.slice(0, 8).map(say).join(" ")); return was.apply(this, a); };
  const failed = (e) => keep(e.target && e.target !== window && (e.target.src || e.target.href)
    ? `Couldn't load ${e.target.src || e.target.href}` : `${e.message || "Error"} (${e.filename || ""}:${e.lineno || 0})`);
  const refused = (e) => keep(`Unhandled rejection: ${say(e.reason)}`);
  console.error = ours;
  addEventListener("error", failed, true);
  addEventListener("unhandledrejection", refused);
  Object.defineProperty(window, "__jesterErrors", { configurable: true, enumerable: false, value: {
    list, early: document.readyState === "loading",
    off() {
      if (console.error === ours) console.error = was;
      removeEventListener("error", failed, true);
      removeEventListener("unhandledrejection", refused);
      delete window.__jesterErrors;
    } } });
})();
