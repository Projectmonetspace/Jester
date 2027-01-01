// Runs in the page, in the extension's own isolated world, only when Jester asks. Lists what is on screen and
// clicks, types and scrolls without the mouse. Password, card and one-time-code fields: marked (and whether they are empty), what is in them never read, never filled.
(() => {
  "use strict";
  if (globalThis.__jesterPage) return;

  const DOC = Math.random().toString(36).slice(2, 10);
  const byId = new Map();          // number -> WeakRef(element)
  const ids = new WeakMap();
  let next = 1;
  let last = null;                 // the last click: {id, changed}

  const TEXT_INPUTS = new Set(["", "text", "search", "email", "url", "tel", "number", "password"]);
  const ROLES = { button: "button", link: "link", checkbox: "checkbox", radio: "radio", switch: "switch", tab: "tab",
    menuitem: "menu_item", menuitemcheckbox: "menu_item", menuitemradio: "menu_item", option: "list_item",
    treeitem: "list_item", slider: "slider", spinbutton: "text_field", textbox: "text_field", searchbox: "text_field",
    combobox: "combo_box", listbox: "combo_box" };
  const SECRET = /password|passcode|passphrase|passwd|\bpass\b|\bpwd\b|\bpin\b(?! ?code)|\botp\b|one.?time.?(code|pass)|verification.?code|security.?code|\bcvv\b|\bcvc\b|card.?(number|no\b)|\biban\b|\bssn\b/i;

  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const tag = (el) => el.localName;
  const shadow = (el) => { try { return el.shadowRoot || (chrome.dom && el instanceof HTMLElement && chrome.dom.openOrClosedShadowRoot(el)) || null; } catch { return null; } };
  const type = (el) => (el.getAttribute("type") || "").toLowerCase();

  function idOf(el) {
    let n = ids.get(el);
    if (!n) { n = next++; ids.set(el, n); byId.set(n, new WeakRef(el)); }
    return n;
  }

  function find(ref) {
    const [, doc, n] = String(ref).split(":");
    const el = doc === DOC && byId.get(Number(n)) && byId.get(Number(n)).deref();
    if (!el || !el.isConnected) throw new Error("that is no longer on the page; look again");
    return el;
  }

  function editable(el) {
    if (tag(el) === "input") return TEXT_INPUTS.has(type(el)) || !["checkbox", "radio", "button", "submit", "reset", "image", "file", "range", "color", "hidden", "date", "time", "month", "week", "datetime-local"].includes(type(el));
    return tag(el) === "textarea" || el.isContentEditable;
  }

  function secret(el) {
    if (!["input", "textarea"].includes(tag(el))) return false;
    if (type(el) === "password") return true;
    const auto = (el.getAttribute("autocomplete") || "").toLowerCase();
    if (/current-password|new-password|one-time-code|\bcc-/.test(auto)) return true;
    if (!TEXT_INPUTS.has(type(el))) return false;
    const label = el.labels && el.labels[0] ? el.labels[0].textContent : "";
    return SECRET.test([el.name, el.id, el.placeholder, el.getAttribute("aria-label"), label].join(" ").replace(/[_-]/g, " "));
  }

  function role(el, style) {
    const t = tag(el);
    const r = ROLES[(el.getAttribute("role") || "").split(" ")[0]];
    if (t === "input") {
      const k = type(el);
      if (k === "hidden") return "";
      if (k === "checkbox") return r === "switch" ? "switch" : "checkbox";
      if (k === "radio") return "radio";
      if (["button", "submit", "reset", "image", "file", "color"].includes(k)) return "button";
      if (k === "range") return "slider";
      return "text_field";
    }
    if (t === "textarea") return "text_field";
    if (t === "select") return "combo_box";
    if (el.isContentEditable) return el.parentElement && el.parentElement.isContentEditable ? (t === "a" ? "link" : "") : "text_field";
    if (r) return r;
    if ((t === "a" || t === "area") && el.hasAttribute("href")) return "link";
    if (t === "button" || t === "summary") return "button";
    if (t === "label" && el.control && ["checkbox", "radio"].includes(el.control.type)) return el.control.type;  // the box itself is often hidden
    if (el.hasAttribute("onclick")) return "button";
    if (style.cursor === "pointer" && t !== "label") {
      const up = el.parentElement;
      if (!up || getComputedStyle(up).cursor !== "pointer") return "button";
    }
    return "";
  }

  function visibleText(el) { return clean(el.innerText !== undefined ? el.innerText : el.textContent).slice(0, 200); }

  /** A label's words, without the options of a drop-down inside it. */
  function labelText(l) {
    let t = clean(l.innerText);
    for (const s of l.querySelectorAll("select")) t = clean(t.replace(clean(s.innerText), " "));
    return t;
  }

  function name(el) {
    const by = (el.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean)
      .map((i) => el.getRootNode().getElementById && el.getRootNode().getElementById(i)).filter(Boolean).map((e) => clean(e.textContent)).join(" ");
    if (by) return by.slice(0, 200);
    const aria = clean(el.getAttribute("aria-label"));
    if (aria) return aria.slice(0, 200);
    if (["input", "select", "textarea"].includes(tag(el))) {
      if (["button", "submit", "reset"].includes(type(el))) return clean(el.value) || (type(el) === "submit" ? "Submit" : type(el));
      const label = el.labels && el.labels.length ? clean([...el.labels].map(labelText).join(" ")) : "";
      return (label || clean(el.placeholder) || clean(el.title) || clean(el.alt) || clean(el.name)).slice(0, 200);
    }
    if (el.isContentEditable) return clean(el.getAttribute("data-placeholder") || el.getAttribute("aria-placeholder") || el.title);
    const text = visibleText(el);
    if (text) return text;
    const pic = el.querySelector && el.querySelector("img[alt],svg title,[aria-label]");
    return clean(el.title || el.getAttribute("alt") || (pic && (pic.getAttribute("alt") || pic.getAttribute("aria-label") || pic.textContent))).slice(0, 200);
  }

  function holds(outer, inner) {  // like contains(), through shadow roots
    for (let n = inner; n; n = n.parentNode || n.host) if (n === outer) return true;
    return false;
  }

  /** Is el what you'd hit there, and not something covering it? Coordinates of its own document. */
  function hitAt(el, x, y) {
    const root = el.getRootNode();
    const top = (root.elementFromPoint ? root : el.ownerDocument).elementFromPoint(x, y);
    if (!top) return false;
    if (holds(el, top)) return true;
    if (el.labels && [...el.labels].some((l) => holds(l, top))) return true;
    return holds(top, el) && getComputedStyle(el).pointerEvents === "none";
  }

  /** Where el shows in the top page's viewport: [x, y, w, h], or null. (ox, oy) = where its frame starts. */
  function place(el, ox, oy) {
    const view = el.ownerDocument.defaultView;
    const rects = [...el.getClientRects()].filter((r) => r.width > 2 && r.height > 2);
    if (!rects.length) return null;
    // A link broken over lines: its biggest piece. Otherwise the whole box.
    const r = rects.length > 1 && getComputedStyle(el).display === "inline" ? rects.sort((a, b) => b.width * b.height - a.width * a.height)[0] : el.getBoundingClientRect();
    const x0 = Math.max(0, r.left), y0 = Math.max(0, r.top), x1 = Math.min(view.innerWidth, r.right), y1 = Math.min(view.innerHeight, r.bottom);
    if (x1 - x0 < 3 || y1 - y0 < 3) return null;
    const at = [[0.5, 0.5], [0.2, 0.5], [0.8, 0.5]].some(([fx, fy]) => hitAt(el, x0 + (x1 - x0) * fx, y0 + (y1 - y0) * fy));
    if (!at) return null;
    // The centre is where a real click would go: if only a side shows, that side is the element.
    return [x0 + ox, y0 + oy, x1 - x0, y1 - y0].map((v) => Math.round(v * 10) / 10);
  }

  function shown(el) { return el.checkVisibility ? el.checkVisibility({ opacityProperty: true, visibilityProperty: true }) : true; }

  /** Everything a fine grid of points hits, with its ancestors: a fixed bar inside a scrolled-away box still counts. */
  function onScreen() {
    const seen = new Set();
    for (let y = 8; y < innerHeight; y += 16) for (let x = 8; x < innerWidth; x += 16) {
      let hit = document.elementFromPoint(x, y);
      for (let root = hit && shadow(hit); root && root.elementFromPoint; root = shadow(hit)) {
        const inner = root.elementFromPoint(x, y);
        if (!inner || inner === hit) break;
        hit = inner;
      }
      for (let n = hit; n && !seen.has(n); n = n.assignedSlot || n.parentNode || n.host) seen.add(n);
    }
    return seen;
  }

  function page({ tab, limit = 400 }) {
    const end = performance.now() + 250;
    const items = [], holes = [];
    let cut = false;
    const active = deepActive();
    const near = onScreen();

    const add = (el, r, box, extra) => {
      const item = { ref: `${tab}:${DOC}:${idOf(el)}`, role: r, box, name: name(el) };
      if (el === active) item.focused = true;
      if (el.disabled || el.getAttribute("aria-disabled") === "true") item.enabled = false;
      const ctl = tag(el) === "label" ? el.control : el;
      if (["checkbox", "radio", "switch"].includes(r)) item.checked = ctl.checked !== undefined ? !!ctl.checked : el.getAttribute("aria-checked") === "true";
      if (el.getAttribute("aria-selected") === "true" || el.getAttribute("aria-current") === "page") item.selected = true;
      if (r === "text_field" || editable(el)) {
        item.editable = !el.readOnly;
        if (secret(el)) {
          item.password = true;
          if (el.value) item.filled = true;  // that there is something, never what or how long
        } else item.value = clean(el.value !== undefined ? el.value : el.innerText).slice(0, 200);
      } else if (tag(el) === "select") {
        item.options = [...el.options].filter((o) => !o.disabled).slice(0, 25).map((o) => clean(o.text).slice(0, 40));
        item.value = clean([...el.selectedOptions].map((o) => o.text).join(", ")).slice(0, 200);
      }
      items.push(Object.assign(item, extra));
    };

    const walk = (node, ox, oy, inAction, inText) => {
      if (items.length >= limit) return;
      if (performance.now() > end) { cut = true; return; }
      if (node.nodeType !== 1) { for (const c of node.children || []) walk(c, ox, oy, inAction, inText); return; }
      const el = node, t = tag(el);
      if (["script", "style", "noscript", "template", "head", "meta", "link"].includes(t)) return;
      if (!near.has(el) && el.ownerDocument === document) {  // far off screen, and nothing of it shows: skip it whole
        const r = el.getBoundingClientRect();
        if (r.width && r.height && (r.bottom < -50 || r.top > innerHeight + 50 || r.right < -50 || r.left > innerWidth + 50)) return;
      }
      const style = getComputedStyle(el);
      if (style.display === "none" || style.contentVisibility === "hidden") return;
      if (t === "iframe" || t === "frame") {
        const box = place(el, ox, oy);
        if (!box) return;
        let inner = null;
        try { inner = el.contentDocument; } catch { /* another site's frame */ }
        if (inner && inner.body) {
          const r = el.getBoundingClientRect();
          walk(inner.body, ox + r.left + el.clientLeft, oy + r.top + el.clientTop, false, false);
        } else holes.push(box);
        return;
      }
      if (t === "canvas") { const box = shown(el) && place(el, ox, oy); if (box && box[2] > 100 && box[3] > 100) holes.push(box); return; }
      const r = shown(el) ? role(el, style) : "";
      let box = null;
      if (r) {
        box = place(el, ox, oy);
        const big = box && box[2] * box[3] > innerWidth * innerHeight * 0.7;
        if (box && !(r === "button" && big)) {
          if (t !== "label" || !(shown(el.control) && place(el.control, ox, oy))) {
            const n = name(el);
            if (n || r !== "button" || t === "button" || t === "input") add(el, r, box);
          }
        } else box = null;
      } else if (!inAction && !inText && !(t === "label" && el.control && shown(el.control)) && shown(el)) {  // a label's text is its field's name already
        const own = [...el.childNodes].some((c) => c.nodeType === 3 && c.textContent.trim());
        const pic = t === "img" && clean(el.alt);
        if (own || pic) {
          box = place(el, ox, oy);
          if (box) { add(el, pic ? "image" : "text", box); inText = true; }
        }
      }
      if (["select", "textarea", "input", "svg"].includes(t) || (r === "text_field" && el.isContentEditable)) return;
      const root = shadow(el);
      for (const c of root ? root.children : el.children) walk(c, ox, oy, inAction || !!(r && box), inText);
      if (root) for (const c of el.children) if (c.assignedSlot) walk(c, ox, oy, inAction || !!(r && box), inText);
    };
    if (document.body) walk(document.body, 0, 0, false, false);
    return { title: document.title, url: location.href, items, holes, cut,
      view: { w: innerWidth, h: innerHeight, sx: screenX, sy: screenY, ow: outerWidth, oh: outerHeight, dpr: devicePixelRatio } };
  }

  function deepActive() {
    let el = document.activeElement;
    while (el) {
      let inner = null;
      try { inner = shadow(el) ? shadow(el).activeElement : tag(el) === "iframe" ? el.contentDocument && el.contentDocument.activeElement : null; } catch { /* another site's frame */ }
      if (!inner) break;
      el = inner;
    }
    return el;
  }

  /** The page must still show what you approved under that name. */
  function same(el, want) {
    if (want !== undefined && clean(name(el)).slice(0, 120) !== clean(want).slice(0, 120)) throw new Error("that changed to something else; look again");
  }

  function needsMouse(el) {  // things only a real click can do
    const t = tag(el);
    const a = el.closest ? el.closest("a") : null;
    return ["select", "iframe", "canvas", "video", "audio", "embed", "object"].includes(t)
      || (t === "input" && ["file", "color", "date", "time", "month", "week", "datetime-local", "range"].includes(type(el)))
      || (tag(el) === "label" && el.control && el.control.type === "file")
      || (a && a.target && !["_self", "_top", "_parent"].includes(a.target));
  }

  /** bg: in a tab of Jester's own, behind yours. There is no mouse to fall back on. */
  function click({ ref, name: want, bg }) {
    const el = find(ref);
    same(el, want);
    if (el.disabled || el.getAttribute("aria-disabled") === "true") throw new Error("it is greyed out right now");
    if (!shown(el)) throw new Error("it is hidden now; look again");
    const again = last && last.el.deref() === el && !last.changed;  // clicked before and nothing happened
    if (bg && needsMouse(el)) {
      const a = el.closest("a[href]");
      if (a && /^https?:/i.test(a.href)) return { go: a.href };  // it would open another tab: stay in this one
      if (tag(el) === "select" || (tag(el) === "input" && type(el) !== "file")) throw new Error("use type on it, with the option or value you want");
      if (type(el) === "file" || tag(el) === "label") throw new Error("choosing a file needs the screen, not a background tab");
    } else if (!bg && (needsMouse(el) || again)) return { native: true };  // (still watching: a real click that works resets this)
    if (bg && again) {
      if (last.tried) throw new Error("clicking it does nothing here; try another way");
      last.tried = true;
      el.click();
      return {};
    }
    if (last) last.stop();
    const view = el.ownerDocument.defaultView;
    const box = place(el, 0, 0);
    if (!box) throw new Error("something is covering it now; look again");
    const x = box[0] + box[2] / 2, y = box[1] + box[3] / 2;
    const root = el.getRootNode();
    const top = (root.elementFromPoint ? root : el.ownerDocument).elementFromPoint(x, y);
    const at = top && holds(el, top) ? top : el;
    watch(el);
    const opts = { bubbles: true, cancelable: true, composed: true, view, clientX: x, clientY: y,
      screenX: view.screenX + x, screenY: view.screenY + y, button: 0, detail: 1 };
    const pointer = { ...opts, pointerId: 1, isPrimary: true, pointerType: "mouse" };
    const fire = (C, kind, o) => at.dispatchEvent(new C(kind, o));
    fire(view.PointerEvent, "pointerover", pointer); fire(view.MouseEvent, "mouseover", opts);
    fire(view.PointerEvent, "pointermove", pointer); fire(view.MouseEvent, "mousemove", opts);
    fire(view.PointerEvent, "pointerdown", { ...pointer, buttons: 1 });
    if (fire(view.MouseEvent, "mousedown", { ...opts, buttons: 1 })) {
      const f = at.closest("a[href],button,input,select,textarea,summary,[tabindex],[contenteditable]");
      if (f && f.focus) f.focus({ preventScroll: true });
    }
    fire(view.PointerEvent, "pointerup", pointer); fire(view.MouseEvent, "mouseup", opts);
    if (at.isConnected) fire(view.MouseEvent, "click", opts);
    return {};
  }

  /** Remember whether anything at all happens after a click, for the next try. */
  function watch(el) {
    const l = { el: new WeakRef(el), changed: false, stop: () => {} };
    const done = (e) => {
      if (e && e.type === "focusin" && !editable(el) && (holds(el, e.target) || holds(e.target, el))) return;  // our click gave it the focus
      l.changed = true;
      l.stop();
    };
    const seen = new MutationObserver(() => done());
    const kinds = ["focusin", "input", "change", "scroll", "submit"];
    l.stop = () => { seen.disconnect(); kinds.forEach((k) => removeEventListener(k, done, true)); };
    const root = el.getRootNode();
    for (const r of new Set([document, el.ownerDocument, root])) seen.observe(r, { subtree: true, childList: true, attributes: true, characterData: true });
    kinds.forEach((k) => addEventListener(k, done, true));
    last = l;
  }

  const tick = (ms) => new Promise((r) => setTimeout(r, ms));
  const valueOf = (el) => (el.value !== undefined ? el.value : el.innerText || "");

  /** Drop-downs, dates and sliders, without opening them. */
  function choose(el, text) {
    if (tag(el) === "select") {
      const low = clean(text).toLowerCase(), all = [...el.options].filter((o) => !o.disabled);
      const hit = all.find((o) => clean(o.text).toLowerCase() === low) || all.find((o) => o.value.toLowerCase() === low)
        || (all.filter((o) => low && clean(o.text).toLowerCase().includes(low)).length === 1 && all.find((o) => clean(o.text).toLowerCase().includes(low)));
      if (!hit) throw new Error(`no such option; there are: ${all.slice(0, 25).map((o) => clean(o.text).slice(0, 40)).join(", ")}`);
      el.value = hit.value;
      hit.selected = true;
    } else {
      const was = el.value;
      Object.getOwnPropertyDescriptor(el.ownerDocument.defaultView.HTMLInputElement.prototype, "value").set.call(el, text);
      if (el.value !== text && type(el) !== "range") {
        el.value = was;
        throw new Error({ date: "write the date as 2026-12-31", time: "write the time as 18:30", month: "write the month as 2026-12", week: "write the week as 2026-W52", "datetime-local": "write it as 2026-12-31T18:30", color: "write the colour as #ff8800" }[type(el)] || "it doesn't take that value");
      }
    }
    for (const kind of ["input", "change"]) el.dispatchEvent(new Event(kind, { bubbles: true }));
    return { typed: true };
  }

  /** The Enter key in a background tab, and what it does in a form. */
  function enter() {
    const el = deepActive();
    if (!el || el === document.body) throw new Error("no field has the keyboard");
    const key = { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true, composed: true };
    const go = el.dispatchEvent(new KeyboardEvent("keydown", key)) && el.dispatchEvent(new KeyboardEvent("keypress", key));
    if (go && el.isConnected && tag(el) === "input" && el.form) {
      const b = [...el.form.elements].find((e) => e.type === "submit" && !e.disabled);
      if (b) b.click(); else el.form.requestSubmit();
    } else if (go && el.isConnected && (tag(el) === "textarea" || el.isContentEditable)) el.ownerDocument.execCommand("insertText", false, "\n");
    if (el.isConnected) el.dispatchEvent(new KeyboardEvent("keyup", key));
    return {};
  }

  async function write({ ref, name: want, text, clear, bg }) {
    let el = find(ref);
    same(el, want);
    if (secret(el)) throw new Error("that is a password, card or code field: the user must fill it in");
    if (!el.disabled && !el.readOnly && (tag(el) === "select" || (tag(el) === "input" && ["date", "time", "month", "week", "datetime-local", "range", "color"].includes(type(el))))) {
      if (!bg) el.focus({ preventScroll: true });
      return choose(el, String(text || ""));
    }
    if (bg && (!editable(el) || el.readOnly || el.disabled)) throw new Error("that can't be typed into");
    if (!editable(el) || el.readOnly || el.disabled) return { native: true };
    const fresh = deepActive() !== el;
    el.focus({ preventScroll: false });
    await tick(30);
    if (!bg && !document.hasFocus()) return { native: true };  // the address bar or another window has the keyboard
    const now = deepActive();
    if (now !== el) {  // some search boxes put another field in their place
      if (!now || !editable(now)) return { native: true };
      if (secret(now)) throw new Error("that is a password, card or code field: the user must fill it in");
      el = now;
    }
    const doc = el.ownerDocument;
    const before = valueOf(el);
    if (el.value !== undefined) {
      if (clear) el.select();
      else if (fresh) { try { el.setSelectionRange(before.length, before.length); } catch { /* email and number fields have no caret to set */ } }
    } else if (clear) doc.execCommand("selectAll");
    else if (fresh) { const s = doc.getSelection(); s.selectAllChildren(el); s.collapseToEnd(); }
    if (clear && !text) doc.execCommand("delete");
    else if (text) doc.execCommand("insertText", false, text);
    await tick(40);
    const after = valueOf(el);
    const squash = (s) => s.replace(/\s+/g, "");
    if (text && !squash(after).includes(squash(text).slice(0, 40)) && after === before) {  // nothing went in: use the keyboard
      if (bg) throw new Error("the text didn't go in; it may need the screen");
      return { native: true };
    }
    return { typed: true };
  }

  function scroll({ ref, direction = "down", amount = 3 }) {
    const step = Math.max(1, Math.min(20, amount)) * 100;
    const [dx, dy] = { up: [0, -step], down: [0, step], left: [-step, 0], right: [step, 0] }[direction] || [0, step];
    let el = ref !== undefined ? find(ref) : document.elementFromPoint(innerWidth / 2, innerHeight / 2) || document.body;
    const main = document.scrollingElement || document.documentElement;
    for (; el; el = el.parentElement || (el.getRootNode() && el.getRootNode().host)) {
      if (el === main || el === document.body) break;
      const o = getComputedStyle(el)[dy ? "overflowY" : "overflowX"];
      if (!/auto|scroll|overlay/.test(o)) continue;
      const was = [el.scrollLeft, el.scrollTop];
      el.scrollBy({ left: dx, top: dy, behavior: "instant" });
      if (el.scrollLeft !== was[0] || el.scrollTop !== was[1]) return { moved: true };
    }
    const was = [main.scrollLeft, main.scrollTop];
    main.scrollBy({ left: dx, top: dy, behavior: "instant" });
    return { moved: main.scrollLeft !== was[0] || main.scrollTop !== was[1] };
  }

  function text() {
    const parts = [document.body ? document.body.innerText : ""];
    for (const f of document.querySelectorAll("iframe")) {
      try { if (f.contentDocument && f.contentDocument.body && shown(f)) parts.push(f.contentDocument.body.innerText); } catch { /* another site's frame */ }
    }
    return { title: document.title, url: location.href,
      text: parts.join("\n\n").replace(/[ \t\u00a0]+/g, " ").replace(/ ?\n ?/g, "\n").replace(/\n{3,}/g, "\n\n").trim().slice(0, 1_000_000) };
  }

  /** The whole page as a list, also what is scrolled away: headings, text, fields with what is in them, buttons, links with where they go. */
  function outline() {
    const end = performance.now() + 400, lines = [];
    let cut = false;
    const put = (line) => { if (line && line !== lines[lines.length - 1]) lines.push(line.slice(0, 400)); };
    const walk = (node) => {
      if (lines.length >= 600 || performance.now() > end) { cut = true; return; }
      if (node.nodeType === 3) {  // a label is its field's name already
        const l = node.parentElement && node.parentElement.closest("label");
        if (!(l && l.control && shown(l.control))) put(clean(node.textContent));
        return;
      }
      if (node.nodeType !== 1) return;
      const el = node, t = tag(el);
      if (["script", "style", "noscript", "template"].includes(t)) return;
      const style = getComputedStyle(el);
      if (style.display === "none" || style.visibility === "hidden" && !el.children.length) return;
      if (t === "iframe" || t === "frame") {
        let inner = null;
        try { inner = el.contentDocument; } catch { /* another site's frame */ }
        if (inner && inner.body) walk(inner.body); else if (shown(el)) put("[frame of another site]");
        return;
      }
      if (/^h[1-6]$/.test(t)) { if (shown(el)) put("#".repeat(Number(t[1])) + " " + visibleText(el)); return; }
      if (t === "img") { if (clean(el.alt) && shown(el)) put(`[picture] ${clean(el.alt)}`); return; }
      const r = shown(el) ? role(el, style) : "";
      if (r && !(t === "label" && shown(el.control))) {
        const n = name(el), ctl = t === "label" ? el.control : el;
        const off = el.disabled || el.getAttribute("aria-disabled") === "true" ? " (disabled)" : "";
        if (r === "link") { put(`[link] ${n}${el.href ? ` -> ${String(el.href).slice(0, 200)}` : ""}`); return; }
        if (["checkbox", "radio", "switch"].includes(r)) { put(`[${r}] ${n}: ${(ctl.checked !== undefined ? ctl.checked : el.getAttribute("aria-checked") === "true") ? "on" : "off"}${off}`); return; }
        if (r === "text_field" || r === "combo_box" && t === "select") {
          const v = secret(el) ? (el.value ? "(filled, not shown)" : "") : t === "select" ? clean([...el.selectedOptions].map((o) => o.text).join(", ")) : clean(el.value !== undefined ? el.value : el.innerText);
          put(`[${r === "text_field" ? "field" : "choice"}] ${n}: ${v.slice(0, 200)}${off}`);
          return;
        }
        const whole = visibleText(el).length < 120 && !el.querySelector("a[href],button,input,select,textarea,h1,h2,h3");
        if (n && whole) { put(`[${r.replace("_", " ")}] ${n}${off}`); return; }
      }
      if (["select", "textarea", "input", "svg", "canvas"].includes(t)) return;
      // A paragraph without anything to press in it is one line; anything else is taken apart.
      if (t !== "body" && !el.children.length || ["p", "li", "td", "th", "dd", "dt", "label", "blockquote"].includes(t) && !el.querySelector("a[href],button,input,select,textarea,iframe,h1,h2,h3,h4,ul,ol,table,p")) {
        if (shown(el) && !shadow(el)) { put(visibleText(el).length < 200 ? visibleText(el) : clean(el.innerText).slice(0, 400)); return; }
      }
      const root = shadow(el);
      for (const c of (root || el).childNodes) walk(c);
      if (root) for (const c of el.children) if (c.assignedSlot) walk(c);
    };
    if (document.body) walk(document.body);
    return { title: document.title, url: location.href, text: lines.join("\n"), cut };
  }

  // X11 may deliver the button release at the new location if we restore the
  // pointer immediately. Synchronize with Chromium without storing event data.
  let release = null;
  function hovered({ ref, name: want, watchRelease, waitRelease }) {
    if (waitRelease) return release?.ref === ref ? release.promise : false;
    const el = find(ref);
    same(el, want);
    // Not ":hover" by itself: on a page without a doctype that only ever counts for links.
    const over = (e) => e.matches(":is(:hover)");
    const on = over(el) || !!(el.labels && [...el.labels].some(over));
    if (on && watchRelease) {
      release?.finish?.(false);
      const view = el.ownerDocument.defaultView;
      let resolve;
      const promise = new Promise((done) => { resolve = done; });
      const finish = (ok) => {
        view.removeEventListener("pointerup", up, true);
        clearTimeout(timer);
        resolve(ok);
        // Keep the settled promise for a request that arrives after pointerup.
        release = { ref, promise };
      };
      const up = (event) => { if (event.isTrusted) finish(true); };
      const timer = setTimeout(() => finish(false), 400);
      view.addEventListener("pointerup", up, true);
      release = { ref, promise, finish };
    }
    return on;
  }

  const OPS = { page, click, type: write, enter, scroll, text, outline,
    back() {  // (the browser's own Back skips pages nobody clicked in)
      if (history.length < 2) throw new Error("there is no page before this one");
      setTimeout(() => history.back(), 0);
      return {};
    },
    hovered };
  globalThis.__jesterPage = (op, args) => OPS[op](args);
})();
