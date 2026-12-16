/* ProfitBridge dashboard - plain JavaScript, no build step. */
"use strict";

(() => {
  // =========================================================================
  // Helpers
  // =========================================================================
  const SVG_NS = "http://www.w3.org/2000/svg";

  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    if (attrs) {
      for (const [key, value] of Object.entries(attrs)) {
        if (value === null || value === undefined || value === false) continue;
        if (key === "class") el.className = value;
        else if (key === "style" && typeof value === "object") Object.assign(el.style, value);
        else if (key.startsWith("on") && typeof value === "function") el.addEventListener(key.slice(2), value);
        else if (key === "dataset") Object.assign(el.dataset, value);
        else if (key === "value") el.value = value;
        else if (key === "checked") el.checked = !!value;
        else if (value === true) el.setAttribute(key, "");
        else el.setAttribute(key, value);
      }
    }
    append(el, children);
    return el;
  }

  function append(el, children) {
    for (const child of children.flat(Infinity)) {
      if (child === null || child === undefined || child === false) continue;
      el.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return el;
  }

  // like el.append(), but skips null / false children
  function put(el, ...children) { return append(el, children); }

  function clear(el) {
    while (el.firstChild) el.removeChild(el.firstChild);
    return el;
  }

  function svg(tag, attrs, ...children) {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined) el.setAttribute(k, v);
    for (const c of children.flat()) if (c) el.appendChild(c instanceof Node ? c : document.createTextNode(String(c)));
    return el;
  }

  const ICONS = {
    dashboard: ["M3 13h8V3H3zM13 21h8V11h-8zM3 21h8v-6H3zM13 9h8V3h-8z"],
    alerts: ["M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9", "M10.3 21a1.94 1.94 0 0 0 3.4 0"],
    orders: ["M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2", "M9 3h6v4H9z", "M9 12h6M9 16h4"],
    robinhood: ["M3 3v18h18", "M7 14l4-4 4 4 5-6"],
    test: ["M10 2v7.31L4.6 18.5A2 2 0 0 0 6.34 21.5h11.32a2 2 0 0 0 1.74-3L14 9.31V2", "M8.5 2h7", "M7 16h10"],
    logs: ["M4 6h16M4 12h16M4 18h10"],
    settings: ["M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z", "M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"],
    tools: ["M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"],
    refresh: ["M21 12a9 9 0 1 1-2.64-6.36L21 8", "M21 3v5h-5"],
    sun: ["M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10z", "M12 1v2M12 21v2M4.22 4.22l1.42 1.42M18.36 18.36l1.42 1.42M1 12h2M21 12h2M4.22 19.78l1.42-1.42M18.36 5.64l1.42-1.42"],
    moon: ["M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"],
    menu: ["M3 6h18M3 12h18M3 18h18"],
    close: ["M18 6 6 18M6 6l12 12"],
    copy: ["M9 9h11v11H9z", "M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"],
    check: ["M20 6 9 17l-5-5"],
    alert: ["M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z", "M12 9v4M12 17h.01"],
    info: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z", "M12 16v-4M12 8h.01"],
    x: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z", "M15 9l-6 6M9 9l6 6"],
    ok: ["M22 11.08V12a10 10 0 1 1-5.93-9.14", "M22 4 12 14.01l-3-3"],
    download: ["M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4", "M7 10l5 5 5-5", "M12 15V3"],
    link: ["M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71", "M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"],
    eye: ["M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z", "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z"],
    key: ["M21 2l-2 2m-7.61 7.61a5.5 5.5 0 1 1-7.78 7.78 5.5 5.5 0 0 1 7.78-7.78zm0 0L15.5 7.5m0 0 3 3L22 7l-3-3m-3.5 3.5L19 4"],
    logout: ["M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4", "M16 17l5-5-5-5", "M21 12H9"],
    inbox: ["M22 12h-6l-2 3h-4l-2-3H2", "M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"],
    bolt: ["M13 2 3 14h9l-1 8 10-12h-9l1-8z"],
    shield: ["M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"],
    play: ["M5 3l14 9-14 9V3z"],
    users: ["M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2", "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z", "M22 21v-2a4 4 0 0 0-3-3.87", "M16 3.13a4 4 0 0 1 0 7.75"],
    plug: ["M12 22v-5", "M9 8V2M15 8V2", "M18 8v4a6 6 0 0 1-12 0V8z"],
    clock: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z", "M12 6v6l4 2"],
    pause: ["M7 4h3v16H7z", "M14 4h3v16h-3z"],
    activity: ["M22 12h-4l-3 9L9 3l-3 9H2"],
    guide: ["M9 11l3 3L22 4", "M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"],
    send: ["M22 2 11 13", "M22 2 15 22l-4-9-9-4 20-7z"],
    chevron: ["M9 18l6-6-6-6"],
    globe: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z", "M2 12h20", "M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"],
  };

  function icon(name, cls) {
    const el = svg("svg", { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": "2",
      "stroke-linecap": "round", "stroke-linejoin": "round", class: cls || null, "aria-hidden": "true" });
    for (const d of ICONS[name] || []) el.appendChild(svg("path", { d }));
    return el;
  }

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // ---------------------------------------------------------------- Tooltips
  // One styled tooltip for the whole app. Any element with a title="" gets it:
  // the browser's own grey tooltip is switched off by moving the text to data-tip.
  const tipBox = h("div", { class: "tip", role: "tooltip" });
  let tipTarget = null, tipTimer = 0;
  function adoptTitle(el) {
    const text = el.getAttribute("title");
    if (!text) return;
    el.dataset.tip = text;
    el.removeAttribute("title");
    if (!el.getAttribute("aria-label") && !el.textContent.trim()) el.setAttribute("aria-label", text);
  }
  function hideTip() {
    clearTimeout(tipTimer);
    tipTarget = null;
    tipBox.classList.remove("show");
  }
  function showTip(el) {
    if (!el.isConnected || !el.dataset.tip) return;
    tipBox.textContent = el.dataset.tip;
    if (!tipBox.isConnected) document.body.appendChild(tipBox);
    tipBox.classList.remove("show", "below");
    const r = el.getBoundingClientRect(), t = tipBox.getBoundingClientRect(), gap = 9;
    const below = r.top - t.height - gap < 8;
    const left = Math.max(8, Math.min(window.innerWidth - t.width - 8, r.left + r.width / 2 - t.width / 2));
    tipBox.style.left = `${left}px`;
    tipBox.style.top = `${below ? r.bottom + gap : r.top - t.height - gap}px`;
    tipBox.style.setProperty("--arrow", `${Math.max(12, Math.min(t.width - 12, r.left + r.width / 2 - left))}px`);
    tipBox.classList.toggle("below", below);
    tipBox.classList.add("show");
  }
  function aimTip(el, delay) {
    if (el === tipTarget) return;
    hideTip();
    if (!el) return;
    adoptTitle(el);
    tipTarget = el;
    tipTimer = setTimeout(() => showTip(el), delay);
  }
  const tipOwner = (node) => (node && node.closest ? node.closest("[title], [data-tip]") : null);
  if (window.matchMedia("(hover: hover)").matches) {
    document.addEventListener("mouseover", (e) => aimTip(tipOwner(e.target), 280));
    document.addEventListener("mouseout", (e) => { if (tipTarget && !tipTarget.contains(e.relatedTarget)) hideTip(); });
  } else {
    document.addEventListener("touchstart", (e) => { const el = tipOwner(e.target); if (el) adoptTitle(el); }, { passive: true });
  }
  document.addEventListener("focusin", (e) => { const el = tipOwner(e.target); if (el && e.target.matches(":focus-visible")) aimTip(el, 120); else if (el) adoptTitle(el); });
  document.addEventListener("focusout", hideTip);
  document.addEventListener("mousedown", hideTip);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") hideTip(); });
  window.addEventListener("scroll", hideTip, true);
  window.addEventListener("resize", hideTip);

  // ---------------------------------------------------------------- API
  class ApiError extends Error {
    constructor(message, status, data) { super(message); this.status = status; this.data = data; }
  }

  async function api(path, options = {}) {
    const init = { method: options.method || "GET", headers: { "X-ProfitBridge": "1" }, credentials: "same-origin" };
    if (options.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.body);
    }
    let response;
    try {
      response = await fetch(path, init);
    } catch (e) {
      throw new ApiError("Cannot reach the bridge. Is start.bat still running?", 0, null);
    }
    let data = null;
    const type = response.headers.get("content-type") || "";
    if (type.includes("application/json")) {
      try { data = await response.json(); } catch (e) { data = null; }
    }
    if (!response.ok) {
      let message = data && data.detail !== undefined ? data.detail : `Request failed (${response.status})`;
      if (typeof message !== "string") message = JSON.stringify(message);
      if (response.status === 404 && message === "Not Found" && path.startsWith("/api/")) {
        message = "The bridge is still running an older version. Close the start.bat window, run start.bat again, then reload this page.";
      }
      if (response.status === 401 && message === "Sign in first" && state.session && state.session.authed) {
        state.session = { ...state.session, authed: false, user: null };     // the session ended
        renderAuth("login");
      }
      throw new ApiError(message, response.status, data);
    }
    return data;
  }

  // ---------------------------------------------------------------- formatting
  function toDate(ts) { return new Date(Number(ts) * 1000); }
  function pad(n) { return String(n).padStart(2, "0"); }
  function fmtTime(ts) {
    if (!ts) return "—";
    const d = toDate(ts);
    const now = new Date();
    const time = `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
    if (d.toDateString() === now.toDateString()) return `Today ${time}`;
    const y = new Date(now); y.setDate(now.getDate() - 1);
    if (d.toDateString() === y.toDateString()) return `Yesterday ${time}`;
    return `${d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: d.getFullYear() !== now.getFullYear() ? "numeric" : undefined })} ${time}`;
  }
  function fmtFull(ts) {
    if (!ts) return "—";
    const d = toDate(ts);
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  }
  function rel(ts) {
    if (!ts) return "—";
    const diff = Date.now() / 1000 - Number(ts);
    const abs = Math.abs(diff);
    const f = (n, u) => `${Math.round(n)} ${u}${Math.round(n) === 1 ? "" : "s"}`;
    let s;
    if (abs < 45) s = "a few seconds";
    else if (abs < 3600) s = f(abs / 60, "minute");
    else if (abs < 86400) s = f(abs / 3600, "hour");
    else s = f(abs / 86400, "day");
    return diff >= 0 ? `${s} ago` : `in ${s}`;
  }
  function duration(seconds) {
    if (seconds === null || seconds === undefined) return "unknown";
    if (seconds <= 0) return "expired";
    const m = Math.floor(seconds / 60);
    if (m < 60) return `${m} min`;
    const hrs = Math.floor(m / 60);
    if (hrs < 48) return `${hrs} h ${m % 60} min`;
    return `${Math.floor(hrs / 24)} days`;
  }
  function num(v) {
    if (v === null || v === undefined || v === "") return "—";
    const n = Number(v);
    if (!Number.isFinite(n)) return String(v);
    return n.toLocaleString(undefined, { maximumFractionDigits: 6 });
  }
  function today() {
    const d = new Date();
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  }

  const ORDER_STATUS = {
    dry_run: ["Dry run", "tone-blue"],
    sent: ["Sent", "tone-green"],
    failed: ["Failed", "tone-red"],
    error: ["Error", "tone-red"],
    rejected: ["Rejected", "tone-amber"],
    config_error: ["Config error", "tone-amber"],
    login_required: ["Login needed", "tone-purple"],
    working: ["Working", "tone-blue"],
    filled: ["Filled", "tone-green"],
    partially_filled: ["Partly filled", "tone-amber"],
    cancelled: ["Cancelled", "tone-gray"],
    rh_rejected: ["Rejected by Robinhood", "tone-red"],
    awaiting_approval: ["Awaiting approval", "tone-purple"],
    approval_expired: ["Approval expired", "tone-gray"],
    dry_run_invalid: ["Dry run invalid", "tone-amber"],
  };
  const ALERT_STATUS = {
    accepted: ["Accepted", "tone-green"],
    rejected: ["Rejected", "tone-amber"],
    unauthorized: ["Wrong secret", "tone-red"],
    invalid: ["Not JSON", "tone-red"],
    blocked: ["Blocked IP", "tone-red"],
    paused: ["Paused", "tone-gray"],
  };

  function badge(status, map) {
    const [label, tone] = (map || ORDER_STATUS)[status] || [status || "unknown", "tone-gray"];
    return h("span", { class: `badge ${tone}` }, String(label).replace("Robinhood", brokerName()));
  }
  function modeTag(live) {
    return live ? h("span", { class: "tag live" }, "LIVE") : h("span", { class: "tag dry" }, "DRY");
  }
  function sideCell(side) {
    if (!side) return h("span", { class: "muted" }, "—");
    return h("span", { class: side === "buy" ? "side-buy" : side === "sell" ? "side-sell" : "" }, side.toUpperCase());
  }

  // ---------------------------------------------------------------- JSON view
  function jsonView(value) {
    const pre = h("pre", { class: "json" });
    let text;
    try { text = JSON.stringify(value, null, 2); } catch (e) { text = String(value); }
    if (text === undefined) text = "null";
    const re = /("(?:\\u[a-fA-F0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(?:true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)/g;
    let last = 0;
    let m;
    while ((m = re.exec(text)) !== null) {
      if (m.index > last) pre.appendChild(document.createTextNode(text.slice(last, m.index)));
      const token = m[0];
      let cls = "n";
      if (token.startsWith('"')) cls = m[2] ? "k" : "s";
      else if (/true|false|null/.test(token)) cls = "b";
      pre.appendChild(h("span", { class: cls }, token));
      last = re.lastIndex;
    }
    if (last < text.length) pre.appendChild(document.createTextNode(text.slice(last)));
    return pre;
  }

  // ---------------------------------------------------------------- toasts
  function toast(message, type = "success", ms = 4200) {
    const box = document.getElementById("toasts");
    const name = type === "error" ? "x" : type === "info" ? "info" : "ok";
    const el = h("div", { class: `toast ${type}`, role: "status" }, icon(name), h("div", { class: "msg" }, message),
      h("button", { class: "btn ghost sm icon", "aria-label": "Close", onclick: () => el.remove() }, icon("close")));
    box.appendChild(el);
    setTimeout(() => el.remove(), ms);
  }

  async function copyText(text, label = "Copied") {
    try {
      await navigator.clipboard.writeText(text);
    } catch (e) {
      const ta = h("textarea", { style: { position: "fixed", opacity: "0" } });
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); } catch (err) { /* ignore */ }
      ta.remove();
    }
    toast(label, "success", 1800);
  }

  // ---------------------------------------------------------------- drawer & modal
  let activeDrawer = null;
  function closeDrawer() {
    if (activeDrawer) { activeDrawer.forEach((el) => el.remove()); activeDrawer = null; }
  }
  function openDrawer(title, sub, buildBody) {
    closeDrawer();
    const body = h("div", { class: "drawer-body" }, h("div", { class: "loading" }, h("span", { class: "spinner" }), "Loading…"));
    const overlay = h("div", { class: "overlay", onclick: closeDrawer });
    const drawer = h("aside", { class: "drawer", role: "dialog", "aria-label": title },
      h("div", { class: "drawer-head" },
        h("div", null, h("h2", null, title), sub ? h("div", { class: "sub" }, sub) : null),
        h("button", { class: "btn ghost icon", "aria-label": "Close", onclick: closeDrawer }, icon("close"))),
      body);
    document.body.append(overlay, drawer);
    activeDrawer = [overlay, drawer];
    Promise.resolve()
      .then(() => buildBody())
      .then((nodes) => { clear(body); append(body, [nodes]); })
      .catch((e) => { clear(body); body.appendChild(errorBox(e)); });
  }

  function confirmModal({ title, text, confirmLabel = "Confirm", danger = false, typeToConfirm = null }) {
    return new Promise((resolve) => {
      const input = typeToConfirm ? h("input", { class: "input", placeholder: `Type ${typeToConfirm}`, autocomplete: "off" }) : null;
      const okBtn = h("button", { class: `btn ${danger ? "danger" : "primary"}`, disabled: !!typeToConfirm }, confirmLabel);
      const overlay = h("div", { class: "overlay" });
      const done = (value) => { overlay.remove(); modal.remove(); document.removeEventListener("keydown", onKey); resolve(value); };
      const onKey = (e) => {
        if (e.key === "Escape") done(false);
        if (e.key === "Enter" && !okBtn.disabled) done(true);
      };
      if (input) input.addEventListener("input", () => { okBtn.disabled = input.value.trim() !== typeToConfirm; });
      okBtn.addEventListener("click", () => done(true));
      overlay.addEventListener("click", () => done(false));
      const modal = h("div", { class: "modal", role: "dialog" },
        h("div", { class: "modal-body" },
          h("h3", null, h("span", { class: `modal-icon ${danger ? "tone-red" : "tone-indigo"}` }, icon(danger ? "alert" : "info")), title),
          typeof text === "string" ? h("p", null, text) : text,
          input ? h("div", { class: "field" }, h("label", null, `Type ${typeToConfirm} to continue`), input) : null),
        h("div", { class: "modal-foot" }, h("button", { class: "btn", onclick: () => done(false) }, "Cancel"), okBtn));
      document.body.append(overlay, modal);
      document.addEventListener("keydown", onKey);
      setTimeout(() => (input || okBtn).focus(), 30);
    });
  }

  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && activeDrawer && !document.querySelector(".modal")) closeDrawer(); });

  // ---------------------------------------------------------------- building blocks
  function errorBox(e) {
    // Not an error: the broker is simply not connected yet. Say so calmly.
    if (e && e.data && e.data.login_required) {
      return h("div", { class: "banner amber" }, icon("plug"),
        h("div", { class: "grow" }, h("b", null, `${brokerName()} is not connected. `), h("span", { class: "text" }, "Connect your account to use this page.")));
    }
    return h("div", { class: "banner red" }, icon("x"),
      h("div", { class: "grow" }, h("b", null, "Something went wrong"), h("div", { class: "text" }, e && e.message ? e.message : String(e))));
  }
  function emptyState(title, text, iconName = "inbox") {
    return h("div", { class: "empty" }, icon(iconName), h("b", null, title), text ? h("div", null, text) : null);
  }
  function loadingBox(text = "Loading…") {
    return h("div", { class: "loading" }, h("span", { class: "spinner" }), text);
  }
  function card(title, sub, body, actions) {
    return h("section", { class: "card" },
      title ? h("div", { class: "card-head" }, h("div", null, h("h3", null, title), sub ? h("div", { class: "sub" }, sub) : null), actions || null) : null,
      body);
  }
  function kv(pairs, wide) {
    const dl = h("dl", { class: wide ? "kv wide" : "kv" });
    for (const [k, v] of pairs) {
      if (v === undefined) continue;
      put(dl, h("dt", null, k), h("dd", null, v === null || v === "" ? h("span", { class: "muted" }, "—") : v));
    }
    return dl;
  }

  function dataTable({ columns, rows, onRow, empty, compact }) {
    if (!rows || !rows.length) return empty || emptyState("Nothing here yet");
    const thead = h("thead", null, h("tr", null, columns.map((c) => h("th", { class: c.cls || null }, c.label))));
    const tbody = h("tbody");
    for (const row of rows) {
      const tr = h("tr", { class: onRow ? "clickable" : null, onclick: onRow ? () => onRow(row) : null },
        columns.map((c) => {
          const value = c.render ? c.render(row) : row[c.key];
          return h("td", { class: c.cls || null, dataset: { label: c.label || "" } }, value === null || value === undefined || value === "" ? h("span", { class: "muted" }, "—") : value);
        }));
      tbody.appendChild(tr);
    }
    return h("div", { class: "table-wrap" }, h("table", { class: `stack${compact ? " compact" : ""}` }, thead, tbody));
  }

  function pager(result, onPage) {
    const { page, pages, total, size } = result;
    const from = total ? (page - 1) * size + 1 : 0;
    const to = Math.min(total, page * size);
    return h("div", { class: "table-foot" },
      h("span", null, total ? `${num(from)}–${num(to)} of ${num(total)}` : "No results"),
      h("div", { class: "btn-row" },
        h("button", { class: "btn sm", disabled: page <= 1, onclick: () => onPage(page - 1) }, "Previous"),
        h("span", { class: "small" }, `Page ${page} of ${pages}`),
        h("button", { class: "btn sm", disabled: page >= pages, onclick: () => onPage(page + 1) }, "Next")));
  }

  function selectInput(options, value, onChange, attrs = {}) {
    const sel = h("select", { class: "input", ...attrs, onchange: (e) => onChange(e.target.value) },
      options.map(([v, label]) => h("option", { value: v }, label)));
    sel.value = value;
    return sel;
  }

  function debounce(fn, ms) {
    let t;
    return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
  }

  function switchInput(checked, onChange, label) {
    const input = h("input", { type: "checkbox", checked, "aria-label": label || "toggle" });
    input.addEventListener("change", (e) => onChange(e.target.checked, input));
    return h("label", { class: "switch" }, input, h("span"));
  }

  // =========================================================================
  // State, shell, router
  // =========================================================================
  const state = {
    session: null,
    overview: null,
    timers: [],
    route: null,
    alertFilters: { status: "", q: "", date_from: "", date_to: "", page: 1 },
    orderFilters: { status: "", asset: "", live: "", q: "", date_from: "", date_to: "", page: 1 },
    rhTab: "connection",
    gwTab: "connection",
    // which broker this person trades with. Set from /api/session and /api/overview.
    broker: "robinhood",
    brokerLabel: "Robinhood",
    country: "US",
    market: "US",
    currency: "USD",
    currencySymbol: "$",
    fractional: true,
    hasOptions: true,
    minInvest: 500,
  };

  // Everything that depends on the country arrives with most API answers.
  function applyBroker(o) {
    if (!o) return;
    if (o.broker) { state.broker = o.broker; state.brokerLabel = o.broker_label || (o.broker === "groww" ? "Groww" : "Robinhood"); }
    if (o.country) state.country = o.country;
    if (o.market) state.market = o.market;
    if (o.currency) state.currency = o.currency;
    if (o.currency_symbol) state.currencySymbol = o.currency_symbol;
    if (typeof o.fractional === "boolean") state.fractional = o.fractional;
    if (typeof o.options === "boolean") state.hasOptions = o.options;
    if (typeof o.min_invest === "number") state.minInvest = o.min_invest;
  }
  const isGroww = () => state.broker === "groww";
  const brokerName = () => state.brokerLabel || "Robinhood";
  const brokerPageId = () => (isGroww() ? "groww" : "robinhood");

  const BASE_PAGES = [
    { id: "dashboard", label: "Dashboard", icon: "dashboard", group: "Monitor" },
    { id: "auto", label: "Auto trading", icon: "activity", group: "Monitor" },
    { id: "orders", label: "Orders", icon: "orders", group: "Monitor" },
    { id: "logs", label: "Logs", icon: "logs", group: "Monitor" },
    { id: "trade", label: "Trade", icon: "bolt", group: "Trading" },
    { id: "robinhood", label: "Robinhood", icon: "robinhood", group: "Trading" },
    { id: "settings", label: "Settings", icon: "settings", group: "Trading" },
    { id: "tickers", label: "Tickers", icon: "alerts", group: "Admin", admin: true },
    { id: "users", label: "Users", icon: "users", group: "Admin", admin: true },
    { id: "setup", label: "Setup guide", icon: "guide", group: "Admin", admin: true },
    { id: "test", label: "Order tester", icon: "test", group: "Admin", admin: true },
    { id: "tools", label: "Robinhood tools", icon: "tools", group: "Admin", admin: true },
    { id: "alerts", label: "Old alerts", icon: "alerts", group: "Admin", admin: true, hidden: true },
  ];

  // The broker page and the tools page are named after the broker this person uses.
  function pages() {
    return BASE_PAGES.map((p) => {
      if (p.id === "robinhood") return isGroww() ? { ...p, id: "groww", label: "Groww" } : p;
      if (p.id === "tools") return { ...p, label: `${brokerName()} tools` };
      if (p.id === "logs") return { ...p, label: isAdmin() ? "Logs" : "Activity" };
      return p;
    });
  }

  function addTimer(fn, ms) { state.timers.push(setInterval(fn, ms)); }

  // Live updates: a tiny request every 2 seconds tells us when something changed
  // (new alert, new order, a fill, mode switch). Only then is the page data reloaded.
  const TERMINAL = ["filled", "cancelled", "rh_rejected", "approval_expired", "failed", "error", "rejected", "config_error", "login_required"];
  let lastPulse = "";
  async function pulseTick() {
    if (document.hidden) return;
    let p;
    try { p = await api("/api/pulse"); } catch (e) { return; }
    const key = JSON.stringify(p);
    if (key === lastPulse) return;
    const first = lastPulse === "";
    lastPulse = key;
    if (first) return;
    updateStatus();
    if (state.onChange) { try { state.onChange(p); } catch (e) { /* page will catch up on the next change */ } }
  }
  function fillText(o) {
    if (!o.filled_qty) return null;
    return `${num(o.filled_qty)}${o.avg_price ? ` at ${money(o.avg_price)}` : ""}`;
  }
  function stopTimers() { state.timers.forEach(clearInterval); state.timers = []; }

  let shell = null;

  function renderShell() {
    const root = clear(document.getElementById("root"));
    const nav = h("nav", { class: "nav", "aria-label": "Pages" });
    let group = null;
    for (const p of pages()) {
      if ((p.admin && !isAdmin()) || p.hidden) continue;
      if (p.group !== group) { group = p.group; nav.appendChild(h("div", { class: "nav-label" }, group)); }
      nav.appendChild(h("a", { href: `/${p.id}`, dataset: { page: p.id } }, icon(p.icon), h("span", null, p.label)));
    }
    const modeLine = h("div", { class: "status-line" });
    const rhLine = h("div", { class: "status-line" });
    const foot = h("div", { class: "sidebar-foot" }, h("div", { class: "side-card" }, modeLine, rhLine));
    const me = state.session.user;
    foot.appendChild(h("div", { class: "user-chip" },
      h("span", { class: "avatar", "aria-hidden": "true" }, (me.name || me.email).trim().slice(0, 1).toUpperCase()),
      h("a", { class: "user-text", href: "/settings", title: "Your account" }, h("b", null, me.name || me.email.split("@")[0]), h("span", null, me.email)),
      h("button", { class: "btn sm ghost icon", "aria-label": "Sign out", title: "Sign out", onclick: doLogout }, icon("logout"))));
    const sidebar = h("aside", { class: "sidebar" },
      h("div", { class: "brand" },
        h("div", { class: "brand-logo" }, svg("svg", { viewBox: "0 0 24 24", width: "19", height: "19", fill: "none", stroke: "#fff", "stroke-width": "2.6", "stroke-linecap": "round", "stroke-linejoin": "round" }, svg("path", { d: "M4 16l5-5 4 4 7-8" }))),
        h("div", null, h("div", { class: "brand-name" }, "ProfitBridge"), h("div", { class: "brand-sub" }, `TradingView to ${brokerName()}`))),
      countrySwitch(), nav, foot);

    const title = h("h1");
    const topRight = h("div", { class: "btn-row" });
    const modePill = h("a", { class: "pill", href: "/auto", title: "Auto trading" });
    const rhPill = h("a", { class: "pill hide-sm", href: `/${brokerPageId()}`, title: `${brokerName()} connection` });
    const pauseBtn = h("button", { class: "btn sm round", onclick: togglePause });
    const themeBtn = h("button", { class: "btn sm icon round ghost", "aria-label": "Switch theme", title: "Switch theme", onclick: toggleTheme });
    const topbar = h("header", { class: "topbar" },
      h("button", { class: "btn ghost icon menu-btn", "aria-label": "Menu", onclick: () => sidebar.classList.toggle("open") }, icon("menu")),
      title, h("div", { class: "spacer" }), topRight,
      h("div", { class: "top-status" }, modePill, rhPill, pauseBtn, themeBtn));
    const content = h("div", { class: "content" });
    const main = h("div", { class: "main" }, topbar, content);
    root.appendChild(h("div", { class: "app" }, sidebar, main));
    window.addEventListener("scroll", () => topbar.classList.toggle("scrolled", window.scrollY > 8), { passive: true });
    content.addEventListener("click", () => sidebar.classList.remove("open"));
    shell = { sidebar, nav, title, topRight, content, modeLine, rhLine, themeBtn, modePill, rhPill, pauseBtn };
    state.shellBroker = state.broker;
    updateThemeButton();
    paintStatus(state.overview);
    updateStatus();
  }

  function updateThemeButton() {
    if (!shell) return;
    const dark = document.documentElement.dataset.theme === "dark";
    clear(shell.themeBtn).appendChild(icon(dark ? "sun" : "moon"));
  }

  function toggleTheme() {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("tb-theme", next); } catch (e) { /* ignore */ }
    updateThemeButton();
  }

  async function doLogout() {
    try { await api("/api/logout", { method: "POST" }); } catch (e) { /* ignore */ }
    try { state.session = await api("/api/session"); } catch (e) { state.session = { authed: false, signup_allowed: true }; }
    state.overview = null;
    renderAuth("login");
  }

  async function togglePause() {
    const paused = !(state.overview && state.overview.paused);
    try {
      await api("/api/pause", { method: "POST", body: { paused } });
      toast(paused ? "Auto trading paused. Signals are skipped for your account." : "Auto trading resumed", paused ? "info" : "success");
      await updateStatus();
      if (["dashboard", "settings", "auto"].includes(state.route)) route();
    } catch (e) { toast(e.message, "error"); }
  }

  function paintStatus(o) {
    if (!shell || !o) return;
    applyBroker(o);
    const live = o.mode === "live";
    const rh = o.robinhood;
    const ok = rh.logged_in && !rh.login_problem;
    const auto = o.auto || { following: 0 };
    const modeDot = o.paused ? "amber" : auto.following ? "green" : "";
    const modeText = o.paused ? "Auto trading paused" : auto.following ? `${auto.following} subscription${auto.following === 1 ? "" : "s"}` : "No subscriptions yet";
    void live;
    put(clear(shell.modePill), h("span", { class: `dot ${modeDot}` }), modeText);
    shell.rhPill.href = `/${brokerPageId()}`;
    put(clear(shell.rhPill), h("span", { class: `dot ${ok ? "green" : "red"}` }), h("span", { class: "long" }, `${brokerName()} ${ok ? "connected" : "offline"}`));
    put(clear(shell.pauseBtn), icon(o.paused ? "play" : "pause"), o.paused ? "Resume" : "Pause");
    shell.pauseBtn.title = o.paused ? "Trade the signals in your account again" : "Skip all signals for your account until you resume";
    put(clear(shell.modeLine), h("span", { class: `dot ${modeDot}` }), modeText);
    put(clear(shell.rhLine), h("span", { class: `dot ${ok ? "green" : "red"}` }), `${brokerName()} ${ok ? "connected" : "offline"}`);
  }

  async function updateStatus() {
    if (!shell) return;
    try {
      const o = await api("/api/overview");
      state.overview = o;
      paintStatus(o);
    } catch (e) { /* shown on pages */ }
  }

  function setActiveNav(id) {
    for (const a of shell.nav.querySelectorAll("a")) a.classList.toggle("active", a.dataset.page === id);
  }

  async function route() {
    if (!state.session) return;
    applyBroker(state.session);
    if (state.overview) applyBroker(state.overview);   // the overview is the freshest source
    if (location.hash.startsWith("#/")) history.replaceState(null, "", location.hash.slice(1));  // old #/page links
    const id = location.pathname.replace(/^\/+|\/+$/g, "") || "dashboard";
    if (state.leaveConnect) { state.leaveConnect(); state.leaveConnect = null; }
    if (!state.session.authed) { renderAuth(id === "signup" ? "signup" : "login"); return; }
    if (id === "connect") { renderConnect(); return; }
    // First thing after signing in: connect Robinhood (once per browser session, unless skipped).
    let skipped = false;
    try { skipped = sessionStorage.getItem("tb-skip-connect") === "1"; } catch (e) { /* fine */ }
    const connected = state.session.broker_connected !== undefined ? state.session.broker_connected : state.session.robinhood_connected;
    if ((!connected || !state.session.country_chosen) && !skipped && (id === "dashboard" || id === "login" || id === "signup")) {
      history.replaceState(null, "", "/connect");
      renderConnect();
      return;
    }
    if (id === "login" || id === "signup") history.replaceState(null, "", "/dashboard");
    if (shell && state.shellBroker !== state.broker) { leaveShell(); }   // the country changed: rebuild the sidebar
    if (!shell) renderShell();
    const known = pages().find((p) => p.id === id && (!p.admin || isAdmin()));
    const page = known ? id : "dashboard";
    if (!known && (id === "robinhood" || id === "groww")) history.replaceState(null, "", `/${brokerPageId()}`);
    stopTimers();
    state.onChange = null;
    closeDrawer();
    shell.sidebar.classList.remove("open");
    setActiveNav(page);
    state.route = page;
    const def = pages().find((p) => p.id === page);
    shell.title.textContent = def.label;
    document.title = `${def.label} · ProfitBridge`;
    clear(shell.topRight);
    clear(shell.content).appendChild(loadingBox());
    // Remember the state of things before the page reads its data, so a change
    // that lands while it loads is still noticed by the next pulse.
    try { lastPulse = JSON.stringify(await api("/api/pulse")); } catch (e) { /* the pulse timer will set it */ }
    try {
      await RENDER[page](shell.content, shell.topRight);
    } catch (e) {
      if (!shell || (e instanceof ApiError && e.status === 401 && !state.session.authed)) return;
      clear(shell.content).appendChild(errorBox(e));
    }
    addTimer(pulseTick, 2000);
    addTimer(updateStatus, 60000);
  }

  // ---------------------------------------------------------------- Sign in / create account
  const isAdmin = () => !!(state.session && state.session.user && state.session.user.is_admin);
  function brandMark() {
    return h("div", { class: "brand", style: { padding: "0" } },
      h("div", { class: "brand-logo" }, svg("svg", { viewBox: "0 0 24 24", width: "19", height: "19", fill: "none", stroke: "#fff", "stroke-width": "2.6", "stroke-linecap": "round", "stroke-linejoin": "round" }, svg("path", { d: "M4 16l5-5 4 4 7-8" }))),
      h("div", null, h("div", { class: "brand-name" }, "ProfitBridge"),
        h("div", { class: "brand-sub" }, state.session && state.session.country_chosen === false
          ? "TradingView to your broker" : `TradingView to ${brokerName()}`)));
  }
  // The country menu in the sidebar: India shows the Groww account, United States the Robinhood accounts.
  // Both logins stay saved, so switching back and forth never asks to connect again.
  function countrySwitch() {
    const list = (state.session && state.session.countries) || [];
    if (list.length < 2) return null;
    const box = h("div", { class: "country-switch", role: "group", "aria-label": "Country you trade in" });
    let busy = false;
    const choose = async (c) => {
      if (busy || c.code === state.country) return;
      const following = ((state.overview || {}).auto || {}).following || 0;
      if (following && !(await confirmModal({
        title: `Switch to ${c.label}?`,
        text: `You will see and trade your ${c.broker_label} account. Your ${following} ${brokerName()} subscription${following === 1 ? "" : "s"} stay saved, `
          + `but their signals are skipped until you switch back. Positions you hold at ${brokerName()} are not sold.`,
        confirmLabel: `Switch to ${c.label}`,
      }))) return;
      busy = true;
      box.classList.add("busy");
      try {
        applyBroker(await api("/api/broker/country", { method: "POST", body: { country: c.code } }));
        state.session = await api("/api/session");
        applyBroker(state.session);
        state.overview = null;
        state.gwTab = "connection";
        state.rhTab = state.session.broker_connected && !isGroww() ? "accounts" : "connection";
        try { sessionStorage.setItem("tb-skip-connect", "1"); } catch (e) { /* fine */ }
        history.pushState(null, "", `/${brokerPageId()}`);
        toast(`${c.label}: showing your ${c.broker_label} account`);
        await route();
        updateStatus();
      } catch (e) { toast(e.message, "error", 6000); busy = false; box.classList.remove("busy"); }
    };
    for (const c of list) {
      const on = c.code === state.country;
      box.appendChild(h("button", { type: "button", class: `country-opt${on ? " active" : ""}`, "aria-pressed": on ? "true" : "false",
        dataset: { country: c.code }, title: `${c.label}: ${c.broker_label} (${c.currency})`, onclick: () => choose(c) },
        h("span", { class: "country-text" }, h("b", null, c.label), h("span", null, c.broker_label))));
    }
    return box;
  }

  function leaveShell() {
    shell = null;
    stopTimers();
    state.onChange = null;
    closeDrawer();
    hideTip();
  }

  function renderAuth(mode) {
    leaveShell();
    const s = state.session || {};
    if (mode === "signup" && !s.signup_allowed) mode = "login";
    if (s.first_account) mode = "signup";
    const wanted = mode === "signup" ? "/signup" : "/login";
    if (location.pathname !== wanted) history.replaceState(null, "", wanted);
    document.title = `${mode === "signup" ? "Create account" : "Sign in"} · ProfitBridge`;
    const signup = mode === "signup";

    const name = h("input", { class: "input", id: "au-name", placeholder: "Your name", autocomplete: "name", maxlength: "80" });
    const email = h("input", { class: "input", id: "au-email", type: "email", placeholder: "you@example.com", autocomplete: signup ? "email" : "username", required: true });
    const password = h("input", { class: "input", id: "au-pass", type: "password", placeholder: signup ? "At least 8 characters" : "Your password",
      autocomplete: signup ? "new-password" : "current-password", required: true, minlength: signup ? "8" : null });
    const showBtn = h("button", { type: "button", class: "btn sm ghost icon in-input", "aria-label": "Show password", title: "Show password", onclick: () => {
      password.type = password.type === "password" ? "text" : "password";
    } }, icon("eye"));
    const err = h("div", { class: "form-error", role: "alert" });
    const btn = h("button", { class: "btn primary block", type: "submit" }, signup ? "Create account" : "Sign in");
    const form = h("form", { class: "card auth-card", novalidate: true, onsubmit: async (e) => {
      e.preventDefault();
      err.textContent = "";
      if (!email.value.trim()) { err.textContent = "Enter your email address"; email.focus(); return; }
      if (signup && password.value.length < 8) { err.textContent = "The password needs at least 8 characters"; password.focus(); return; }
      if (!password.value) { err.textContent = "Enter your password"; password.focus(); return; }
      btn.disabled = true;
      put(clear(btn), h("span", { class: "spinner" }), signup ? "Creating your account…" : "Signing in…");
      try {
        state.session = await api(signup ? "/api/signup" : "/api/login", { method: "POST", body: { email: email.value, password: password.value, name: name.value } });
        state.overview = null;
        try { sessionStorage.removeItem("tb-skip-connect"); } catch (ex) { /* fine */ }
        history.replaceState(null, "", "/dashboard");
        route();
      } catch (ex) {
        err.textContent = ex.message;
        btn.disabled = false;
        put(clear(btn), signup ? "Create account" : "Sign in");
        password.select();
      }
    } },
      brandMark(),
      h("div", null, h("h2", { class: "auth-title" }, signup ? (s.first_account ? "Create the first account" : "Create your account") : "Sign in"),
        h("p", { class: "auth-sub" }, signup
          ? (s.first_account ? "This account becomes the administrator of this ProfitBridge." : "Then connect your Robinhood and see your portfolio.")
          : "Welcome back. Your portfolio is waiting.")),
      signup ? h("div", { class: "field" }, h("label", { for: "au-name" }, "Name"), name) : null,
      h("div", { class: "field" }, h("label", { for: "au-email" }, "Email"), email),
      h("div", { class: "field" }, h("label", { for: "au-pass" }, "Password"), h("div", { class: "input-wrap" }, password, showBtn)),
      err, btn,
      s.first_account ? null : signup
        ? h("p", { class: "auth-switch" }, "Already have an account? ", h("a", { href: "/login", onclick: (e) => { e.preventDefault(); renderAuth("login"); } }, "Sign in"))
        : s.signup_allowed ? h("p", { class: "auth-switch" }, "New here? ", h("a", { href: "/signup", onclick: (e) => { e.preventDefault(); renderAuth("signup"); } }, "Create an account"))
          : h("p", { class: "auth-switch" }, "New accounts are turned off. Ask the administrator."));
    put(clear(document.getElementById("root")), h("div", { class: "login-wrap" }, form));
    setTimeout(() => (signup ? name : email).focus(), 30);
  }

  // ---------------------------------------------------------------- Connect your Robinhood (first step after sign in)
  // Last step of the Robinhood sign-in on a hosted install.
  // Robinhood's Agentic Trading only returns to http://127.0.0.1:8765/callback: sending it to
  // https://profitbridge.ai was tried and Robinhood refused it (robinhood.com/oauth/error). On a
  // server that page cannot load, so the person copies its address and comes back. This picks the
  // address up from the clipboard (on returning to the tab, on Ctrl+V anywhere, or on the button)
  // and finishes. There is no text box to fill in.
  const IS_LOCAL = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);
  // Robinhood's return address in any form: on 127.0.0.1 / localhost, or with this site's name put in its place.
  // On a hosted install the webhook address is this site's own address, whatever PUBLIC_URL says
  // (a quick tunnel started by mistake would otherwise show a temporary address).
  const hookUrl = (fromServer) => (IS_LOCAL ? fromServer : `${location.origin}/webhook`);
  const RH_RETURN_RE = /\/callback\?.*(code|error)=/;

  function clipboardFinish(onState) {
    let busy = false;
    let tried = "";
    const btn = h("button", { class: "btn primary", type: "submit" }, icon("check"), "Finish connecting");
    const input = h("input", { class: "input", placeholder: "Paste the address here: http://127.0.0.1:8765/callback?code=…", autocomplete: "off", spellcheck: "false", "aria-label": "Address of the page Robinhood ended on" });
    const box = h("form", { class: "rh-finish", onsubmit: (e) => { e.preventDefault(); if (input.value.trim()) use(input.value, true); else fromClipboard(true); } },
      h("div", { class: "rh-finish-text" },
        h("b", null, "Last step. "),
        "After you approve, Robinhood ends on a page that says ", h("i", null, "This site can't be reached"),
        ". That is normal for Robinhood's agent sign-in. Copy that page's address (click the address bar, press Ctrl+C) and paste it here."),
      h("div", { class: "rh-finish-row" }, input, btn),
      h("div", { class: "small muted" }, "Coming back to this tab with the address copied, or pressing Ctrl+V anywhere on this page, also connects."));

    async function finishWith(text) {
      if (busy) return;
      busy = true;
      btn.disabled = true;
      try { onState(await api("/api/robinhood/login/complete", { method: "POST", body: { url: text } })); }
      catch (ex) { toast(ex.message, "error", 7000); }
      busy = false;
      btn.disabled = false;
    }
    function use(text, manual) {
      text = (text || "").trim();
      if (!RH_RETURN_RE.test(text)) {
        if (manual) toast("That is not the address Robinhood ended on. Copy the whole address bar of that page: it starts with http://127.0.0.1:8765/callback?code=", "error", 8000);
        return;
      }
      if (text === tried && !manual) return;
      tried = text;
      input.value = text;
      finishWith(text);
    }
    async function fromClipboard(manual) {
      if (!document.contains(box)) { stop(); return; }
      if (busy || !navigator.clipboard || !navigator.clipboard.readText) {
        if (manual && !busy) { toast("Paste the address into the box first.", "error", 6000); input.focus(); }
        return;
      }
      try { use(await navigator.clipboard.readText(), manual); }
      catch (ex) {
        if (manual) { toast("Paste the address into the box first.", "error", 6000); input.focus(); }
      }
    }
    const onFocus = () => fromClipboard(false);
    const onVisible = () => { if (document.visibilityState === "visible") fromClipboard(false); };
    const onPaste = (e) => {
      if (!document.contains(box)) { stop(); return; }
      const text = e.clipboardData ? e.clipboardData.getData("text") : "";
      if (RH_RETURN_RE.test(text)) { e.preventDefault(); use(text, true); }
    };
    function stop() {
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onVisible);
      document.removeEventListener("paste", onPaste);
    }
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onVisible);
    document.addEventListener("paste", onPaste);
    return box;
  }

  // Does this sign-in need the copy step? Not when the dashboard runs on the same computer
  // (the bridge catches the return itself), nor if Robinhood ever returns to the domain.
  const rhNeedsCopy = (ls) => !(ls && ls.public_redirect) && !IS_LOCAL;

  // ---------------------------------------------------------------- Robinhood, second way: email and password
  // One step and no return address, so it also works from the hosted site. The password goes
  // to the bridge once, is used for that sign-in and is not stored. Robinhood may then ask the
  // person to approve in its app, or for a code (text message, email, authenticator app); the
  // bridge reports what it is waiting for in /api/robinhood/status under "signin".
  const RH_CODE_TEXT = {
    sms: ["Code from the text message", "Robinhood sent a code by text message to your phone."],
    email: ["Code from the email", "Robinhood sent a code to your email address."],
    app: ["Code from your authenticator app", "Open your authenticator app and type the current Robinhood code."],
  };

  function rhSignInForm(onDone, opts = {}) {
    let polling = false, remembered = "";
    const box = h("div", { class: "rh-signin" });
    const live = () => document.contains(box);

    function showForm(error) {
      const email = h("input", { class: "input", type: "email", name: "rh-email", value: remembered, placeholder: "Your Robinhood email", autocomplete: "off", spellcheck: "false", required: true, "aria-label": "Robinhood email" });
      const password = h("input", { class: "input", type: "password", name: "rh-password", placeholder: "Your Robinhood password", autocomplete: "off", required: true, "aria-label": "Robinhood password" });
      const showBtn = h("button", { type: "button", class: "btn sm ghost icon in-input", "aria-label": "Show password", title: "Show password", onclick: () => {
        password.type = password.type === "password" ? "text" : "password";
      } }, icon("eye"));
      const btn = h("button", { class: "btn primary block", type: "submit" }, icon("key"), "Sign in to Robinhood");
      put(clear(box),
        error ? h("div", { class: "banner red" }, icon("x"), h("div", { class: "grow text" }, h("b", null, "That did not work. "), error)) : null,
        h("form", { class: "rh-signin-form", autocomplete: "off", onsubmit: async (e) => {
          e.preventDefault();
          const body = { username: email.value.trim(), password: password.value, slot: opts.slot || "" };
          if (!body.username || !body.password) return;
          remembered = body.username;
          btn.disabled = true; email.disabled = true; password.disabled = true;
          put(clear(btn), h("span", { class: "spinner" }), "Signing in to Robinhood…");
          try {
            const st = await api("/api/robinhood/signin", { method: "POST", body });
            password.value = "";
            onState(st);
          } catch (ex) { password.value = ""; if (live()) showForm(ex.message); }
        } },
          h("div", { class: "field" }, h("label", { class: "label" }, "Robinhood email"), email),
          h("div", { class: "field" }, h("label", { class: "label" }, "Robinhood password"), h("div", { class: "input-wrap" }, password, showBtn)),
          btn),
        h("p", { class: "small muted" }, "Your password is sent to Robinhood for this one sign-in. ProfitBridge does not store it and does not write it to any log. Robinhood may ask you to approve on your phone, or for a code."));
      if (opts.focus !== false) setTimeout(() => { if (live()) (remembered ? password : email).focus(); }, 30);
    }

    const cancelBtn = () => h("button", { class: "btn ghost", type: "button", onclick: async () => {
      await api("/api/robinhood/signin/cancel", { method: "POST" }).catch(() => {});
      if (live()) showForm();
    } }, "Cancel");

    function showWorking(st) {
      put(clear(box), h("div", { class: "connect-wait" }, h("span", { class: "spinner" }), h("b", null, st.message || "Signing in to Robinhood…")),
        h("div", { class: "btn-row" }, cancelBtn()));
    }

    function showApprove() {
      put(clear(box),
        h("div", { class: "connect-wait" }, h("span", { class: "spinner" }), h("b", null, "Waiting for you to approve in the Robinhood app…")),
        h("ol", { class: "steps" },
          h("li", null, "Open the ", h("b", null, "Robinhood app"), " on your phone."),
          h("li", null, "Robinhood asks whether this sign-in is you. Tap ", h("b", null, "Yes, it's me"), "."),
          h("li", null, "Come back here. This page continues by itself.")),
        h("div", { class: "btn-row" }, cancelBtn()));
    }

    function showCode(st) {
      const need = st.need || {};
      const [label, hint] = RH_CODE_TEXT[need.via] || ["Code from Robinhood", "Robinhood asked for a verification code."];
      const code = h("input", { class: "input mono-input", inputmode: "numeric", autocomplete: "one-time-code", maxlength: "12", placeholder: "123456", required: true, "aria-label": label });
      const btn = h("button", { class: "btn primary", type: "submit" }, icon("check"), "Continue");
      put(clear(box),
        need.problem ? h("div", { class: "banner red" }, icon("x"), h("div", { class: "grow text" }, need.problem,
          need.attempts_left !== null && need.attempts_left !== undefined ? ` ${need.attempts_left} ${Number(need.attempts_left) === 1 ? "try" : "tries"} left.` : "")) : null,
        h("form", { class: "rh-signin-form", autocomplete: "off", onsubmit: async (e) => {
          e.preventDefault();
          if (!code.value.trim()) return;
          btn.disabled = true; code.disabled = true;
          put(clear(btn), h("span", { class: "spinner" }), "Checking…");
          try { onState(await api("/api/robinhood/signin/code", { method: "POST", body: { code: code.value.trim() } })); }
          catch (ex) { if (live()) { toast(ex.message, "error", 7000); btn.disabled = false; code.disabled = false; put(clear(btn), icon("check"), "Continue"); } }
        } },
          h("div", { class: "field" }, h("label", { class: "label" }, label), code, h("p", { class: "small muted", style: { margin: "6px 0 0" } }, hint)),
          h("div", { class: "btn-row" }, btn, cancelBtn())));
      setTimeout(() => { if (live()) code.focus(); }, 30);
    }

    const RUNNING = ["working", "approve", "code"];

    // Draw what the bridge says it is doing. Returns true while the sign-in is still running.
    function render(st) {
      if (st.state === "done") { put(clear(box), h("div", { class: "connect-done" }, h("span", { class: "feed-icon tone-green" }, icon("check")), h("b", null, "Robinhood is connected"))); if (onDone) onDone(st); return false; }
      if (st.state === "error") { showForm(st.error || "The sign-in did not finish. Try again."); return false; }
      if (st.state === "code") { showCode(st); return true; }
      if (st.state === "approve") { showApprove(); return true; }
      if (st.state === "working") { showWorking(st); return true; }
      showForm();
      return false;
    }

    function onState(st) {
      if (!live() || !st) return;
      if (render(st)) poll();
    }

    // The bridge moves on by itself (an approval, a finished verification): follow it.
    async function poll() {
      if (polling) return;
      polling = true;
      let shown = "";
      while (live()) {
        await sleep(1500);
        if (!live()) break;
        let st;
        try { st = (await api("/api/robinhood/status")).signin; } catch (e) { continue; }
        if (!st || !live()) break;
        const key = `${st.state}|${st.step}|${st.need ? st.need.problem : ""}`;
        if (RUNNING.includes(st.state)) {
          // redraw only when something changed, and never under somebody typing a code
          if (key !== shown && !(st.state === "code" && box.querySelector("input"))) render(st);
          shown = key;
          continue;
        }
        polling = false;
        render(st);
        return;
      }
      polling = false;
    }

    if (opts.initial && RUNNING.includes(opts.initial.state)) setTimeout(() => onState(opts.initial), 0);
    else showForm();
    return box;
  }

  // ---------------------------------------------------------------- Groww: API key form
  // Groww gives an access token for an API key plus either the API secret (approved once a day
  // on the Groww Cloud API keys page) or a TOTP code from an authenticator app.
  function growwForm(onDone, opts = {}) {
    // Three ways in, exactly as Groww offers them on the Trading APIs page.
    const modeSel = selectInput([
      ["token", "Access token — paste the daily token (simplest)"],
      ["approval", "API key + secret — approve once a day on Groww"],
      ["totp", "API key + TOTP secret — nothing expires"],
    ], "token", () => paint(), { "aria-label": "How to sign in" });
    const token = h("textarea", { class: "input mono-input", rows: "3", spellcheck: "false", autocomplete: "off",
      placeholder: "eyJraWQiOiJaTUtjVXciLCJhbGciOiJFUzI1NiJ9…" });
    const key = h("input", { class: "input", placeholder: "Your Groww API key", autocomplete: "off", spellcheck: "false" });
    const secret = h("input", { class: "input", type: "password", placeholder: "Your Groww API secret", autocomplete: "off" });
    const totp = h("input", { class: "input", type: "password", placeholder: "TOTP secret (base32, from the key page)", autocomplete: "off" });
    // a name tells several Groww accounts apart ("Mine", "Dad"); it is optional
    const label = h("input", { class: "input", name: "groww-label", maxlength: "40", placeholder: "For example: My account, Dad, HUF", autocomplete: "off", "aria-label": "Name for this account" });
    const errBox = h("div");
    const btnText = opts.slot === "new" ? "Connect this Groww account" : "Connect Groww";
    const btn = h("button", { class: "btn primary block", type: "submit" }, icon("plug"), btnText);
    const fields = h("div");

    const hint = (...parts) => h("p", { class: "small muted", style: { margin: "6px 0 0" } }, ...parts);

    function showError(message) {
      if (!message) { clear(errBox); return; }
      put(clear(errBox), h("div", { class: "banner red mt-12" }, icon("x"),
        h("div", { class: "grow" }, h("b", null, "Groww did not accept that. "), h("span", { class: "text" }, message))));
      errBox.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }

    function paint() {
      showError(null);
      const mode = modeSel.value;
      if (mode === "token") {
        put(clear(fields),
          h("label", { class: "label mt-12" }, "Access token"), token,
          hint("On ", h("a", { href: "https://groww.in/trade-api/api-keys", target: "_blank", rel: "noopener noreferrer" }, "groww.in/trade-api/api-keys"),
            " choose ", h("b", null, "Access token"), " and copy the whole long text. Groww retires it every day at 6:00 AM IST, so you paste a new one each morning."));
      } else if (mode === "totp") {
        put(clear(fields),
          h("label", { class: "label mt-12" }, "API key"), key,
          h("label", { class: "label mt-12" }, "TOTP secret"), totp,
          hint("The base32 text Groww showed when you made the key. ProfitBridge works out the 6-digit code itself, so nothing expires."));
      } else {
        put(clear(fields),
          h("label", { class: "label mt-12" }, "API key"), key,
          h("label", { class: "label mt-12" }, "API secret"), secret,
          hint("With this one the key has to be approved once a day on the Groww Cloud API keys page."));
      }
    }
    paint();

    function busy(on, text) {
      btn.disabled = on;
      for (const el of [modeSel, token, key, secret, totp, label]) el.disabled = on;
      put(clear(btn), on ? h("span", { class: "spinner" }) : icon("plug"), on ? text : btnText);
    }

    const form = h("form", { class: "groww-form", onsubmit: async (e) => {
      e.preventDefault();
      showError(null);
      const mode = modeSel.value;
      const body = { mode, api_key: key.value.trim(), api_secret: secret.value.trim(),
        totp_secret: totp.value.trim(), access_token: token.value.trim(),
        slot: opts.slot || "", label: label.value.trim() };
      if (mode === "token" && body.access_token.length < 20) { showError("Paste the access token from your Groww Trading APIs page."); token.focus(); return; }
      if (mode !== "token" && !body.api_key) { showError("Enter your Groww API key."); key.focus(); return; }
      if (mode === "approval" && !body.api_secret) { showError("Enter the API secret that belongs to this key."); secret.focus(); return; }
      if (mode === "totp" && !body.totp_secret) { showError("Enter the TOTP secret."); totp.focus(); return; }

      busy(true, mode === "token" ? "Checking the token…" : "Asking Groww for a token…");
      try {
        const r = await api("/api/groww/connect", { method: "POST", body });
        secret.value = ""; totp.value = ""; token.value = "";
        busy(false);
        if (onDone) onDone(r);
        return;
      } catch (ex) {
        showError(ex.message);
      }
      busy(false);
    } },
      h("label", { class: "label" }, "How you sign in"), modeSel,
      fields,
      opts.withName ? [h("label", { class: "label mt-12" }, "Name for this account (optional)"), label] : null,
      errBox,
      h("div", { class: "mt-16" }, btn),
      h("p", { class: "small muted mt-8" }, "Whatever you paste is stored only on this computer, in ",
        h("span", { class: "mono" }, "storage/data/"), ". Every attempt is written to the Logs page."));
    return form;
  }

  function renderConnect() {
    leaveShell();
    document.title = "Connect your broker · ProfitBridge";
    const user = state.session.user;
    const body = h("div", { class: "connect-body" });
    const heading = h("div");
    let alive = true, polling = false;
    state.leaveConnect = () => { alive = false; };

    const go = (path) => { alive = false; history.pushState(null, "", path); route(); };
    const skip = () => { try { sessionStorage.setItem("tb-skip-connect", "1"); } catch (e) { /* fine */ } go("/dashboard"); };

    function setHeading(title, sub) {
      put(clear(heading), h("h2", { class: "auth-title" }, title), h("p", { class: "auth-sub" }, sub));
    }

    // ---- step 1: which country do you trade in
    function showCountry() {
      setHeading("Where do you trade?", `${user.name ? `Hi ${user.name.split(" ")[0]}. ` : ""}Your country decides which broker ProfitBridge uses and which currency it shows.`);
      const list = (state.session.countries || []);
      const choose = async (c) => {
        put(clear(body), loadingBox(`Setting up ${c.broker_label}…`));
        try {
          const r = await api("/api/broker/country", { method: "POST", body: { country: c.code } });
          applyBroker(r);
          state.session = await api("/api/session");
          applyBroker(state.session);
          showBrokerStep();
        } catch (e) { put(clear(body), errorBox(e)); setTimeout(showCountry, 2500); }
      };
      put(clear(body), h("div", { class: "country-pick" }, list.map((c) => h("button", {
        class: `card country-card${c.code === state.country ? " active" : ""}`, type: "button", onclick: () => choose(c),
      },
        h("div", { class: "country-flag" }, c.code === "IN" ? "🇮🇳" : "🇺🇸"),
        h("div", { class: "grow" },
          h("b", null, c.label),
          h("div", { class: "muted small" }, `${c.broker_label} · ${c.market_label} · ${c.currency_symbol}${c.currency}`)),
        icon("chevron")))),
        h("button", { class: "btn ghost block mt-12", onclick: skip }, "Skip for now"));
    }

    function showBrokerStep() {
      if (isGroww()) return showGroww();
      return showStart();
    }

    // ---- step 2 (India): Groww API key
    function showGroww() {
      setHeading("Connect your Groww account", "Add an access token or an API key from your Groww Trading APIs page, so ProfitBridge can read your holdings and place orders.");
      put(clear(body),
        h("ul", { class: "connect-points" },
          h("li", null, icon("shield"), h("span", null, h("b", null, "It stays on this computer."), " ProfitBridge never sees your Groww password.")),
          h("li", null, icon("activity"), h("span", null, h("b", null, "Your holdings appear here."), " Value, profit and closed trades, updated live.")),
          h("li", null, icon("bolt"), h("span", null, h("b", null, "Orders start in dry run."), " Nothing is traded by alerts until you turn that off yourself."))),
        growwForm(() => { state.session.broker_connected = true; state.session.groww_connected = true; showDone(); }),
        h("button", { class: "btn ghost block mt-12", onclick: showCountry }, "Choose another country"),
        h("button", { class: "btn ghost block", onclick: skip }, "Skip for now"));
    }

    function showStart(error) {
      setHeading("Connect your Robinhood", `${user.name ? `Hi ${user.name.split(" ")[0]}. ` : ""}One more step: link your Robinhood account so ProfitBridge can show your portfolio and place the orders you ask for.`);
      const btn = h("button", { class: "btn primary block", onclick: start }, icon("plug"), "Connect Robinhood");
      put(clear(body),
        error ? h("div", { class: "banner red" }, icon("x"), h("div", { class: "grow text" }, h("b", null, "That did not work. "), error)) : null,
        h("ul", { class: "connect-points" },
          h("li", null, icon("shield"), h("span", null, h("b", null, "You sign in on Robinhood's own page."), " ProfitBridge never sees your Robinhood password.")),
          h("li", null, icon("activity"), h("span", null, h("b", null, "Your portfolio appears here."), " Value, profit, holdings and closed trades, updated live.")),
          h("li", null, icon("bolt"), h("span", null, h("b", null, "Orders start in dry run."), " Nothing is traded by alerts until you turn that off yourself."))),
        btn,
        state.session.robinhood_login_enabled === false ? null : h("div", { class: "rh-or" }, h("span", null, "or")),
        state.session.robinhood_login_enabled === false ? null
          : h("button", { class: "btn block", onclick: () => showPassword() }, icon("key"), "Sign in with Robinhood email and password"),
        h("button", { class: "btn ghost block", onclick: showCountry }, "Choose another country"),
        h("button", { class: "btn ghost block", onclick: skip }, "Skip for now"));
    }

    // ---- step 2 (United States), the second way: Robinhood email and password
    function showPassword(initial) {
      setHeading("Sign in with your Robinhood email", "The quick way: one step, right here. ProfitBridge signs in to Robinhood for you and keeps the connection alive by itself.");
      put(clear(body),
        h("ul", { class: "connect-points" },
          h("li", null, icon("shield"), h("span", null, h("b", null, "Your password is not stored."), " It is used once to sign in. Only Robinhood's session tokens are kept, on this server.")),
          h("li", null, icon("activity"), h("span", null, h("b", null, "It trades your ordinary Robinhood account."), " Your portfolio, holdings and orders appear here, updated live.")),
          h("li", null, icon("bolt"), h("span", null, h("b", null, "Orders start in dry run."), " Nothing is traded by alerts until you turn that off yourself."))),
        rhSignInForm(() => showDone(), { initial }),
        h("button", { class: "btn ghost block mt-12", onclick: () => showStart() }, "Use Robinhood's own sign-in page instead"),
        h("button", { class: "btn ghost block", onclick: skip }, "Skip for now"));
    }

    function showWaiting(ls) {
      put(clear(body),
        h("div", { class: "connect-wait" }, h("span", { class: "spinner" }), h("b", null, "Waiting for you to approve in Robinhood…")),
        h("ol", { class: "steps" },
          h("li", null, "Sign in on the Robinhood tab that opened."),
          h("li", null, "Approve access for the agent."),
          h("li", null, rhNeedsCopy(ls) ? "Copy the address of the page Robinhood ends on and come back here." : "Come back here. This page continues by itself.")),
        h("div", { class: "btn-row" },
          h("a", { class: "btn primary", href: ls.url, target: "_blank", rel: "noopener noreferrer" }, icon("link"), "Open Robinhood again"),
          h("button", { class: "btn ghost", onclick: async () => { await api("/api/robinhood/login/cancel", { method: "POST" }).catch(() => {}); showStart(); } }, "Cancel")),
        rhNeedsCopy(ls) ? clipboardFinish(onState) : null);
    }

    function showDone() {
      state.session.broker_connected = true;
      if (!isGroww()) state.session.robinhood_connected = true;
      setHeading(`${brokerName()} is connected`, "Everything is ready.");
      put(clear(body),
        h("div", { class: "connect-done" }, h("span", { class: "feed-icon tone-green" }, icon("check")), h("div", null, h("b", null, `${brokerName()} is connected`), h("div", { class: "muted" }, "Opening your dashboard…"))),
        h("button", { class: "btn primary block", onclick: () => go("/dashboard") }, "Go to my dashboard"));
      setTimeout(() => { if (alive) go("/dashboard"); }, 1400);
    }

    function onState(ls) {
      if (!alive) return;
      if (ls.state === "done") showDone();
      else if (ls.state === "error") showStart(ls.error);
      else if (ls.state === "waiting" && ls.url) { showWaiting(ls); poll(); }
      else if (ls.state === "idle") showStart();
    }

    async function start() {
      put(clear(body), loadingBox("Asking Robinhood for a sign-in link…"));
      try {
        const ls = await api("/api/robinhood/login", { method: "POST", body: { fresh: true } });
        if (ls.url) window.open(ls.url, "_blank", "noopener");
        onState(ls);
      } catch (e) { showStart(e.message); }
    }

    async function poll() {
      if (polling) return;
      polling = true;
      while (alive) {
        await sleep(2000);
        if (!alive) break;
        let st;
        try { st = await api("/api/robinhood/status"); } catch (e) { continue; }
        if (st.login.state !== "waiting") { polling = false; onState(st.login); return; }
      }
      polling = false;
    }

    put(clear(document.getElementById("root")), h("div", { class: "login-wrap" },
      h("div", { class: "card auth-card connect-card" },
        brandMark(),
        heading,
        body,
        h("p", { class: "auth-switch" }, `Signed in as ${user.email}. `, h("a", { href: "/login", onclick: (e) => { e.preventDefault(); alive = false; doLogout(); } }, "Sign out")))));

    if (state.session.broker_connected) {
      setHeading(`${brokerName()} is connected`, "You can manage the connection on the broker page.");
      put(clear(body), h("div", { class: "connect-done" }, h("span", { class: "feed-icon tone-green" }, icon("check")), h("div", null, h("b", null, `${brokerName()} is already connected`), h("div", { class: "muted" }, "You can manage the connection on the broker page."))),
        h("button", { class: "btn primary block", onclick: () => go("/dashboard") }, "Go to my dashboard"));
      return;
    }
    if (!state.session.country_chosen) { showCountry(); return; }
    showBrokerStep();
    if (!isGroww()) {
      api("/api/robinhood/status").then((st) => {
        if (!alive) return;
        if (st.signin && ["working", "approve", "code"].includes(st.signin.state)) showPassword(st.signin);   // a sign-in is under way
        else if (st.login && st.login.state === "waiting") onState(st.login);
      }).catch(() => {});
    }
  }

  // =========================================================================
  // Pages
  // =========================================================================
  const RENDER = {};

  // ---------------------------------------------------------------- Dashboard
  RENDER.dashboard = async (root, top) => {
    const refreshBtn = h("button", { class: "btn sm", onclick: () => load(true) }, icon("refresh"), "Refresh");
    top.appendChild(refreshBtn);

    let lastKey = "";
    async function load(manual) {
      let o;
      try {
        o = await api("/api/overview");
      } catch (e) {
        if (manual || !root.firstChild || root.querySelector(".loading")) { clear(root).appendChild(errorBox(e)); }
        return;
      }
      state.overview = o;
      paintStatus(o);
      const key = JSON.stringify({ ...o, server_time: 0, robinhood: { ...o.robinhood, token_expires_in: 0 } });
      if (key === lastKey && !manual) return;
      lastKey = key;
      const scrollY = window.scrollY;
      const built = buildDashboard(o);
      if (!bannerBox.isConnected) put(clear(root), bannerBox, pf.el, restBox);
      put(clear(bannerBox), built.banners);
      put(clear(restBox), built.body);
      window.scrollTo(0, scrollY);
      if (manual) { pf.load(true); toast("Updated", "success", 1200); }
    }
    // The portfolio block is built once and updated in place, so it never flickers.
    const bannerBox = h("div"), restBox = h("div", { class: "section-gap" });
    const pf = portfolioPanel();
    await Promise.all([load(false), pf.load(false)]);
    state.onChange = () => { load(false); pf.load(true); };
    addTimer(() => { if (!document.hidden) load(false); }, 60000);
    addTimer(() => { if (!document.hidden) pf.load(false); }, 10000);
    if (state.pfWake) document.removeEventListener("visibilitychange", state.pfWake);
    state.pfWake = () => { if (!document.hidden && state.route === "dashboard") pf.load(false); };
    document.addEventListener("visibilitychange", state.pfWake);
  };

  let sparkId = 0;
  function sparkline(values, color) {
    const W = 92, H = 34, max = Math.max(1, ...values), n = values.length;
    if (n < 2) return null;
    const pts = values.map((v, i) => [(i / (n - 1)) * W, H - 3 - (v / max) * (H - 8)]);
    const line = smoothPath(pts);
    const id = `spark${++sparkId}`;
    return svg("svg", { class: "spark", viewBox: `0 0 ${W} ${H}`, "aria-hidden": "true" },
      svg("defs", null, svg("linearGradient", { id, x1: 0, y1: 0, x2: 0, y2: 1 },
        svg("stop", { offset: "0", "stop-color": color, "stop-opacity": ".28" }), svg("stop", { offset: "1", "stop-color": color, "stop-opacity": "0" }))),
      svg("path", { d: `${line} L ${W} ${H} L 0 ${H} Z`, fill: `url(#${id})` }),
      svg("path", { d: line, fill: "none", stroke: color, "stroke-width": "2", "stroke-linecap": "round" }));
  }

  function smoothPath(pts) {
    let d = `M ${pts[0][0].toFixed(2)} ${pts[0][1].toFixed(2)}`;
    for (let i = 1; i < pts.length; i++) {
      const [x0, y0] = pts[i - 1], [x1, y1] = pts[i], mx = (x0 + x1) / 2;
      d += ` C ${mx.toFixed(2)} ${y0.toFixed(2)} ${mx.toFixed(2)} ${y1.toFixed(2)} ${x1.toFixed(2)} ${y1.toFixed(2)}`;
    }
    return d;
  }

  function buildDashboard(o) {
    const live = o.mode === "live";
    const rh = o.robinhood;
    const connected = rh.logged_in && !rh.login_problem;
    const banners = [];
    if (o.paused) {
      banners.push(h("div", { class: "banner amber" }, icon("pause"),
        h("div", { class: "grow" }, h("b", null, "Trading is paused. "), h("span", { class: "text" }, "Alerts are recorded but no order is built or sent.")),
        h("button", { class: "btn sm", onclick: togglePause }, icon("play"), "Resume")));
    }
    if (live && !o.paused) {
      banners.push(h("div", { class: "banner red" }, icon("bolt"),
        h("div", { class: "grow" }, h("b", null, "Live trading is on. "), h("span", { class: "text" }, `Accepted alerts place real orders in your ${brokerName()} account.`)),
        h("a", { class: "btn sm", href: "/settings" }, "Settings")));
    }

    // ---- signal path
    const last = o.last_accepted_alert;
    const tvOk = !!o.public_url;
    const auto = o.auto || { following: 0, offered: 0 };
    void last;
    const tvNode = h("a", { class: "node", href: "/auto" },
      h("span", { class: "node-icon tone-indigo" }, icon("activity")),
      h("span", { class: "node-text" }, h("b", null, "TradingView"), h("span", null, `Signals for ${num(auto.offered)} ticker${auto.offered === 1 ? "" : "s"}`)));
    const bridgeTone = o.paused ? "tone-amber" : auto.following ? "tone-green" : "tone-gray";
    const bridgeNode = h("a", { class: "node", href: "/auto" },
      h("span", { class: `node-icon ${bridgeTone}` }, icon(o.paused ? "pause" : "bolt")),
      h("span", { class: "node-text" }, h("b", null, "ProfitBridge"),
        h("span", null, o.paused ? "Paused, signals skipped" : auto.following ? `${num(auto.following)} subscription${auto.following === 1 ? "" : "s"}` : "No subscriptions yet")));
    const rhNode = h("a", { class: "node", href: "/robinhood" },
      h("span", { class: `node-icon ${connected ? "tone-green" : "tone-red"}` }, icon(connected ? "ok" : "plug")),
      h("span", { class: "node-text" }, h("b", null, `${brokerName()}`),
        h("span", null, connected ? `Connected${rh.account ? `, account ${acctShort(rh.account)}` : ""}` : "Not connected")));
    void tvOk; void live;
    const wire1 = h("div", { class: `wire ${!auto.following ? "off" : o.paused ? "warn" : "ok"}` });
    const wire2 = h("div", { class: `wire ${!connected || o.paused || !auto.following ? "off" : "ok"}` });
    const headline = !connected ? `${brokerName()} needs a login` : o.paused ? "Auto trading is paused" : auto.following ? "Auto trading is on" : "Subscribe to a ticker";
    const sub = !connected ? "Orders cannot be placed until you connect."
      : o.paused ? "Resume to trade the signals in your account again."
      : auto.following ? "Buy and sell signals for your subscriptions become real orders in your account."
      : "Pick a ticker and the subscription size on the Auto trading page.";
    const pathCard = h("section", { class: "card path" },
      h("div", { class: "path-head" },
        h("div", null, h("h2", null, headline), h("p", null, sub)),
        !connected ? h("a", { class: "btn sm primary", href: `/${brokerPageId()}` }, icon("plug"), `Connect ${brokerName()}`)
          : h("a", { class: `btn sm ${auto.following ? "" : "primary"}`, href: "/auto" }, icon("activity"), "Auto trading")),
      h("div", { class: "path-row" }, tvNode, wire1, bridgeNode, wire2, rhNode));

    // ---- KPIs
    const at = o.alerts_today || {};
    const ot = o.orders_today || {};
    const alertsToday = Object.values(at).reduce((a, b) => a + b, 0);
    const rejectedToday = alertsToday - (at.accepted || 0);
    const ordersToday = Object.values(ot).reduce((a, b) => a + b, 0);
    const failedToday = ordersToday - (ot.sent || 0) - (ot.dry_run || 0);
    const series = o.series || [];
    const t = o.totals || {};
    const css = getComputedStyle(document.documentElement);
    const cAccent = css.getPropertyValue("--accent").trim(), cGreen = css.getPropertyValue("--green").trim();

    const kpi = (label, iconName, value, foot, extra) => h("div", { class: "card kpi" },
      h("div", { class: "kpi-top" }, icon(iconName), h("span", null, label)),
      h("div", { class: "kpi-value" }, value), h("div", { class: "kpi-foot" }, foot), extra || null);

    void alertsToday; void cAccent;
    const attention = rejectedToday + failedToday;
    const kpis = h("div", { class: "grid kpis" },
      kpi("Auto trading", "activity", money(auto.capital || 0),
        [h("span", null, h("b", { class: `num-${toneOf(auto.profit || 0)}` }, signedMoney(auto.profit || 0)), " profit"), h("span", null, h("b", null, num(auto.following)), " subscribed"), h("span", null, h("b", null, num(auto.holding || 0)), " holding")]),
      kpi("Orders today", "orders", num(ordersToday),
        [h("span", null, h("b", null, num(ot.sent || 0)), " sent"), h("span", null, h("b", null, num(ot.dry_run || 0)), " dry run")],
        sparkline(series.map((d) => d.sent + d.dry_run + d.failed), cGreen)),
      kpi("Real orders today", "bolt", [num(o.live_orders_today), o.max_orders_per_day ? h("small", null, ` of ${num(o.max_orders_per_day)}`) : null],
        [h("span", null, h("b", null, num(t.live_sent)), " all time"), h("span", null, h("b", null, num(o.queue)), " waiting")]),
      kpi("Needs attention", "alert", h("span", { style: { color: attention ? "var(--amber)" : null } }, num(attention)),
        [h("span", null, h("b", null, num(failedToday)), " order problems"), h("span", null, h("b", null, num(t.errors_today)), " log errors")]));

    // ---- chart + limits
    const chartCard = card("Activity", "Alerts and orders over the last 14 days", h("div", { class: "card-body" },
      h("div", { class: "legend", style: { marginBottom: "18px" } },
        h("span", null, h("i", { style: { background: "var(--accent)" } }), "Alerts received"),
        h("span", null, h("i", { style: { background: "var(--green)" } }), "Orders built")),
      activityChart(series)));

    const used = o.max_orders_per_day ? Math.min(100, (o.live_orders_today / o.max_orders_per_day) * 100) : 0;
    const limitsCard = card("Limits", null, h("div", { class: "card-body" },
      o.max_orders_per_day ? h("div", { class: "bar-item", style: { marginBottom: "16px" } },
        h("div", { class: "row" }, h("span", { class: "muted" }, "Real orders used today"), h("b", null, `${num(o.live_orders_today)} of ${num(o.max_orders_per_day)}`)),
        h("div", { class: "track" }, h("div", { class: `fill ${used >= 100 ? "bad" : used >= 75 ? "warn" : ""}`, style: { width: `${Math.max(used, 2)}%` } }))) : null,
      h("div", { class: "stat-list" },
        h("div", { class: "row" }, h("span", null, "Max quantity per order"), h("b", null, num(o.settings.MAX_QTY))),
        h("div", { class: "row" }, h("span", null, "Max order value"), h("b", null, Number(o.settings.MAX_ORDER_USD) ? `$${num(o.settings.MAX_ORDER_USD)}` : "No limit")),
        h("div", { class: "row" }, h("span", null, "Allowed symbols"), h("b", null, (o.settings.ALLOWED_SYMBOLS || []).join(", ") || "Any")),
        h("div", { class: "row" }, h("span", null, "Cooldown"), h("b", null, `${num(o.settings.COOLDOWN_SECONDS)} s`)))),
      h("a", { class: "btn sm ghost", href: "/settings" }, "Change"));

    const maxSym = Math.max(1, ...(o.top_symbols || []).map((s) => s.n));
    const symbolsCard = card("Most traded", "Orders in the last 30 days", h("div", { class: "card-body" },
      (o.top_symbols || []).length
        ? h("div", { class: "bar-list" }, o.top_symbols.map((s) => h("div", { class: "bar-item" },
          h("div", { class: "row" }, h("b", null, s.symbol), h("span", { class: "muted" }, num(s.n))),
          h("div", { class: "track" }, h("div", { class: "fill", style: { width: `${Math.max(4, (s.n / maxSym) * 100)}%` } })))))
        : h("div", { class: "muted small" }, "Symbols appear here after the first orders.")));

    // ---- feeds
    const alertFeed = (o.recent_alerts || []).map((a) => {
      const [, tone] = ALERT_STATUS[a.status] || ["", "tone-gray"];
      return h("div", { class: "feed-item", role: "button", tabindex: "0", onclick: () => showAlert(a.id) },
        h("span", { class: `feed-icon ${tone}` }, icon(a.status === "accepted" ? "check" : "close")),
        h("div", { class: "feed-main" },
          h("b", null, a.symbol ? [sideCell(a.side), ` ${a.qty === null ? "" : num(a.qty)} ${a.symbol}`] : "Unreadable request"),
          h("span", null, a.reason || `From ${a.ip || "unknown"}`)),
        h("div", { class: "feed-side" }, badge(a.status, ALERT_STATUS), h("time", null, fmtTime(a.ts))));
    });
    const orderFeed = (o.recent_orders || []).map((r) => {
      const [, tone] = ORDER_STATUS[r.status] || ["", "tone-gray"];
      return h("div", { class: "feed-item", role: "button", tabindex: "0", onclick: () => showOrder(r.id) },
        h("span", { class: `feed-icon ${tone}` }, icon(r.status === "filled" ? "check" : r.placed ? "send" : r.status === "dry_run" ? "shield" : "alert")),
        h("div", { class: "feed-main" }, h("b", null, r.summary || "Order"), h("span", null, r.error || r.note || (fillText(r) ? `Filled ${fillText(r)}` : `${r.live ? "Real order" : "Dry run"} from ${r.source || "webhook"}`))),
        h("div", { class: "feed-side" }, badge(r.status), h("time", null, fmtTime(r.ts))));
    });
    const recentAlerts = card("Latest alerts", null, h("div", { class: "card-body flush" },
      alertFeed.length ? h("div", { class: "feed" }, alertFeed) : emptyState("No alerts yet", "Alerts from TradingView show up here the moment they arrive.", "alerts")),
      h("a", { class: "btn sm ghost", href: "/alerts" }, "View all"));
    const recentOrders = card("Latest orders", null, h("div", { class: "card-body flush" },
      orderFeed.length ? h("div", { class: "feed" }, orderFeed) : emptyState("No orders yet", "Run a test order to see the whole path work.", "orders")),
      h("a", { class: "btn sm ghost", href: "/orders" }, "View all"));

    return { banners, body: h("div", null, pathCard,
      h("div", { class: "section-gap" }, kpis),
      h("div", { class: "grid main-side section-gap" }, chartCard, h("div", { class: "grid", style: { alignContent: "start" } }, limitsCard, symbolsCard)),
      h("div", { class: "grid two section-gap" }, recentAlerts, recentOrders)) };
  }

  // ---------------------------------------------------------------- Portfolio (top of the dashboard)
  const PF_RANGES = [["1d", "1D", "today"], ["1w", "1W", "the last 7 days"], ["1m", "1M", "the last 30 days"], ["3m", "3M", "the last 3 months"], ["all", "All", "all recorded time"]];
  const signOf = (n) => (n > 0 ? "+" : n < 0 ? "−" : "");
  function signedMoney(v) {
    if (v === null || v === undefined || !Number.isFinite(Number(v))) return "—";
    return `${signOf(Number(v))}${money(Math.abs(Number(v)))}`;
  }
  function signedPct(v) {
    if (v === null || v === undefined || !Number.isFinite(Number(v))) return "—";
    return `${signOf(Number(v))}${Math.abs(Number(v)).toFixed(2)}%`;
  }
  const toneOf = (v) => (v > 0 ? "up" : v < 0 ? "down" : "flat");
  function deltaTag(amount, pct) {
    if (amount === null || amount === undefined) return h("span", { class: "delta flat" }, "—");
    const tone = toneOf(amount);
    const arrow = tone === "flat" ? null : svg("svg", { viewBox: "0 0 12 12", "aria-hidden": "true" }, svg("path", { d: tone === "up" ? "M6 2.5 10.5 9h-9z" : "M6 9.5 1.5 3h9z" }));
    return h("span", { class: `delta ${tone}` }, arrow, signedMoney(amount), pct === null || pct === undefined ? null : h("span", { class: "delta-pct" }, `(${signedPct(pct)})`));
  }
  function chartStamp(ts, span) {
    const d = toDate(ts);
    const time = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
    const day = d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
    return span <= 86400 * 1.5 ? time : span <= 86400 * 8 ? `${day} ${time}` : day;
  }

  function portfolioChart(series, liveValue) {
    const pts = series.map((p) => ({ t: Number(p.ts), v: Number(p.value) })).filter((p) => Number.isFinite(p.v));
    if (liveValue !== null && liveValue !== undefined && pts.length && Date.now() / 1000 - pts[pts.length - 1].t > 5) pts.push({ t: Date.now() / 1000, v: Number(liveValue) });
    if (pts.length < 2) {
      return h("div", { class: "pf-empty" }, icon("activity"),
        h("b", null, "The chart starts now"),
        h("div", null, "ProfitBridge records your account value from this moment on. The line appears within a couple of minutes and keeps growing, also while this page is closed."));
    }
    const W = 800, H = 240, PADT = 12, PADB = 10;
    const t0 = pts[0].t, t1 = pts[pts.length - 1].t, span = Math.max(1, t1 - t0);
    let lo = Math.min(...pts.map((p) => p.v)), hi = Math.max(...pts.map((p) => p.v));
    if (hi - lo < Math.max(0.5, hi * 0.002)) { const mid = (hi + lo) / 2, half = Math.max(0.5, hi * 0.002); lo = mid - half; hi = mid + half; }
    const x = (t) => ((t - t0) / span) * W;
    const y = (v) => PADT + (1 - (v - lo) / (hi - lo)) * (H - PADT - PADB);
    const line = pts.map((p, i) => `${i ? "L" : "M"} ${x(p.t).toFixed(2)} ${y(p.v).toFixed(2)}`).join(" ");
    const el = svg("svg", { class: "chart pf-chart", viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img",
      "aria-label": `Account value from ${money(pts[0].v)} to ${money(pts[pts.length - 1].v)}` });
    el.appendChild(svg("defs", null, svg("linearGradient", { id: "gPf", x1: 0, y1: 0, x2: 0, y2: 1 },
      svg("stop", { offset: "0", "stop-color": "var(--accent)", "stop-opacity": ".22" }), svg("stop", { offset: "1", "stop-color": "var(--accent)", "stop-opacity": "0" }))));
    for (let i = 0; i <= 3; i++) { const gy = PADT + ((H - PADT - PADB) * i) / 3; el.appendChild(svg("line", { class: "grid-line", x1: 0, x2: W, y1: gy, y2: gy })); }
    el.appendChild(svg("line", { class: "base-line", x1: 0, x2: W, y1: y(pts[0].v), y2: y(pts[0].v) }));
    el.appendChild(svg("path", { d: `${line} L ${W} ${H} L 0 ${H} Z`, fill: "url(#gPf)" }));
    el.appendChild(svg("path", { class: "line", d: line, stroke: "var(--accent)" }));
    const cross = svg("line", { class: "cross", x1: 0, x2: 0, y1: 0, y2: H, style: "display:none" });
    el.appendChild(cross);

    const tip = h("div", { class: "chart-tip", style: { display: "none" } });
    const dot = h("span", { class: "chart-dot", style: { background: "var(--accent)", display: "none" } });
    const last = pts[pts.length - 1];
    const end = h("span", { class: "chart-dot pf-end", style: { background: "var(--accent)", left: "100%", top: `${(y(last.v) / H) * 100}%` } });
    const plot = h("div", { class: "pf-plot" }, el, end, dot, tip);
    const move = (clientX) => {
      const r = plot.getBoundingClientRect();
      const t = t0 + Math.max(0, Math.min(1, (clientX - r.left) / r.width)) * span;
      let i = 0;
      for (let k = 1; k < pts.length; k++) if (Math.abs(pts[k].t - t) < Math.abs(pts[i].t - t)) i = k;
      const p = pts[i], px = (x(p.t) / W) * 100, diff = p.v - pts[0].v;
      cross.setAttribute("x1", x(p.t)); cross.setAttribute("x2", x(p.t)); cross.style.display = "";
      dot.style.left = `${px}%`; dot.style.top = `${(y(p.v) / H) * 100}%`; dot.style.display = "block";
      put(clear(tip), h("b", null, span <= 86400 * 1.5 ? fmtTime(p.t) : `${toDate(p.t).toLocaleDateString(undefined, { month: "short", day: "numeric" })} ${pad(toDate(p.t).getHours())}:${pad(toDate(p.t).getMinutes())}`),
        h("div", null, h("span", null, "Account value"), h("span", null, money(p.v))),
        h("div", null, h("span", null, "Since start of chart"), h("span", null, `${signedMoney(diff)}${pts[0].v ? ` (${signedPct((diff / pts[0].v) * 100)})` : ""}`)));
      tip.style.left = `${Math.max(14, Math.min(86, px))}%`;
      tip.style.display = "block";
    };
    const hide = () => { tip.style.display = dot.style.display = "none"; cross.style.display = "none"; };
    plot.addEventListener("mousemove", (e) => move(e.clientX));
    plot.addEventListener("touchstart", (e) => move(e.touches[0].clientX), { passive: true });
    plot.addEventListener("touchmove", (e) => move(e.touches[0].clientX), { passive: true });
    plot.addEventListener("mouseleave", hide);
    plot.addEventListener("touchend", hide);
    const marks = [t0, t0 + span / 2, t1];
    return h("div", { class: "pf-chart-box" },
      h("div", { class: "pf-y" }, h("span", null, money(hi)), h("span", null, money(lo))),
      h("div", { class: "pf-plot-wrap" }, plot, h("div", { class: "chart-x" }, marks.map((t, i) => h("span", null, i === 2 ? "Now" : chartStamp(t, span))))));
  }

  // Built once, then updated in place every few seconds (no flicker, no page reload).
  function portfolioPanel() {
    let range = "1d";
    try { range = localStorage.getItem("tb-pf-range") || "1d"; } catch (e) { /* default */ }
    if (!PF_RANGES.find((r) => r[0] === range)) range = "1d";
    let data = null, lastValue = null, busy = false, alive = true;

    const valueEl = h("div", { class: "pf-value" }, "—");
    const changeEl = h("div", { class: "pf-change" });
    const liveEl = h("span", { class: "pf-live" });
    const chartEl = h("div", { class: "pf-chart-slot" }, loadingBox(`Reading your account from ${brokerName()}…`));
    const splitEl = h("div", { class: "pf-split" });
    const noticeEl = h("div");
    const seg = h("div", { class: "segmented pf-range", role: "group", "aria-label": "Chart period" },
      PF_RANGES.map(([id, label, title]) => h("button", { type: "button", dataset: { r: id }, title: `Show ${title}`, class: id === range ? "active" : null, onclick: () => setRange(id) }, label)));
    const tiles = h("div", { class: "pf-tiles" });
    // Holdings: find, sort and "show all" are remembered while the numbers refresh every few seconds.
    const HOLD_FIRST = 10;                      // rows shown before "Show all"
    const hold = { sort: "value", dir: -1, q: "", all: false };
    try {
      const saved = JSON.parse(localStorage.getItem("tb-hold-sort") || "null");
      if (saved && ["symbol", "quantity", "price", "value", "pl", "day_pct"].includes(saved.sort)) { hold.sort = saved.sort; hold.dir = saved.dir === 1 ? 1 : -1; }
    } catch (e) { /* default order */ }
    const holdSearch = h("input", { class: "input pf-search", type: "search", placeholder: "Find a symbol…", autocomplete: "off", spellcheck: "false", "aria-label": "Find a holding",
      oninput: () => { hold.q = holdSearch.value.trim().toUpperCase(); drawHoldings(); } });
    const holdNote = h("span", { class: "small muted" });
    const holdTools = h("div", { class: "pf-tools", hidden: true }, holdSearch, holdNote);
    const holdSlot = h("div");
    const holdingsEl = h("div", { class: "card-body flush pf-hold" }, holdTools, holdSlot);
    const tradesEl = h("div", { class: "card-body flush" });
    const tradesSub = h("div", { class: "sub" });
    const holdingsSub = h("div", { class: "sub" });
    const closeAllSlot = h("span");

    const el = h("div", { class: "pf" },
      noticeEl,
      h("div", { class: "grid pf-top" },
        h("section", { class: "card pf-main" },
          h("div", { class: "pf-head" },
            h("div", null, h("div", { class: "pf-label" }, "Portfolio value", liveEl), valueEl, changeEl),
            seg),
          chartEl, splitEl),
        tiles),
      h("div", { class: "grid pf-bottom section-gap" },
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("div", null, h("h3", null, "Holdings"), holdingsSub), h("div", { class: "flex", style: { gap: "8px" } }, closeAllSlot, h("a", { class: "btn sm ghost", href: "/trade" }, "Trade"))), holdingsEl),
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("div", null, h("h3", null, "Closed trades"), tradesSub), h("a", { class: "btn sm ghost", href: "/orders" }, "All orders")), tradesEl)));

    function setRange(id) {
      range = id;
      try { localStorage.setItem("tb-pf-range", id); } catch (e) { /* not saved */ }
      for (const b of seg.children) b.classList.toggle("active", b.dataset.r === id);
      load(false);
    }

    // The sell order that closes a position now: market in regular hours (or when closed, it then
    // waits for the open), a limit at the bid in extended hours and the 24 hour market.
    async function exitPlan(r, qty) {
      const sess = marketSession();
      const p = { symbol: r.symbol, side: "sell", qty, order_type: "market" };
      const plan = { p, sess, text: `Sell ${num(qty)} ${r.symbol} at market price.` };
      if (sess.id === "extended_hours" || sess.id === "all_day_hours") {
        const where = sess.id === "extended_hours" ? "extended hours" : "the 24 hour market";
        if (!Number.isInteger(Number(qty))) throw new Error(`${r.symbol}: only whole shares can be sold in ${where}. Fractional shares sell in regular hours.`);
        const q = (await api(`/api/trade/quote?symbol=${encodeURIComponent(r.symbol)}`)).quote || {};
        const mp = marketablePrice("sell", q);
        if (!mp) throw new Error(`${r.symbol}: ${brokerName()} has no price for it right now.`);
        Object.assign(p, { order_type: "limit", limit_price: priceText(mp.price), market_hours: sess.id });
        plan.text = `Sell ${num(qty)} ${r.symbol} with a limit order at ${money(mp.price)} (the ${mp.from}) in ${where}.`;
      } else if (sess.id === "closed") {
        plan.text = `Sell ${num(qty)} ${r.symbol} at market price. The market is closed, so the order waits for the next regular open.`;
      }
      return plan;
    }

    // Close a stock position: one sell for every share that is free to sell.
    const closing = new Map();   // symbol -> { qty, at } while a closing order is on its way
    // The holdings table. Columns fold away by the width of the card itself (container
    // queries in style.css), so nothing is ever cut off or needs sideways scrolling.
    function drawHoldings() {
      const live = data && data.live;
      const all = live ? live.holdings : [];
      const opts = live ? live.options : [];
      if (!all.length && !opts.length) {
        holdTools.hidden = true;
        put(clear(holdSlot), emptyState(live ? "No open positions" : "Nothing to show", live ? "Positions appear here as soon as an order fills." : null, "inbox"));
        return;
      }
      holdTools.hidden = all.length <= HOLD_FIRST;
      const total = all.reduce((sum, r) => sum + (r.value || 0), 0);
      const key = hold.sort;
      const rank = (r) => (key === "symbol" ? r.symbol : (r[key] === null || r[key] === undefined ? -Infinity : r[key]));
      let rows = all.filter((r) => !hold.q || String(r.symbol).toUpperCase().includes(hold.q));
      rows.sort((a, b) => { const x = rank(a), y = rank(b); return (x < y ? -1 : x > y ? 1 : 0) * hold.dir || String(a.symbol).localeCompare(String(b.symbol)); });
      const matched = rows.length;
      const cut = !hold.all && !hold.q && rows.length > HOLD_FIRST;
      if (cut) rows = rows.slice(0, HOLD_FIRST);
      holdNote.textContent = hold.q ? `${matched} of ${all.length} match` : "";

      const sortTh = (id, label, cls) => h("th", { class: cls || null, "aria-sort": hold.sort === id ? (hold.dir === 1 ? "ascending" : "descending") : null },
        h("button", { type: "button", class: `th-sort${hold.sort === id ? " active" : ""}`, title: `Sort by ${label.toLowerCase()}`, onclick: () => {
          if (hold.sort === id) hold.dir = -hold.dir; else { hold.sort = id; hold.dir = id === "symbol" ? 1 : -1; }
          try { localStorage.setItem("tb-hold-sort", JSON.stringify({ sort: hold.sort, dir: hold.dir })); } catch (e) { /* not saved */ }
          drawHoldings();
        } }, label, h("i", { class: "th-arrow" }, hold.sort === id ? (hold.dir === 1 ? "▲" : "▼") : "")));

      const table = h("table", { class: "pf-table" },
        h("thead", null, h("tr", null, sortTh("symbol", "Symbol"), sortTh("quantity", "Shares", "num c-shares"), sortTh("price", "Price", "num c-price"),
          sortTh("value", "Value", "num"), sortTh("pl", "Profit", "num"), h("th", { class: "num", "aria-label": "Close position" }))),
        h("tbody", null,
          rows.map((r) => h("tr", null,
            h("td", null, h("b", null, r.symbol), h("div", { class: "sub" },
              h("span", { class: "when-narrow" }, `${Number(r.quantity).toLocaleString(undefined, { maximumFractionDigits: 2 })} share${Number(r.quantity) === 1 ? "" : "s"}`),
              h("span", { class: "when-wide" }, r.average_price ? `Avg cost ${money(r.average_price)}` : "Cost unknown"))),
            h("td", { class: "num c-shares" }, num(r.quantity)),
            h("td", { class: "num c-price" }, money(r.price), r.day_pct !== null ? h("div", { class: `sub num-${toneOf(r.day_pct)}` }, `${signedPct(r.day_pct)} today`) : null),
            h("td", { class: "num" }, money(r.value), total > 0 && r.value ? h("div", { class: "sub" }, `${(r.value / total * 100).toFixed(1)}% of holdings`) : null),
            h("td", { class: "num" }, r.pl === null ? "—" : [h("span", { class: `num-${toneOf(r.pl)}` }, signedMoney(r.pl)), h("div", { class: `sub num-${toneOf(r.pl)}` }, signedPct(r.pl_pct))]),
            h("td", { class: "num pf-act" }, closeButton(r)))),
          hold.q ? null : opts.map((o) => h("tr", null,
            h("td", null, h("b", null, `${o.symbol || ""} ${o.expiration || ""}`), h("div", { class: "sub" }, h("span", { class: "when-narrow" }, `${num(o.quantity)} × `), `${o.strike === null ? "" : num(o.strike)} ${String(o.option_type || "").toUpperCase()}, ${o.position}`)),
            h("td", { class: "num c-shares" }, num(o.quantity)), h("td", { class: "num c-price" }, "—"), h("td", { class: "num" }, "—"), h("td", { class: "num" }, h("span", { class: "sub" }, "Option")),
            h("td", { class: "num pf-act" }, h("a", { class: "btn sm close-pos", href: "/trade", title: "Close this option on the Trade page" }, icon("x"), h("span", null, "Close")))))));

      put(clear(holdSlot),
        rows.length || opts.length ? h("div", { class: "table-wrap" }, table) : emptyState(`Nothing called ${hold.q}`, "Check the symbol, or clear the search.", "inbox"),
        cut ? h("button", { type: "button", class: "pf-more", onclick: () => { hold.all = true; drawHoldings(); } }, `Show all ${all.length} positions`, icon("chevron"))
          : hold.all && !hold.q && all.length > HOLD_FIRST ? h("button", { type: "button", class: "pf-more", onclick: () => { hold.all = false; drawHoldings(); holdingsEl.scrollIntoView({ block: "nearest" }); } }, `Show the top ${HOLD_FIRST} only`) : null);
    }

    function closeButton(r) {
      const pending = closing.get(r.symbol);
      if (pending && (pending.qty !== r.quantity || Date.now() - pending.at > 90000)) closing.delete(r.symbol);
      if (closing.has(r.symbol)) return h("button", { class: "btn sm close-pos", disabled: true }, h("span", { class: "spinner" }), h("span", null, "Closing"));
      if (!(r.available > 0)) return h("button", { class: "btn sm close-pos", disabled: true, title: "These shares are already in an open sell order" }, icon("x"), h("span", null, "Close"));
      return h("button", { class: "btn sm close-pos", title: `Sell ${num(r.available)} ${r.symbol} at market`, "aria-label": `Close ${r.symbol}`, onclick: () => closePosition(r) }, icon("x"), h("span", null, "Close"));
    }
    async function closePosition(r) {
      const qty = r.available;
      let plan;
      try { plan = await exitPlan(r, qty); } catch (e) { toast(e.message, "error", 8000); return; }
      const ok = await confirmModal({
        title: `Close ${r.symbol}?`,
        text: h("div", null,
          h("p", null, h("b", null, plan.text)),
          h("p", { class: "mt-8 small muted" }, plan.sess.text + "."),
          h("p", { class: "mt-8" }, `This is a real order in your ${brokerName()} account${r.price ? `, worth about ${money(r.price * qty)}` : ""}${r.pl !== null ? ` (${signedMoney(r.pl)} profit right now)` : ""}.`),
          qty < r.quantity ? h("p", { class: "mt-8" }, `${num(r.quantity - qty)} more shares are tied to an open order and are not sold.`) : null),
        confirmLabel: "Close position", danger: true,
      });
      if (!ok) return;
      closing.set(r.symbol, { qty: r.quantity, at: Date.now() });
      if (data) paint();
      try {
        const res = await api("/api/test-order", { method: "POST", body: { payload: plan.p, live: true, manual: true, confirm: "PLACE" } });
        if (res.placed) {
          toast(res.status === "awaiting_approval" ? `Approve the ${r.symbol} sale in the Robinhood app` : `Sell order for ${r.symbol} sent. The position closes when it fills.`, "success", 6000);
        } else {
          closing.delete(r.symbol);
          toast(`${r.symbol} was not closed: ${res.error || String(res.status).replace(/_/g, " ")}`, "error", 9000);
        }
      } catch (e) {
        closing.delete(r.symbol);
        toast(`${r.symbol} was not closed: ${e.message}`, "error", 9000);
      }
      busy = false;
      load(true);
    }

    // Close every stock position: one market sell per symbol, sent one after the other.
    let closingAll = false;
    function closeAll() {
      const rowsNow = () => (data && data.live ? data.live.holdings : []);
      const optionCount = data && data.live ? data.live.options.length : 0;
      let running = false, finished = false;
      const cancelFirst = h("input", { type: "checkbox" });
      const listEl = h("ul", { class: "ca-list" });
      const progressText = h("b", null, "");
      const bar = h("div", { class: "fill", style: { width: "0%" } });
      const resultEl = h("div");
      const goBtn = h("button", { class: "btn danger block" }, "Close all positions");
      const backBtn = h("button", { class: "btn block" }, "Never mind");
      const xBtn = h("button", { class: "btn ghost icon", "aria-label": "Close this window" }, icon("close"));
      const overlay = h("div", { class: "overlay" });
      const targets = () => rowsNow().filter((r) => (cancelFirst.checked ? r.quantity : r.available) > 0);
      const qtyOf = (r) => (cancelFirst.checked ? r.quantity : r.available);
      const describe = () => {
        const list = targets();
        put(clear(listEl), list.length ? list.map((r) => h("li", null, h("span", null, h("b", null, r.symbol), ` sell ${num(qtyOf(r))}`),
          h("span", null, r.price ? money(r.price * qtyOf(r)) : "", r.pl !== null ? h("i", { class: `num-${toneOf(r.pl)}` }, ` ${signedMoney(r.pl)}`) : null)))
          : h("li", null, h("span", null, "No shares are free to sell. Turn on the switch below to cancel the open orders that hold them.")));
        progressText.textContent = `Sending exit orders for 0 of ${list.length}`;
        goBtn.disabled = !list.length;
      };
      const close = () => {
        if (running) return;
        overlay.remove(); modal.remove(); document.removeEventListener("keydown", onKey);
      };
      const onKey = (e) => { if (e.key === "Escape") close(); };
      cancelFirst.addEventListener("change", describe);
      overlay.addEventListener("click", close);
      xBtn.addEventListener("click", close);
      backBtn.addEventListener("click", close);
      goBtn.addEventListener("click", async () => {
        if (finished) { close(); return; }
        running = true; closingAll = true;
        goBtn.disabled = backBtn.disabled = xBtn.disabled = cancelFirst.disabled = true;
        put(clear(goBtn), h("span", { class: "spinner" }), "Closing…");
        const problems = [];
        const post = (path, body) => api(path, { method: "POST", body });
        try {
          if (cancelFirst.checked) {
            progressText.textContent = "Looking for open orders…";
            const snap = await api("/api/trade/snapshot");
            const open = (snap.open_orders && snap.open_orders.items) || [];
            for (let i = 0; i < open.length; i++) {
              progressText.textContent = `Cancelling open orders, ${i + 1} of ${open.length}`;
              try {
                const res = await post("/api/trade/cancel", { kind: open[i].kind, order_id: open[i].id, confirm: "CANCEL" });
                if (res.is_error) problems.push(`Could not cancel the ${open[i].symbol || ""} order`);
              } catch (e) { problems.push(`Could not cancel the ${open[i].symbol || ""} order: ${e.message}`); }
            }
            if (open.length) {
              progressText.textContent = `Waiting for ${brokerName()} to free the shares…`;
              await sleep(2500);
              try { data = await api(`/api/portfolio?range=${range}&refresh=1`); } catch (e) { /* keep the numbers we have */ }
            }
          }
          const list = targets().map((r) => ({ ...r, sell: qtyOf(r) }));
          let sent = 0;
          for (let i = 0; i < list.length; i++) {
            const r = list[i];
            progressText.textContent = `Sending exit orders for ${i} of ${list.length}`;
            closing.set(r.symbol, { qty: r.quantity, at: Date.now() });
            try {
              const plan = await exitPlan(r, r.sell);
              const res = await post("/api/test-order", { payload: plan.p, live: true, manual: true, confirm: "PLACE" });
              if (res.placed) sent++;
              else { closing.delete(r.symbol); problems.push(`${r.symbol}: ${res.error || String(res.status).replace(/_/g, " ")}`); }
            } catch (e) { closing.delete(r.symbol); problems.push(`${r.symbol}: ${e.message}`); }
            bar.style.width = `${((i + 1) / list.length) * 100}%`;
            progressText.textContent = `Sending exit orders for ${i + 1} of ${list.length}`;
          }
          if (!list.length) bar.style.width = "100%";
          progressText.textContent = `${sent} of ${list.length} exit orders sent`;
          put(clear(resultEl),
            sent ? h("div", { class: "banner green" }, icon("ok"), h("div", { class: "grow text" }, `${sent} sell order${sent === 1 ? "" : "s"} sent. Each position disappears from the list when its order fills.`)) : null,
            problems.length ? h("div", { class: "banner red" }, icon("x"), h("div", { class: "grow text" }, h("b", null, "Not done: "), problems.join("; "))) : null,
            !sent && !problems.length ? h("div", { class: "banner amber" }, icon("info"), h("div", { class: "grow text" }, "There was nothing to sell.")) : null);
        } catch (e) {
          put(clear(resultEl), errorBox(e));
        }
        running = false; closingAll = false; finished = true;
        xBtn.disabled = false; goBtn.disabled = false;
        goBtn.className = "btn primary block";
        put(clear(goBtn), "Done");
        backBtn.remove();
        busy = false;
        load(true);
      });
      const modal = h("div", { class: "modal ca-modal", role: "dialog", "aria-label": "Close all positions" },
        h("div", { class: "ca-head" }, h("span", { class: "modal-icon tone-red" }, icon("alert")), h("h3", null, "Close all positions"), xBtn),
        h("div", { class: "ca-body" },
          h("p", null, h("b", null, "Keep this page open until it finishes. "), "Leaving the page stops the orders that were not sent yet."),
          h("p", { class: "muted" }, `${(() => { const ss = marketSession(); return ss.id === "extended_hours" || ss.id === "all_day_hours"
            ? `${ss.text}. Each position is sold with a limit order at its current bid, read just before it is sent`
            : ss.id === "closed" ? `${ss.text}. Market sell orders are sent now and wait for the next regular open`
            : "Market sell orders are sent for every stock position"; })()}. These are real orders${optionCount ? `; your ${optionCount} option position${optionCount === 1 ? " is" : "s are"} not touched` : ""}.`),
          listEl,
          h("label", { class: "ca-option" },
            h("span", { class: "ca-option-text" }, h("b", null, "Cancel all open orders first"), h("span", null, "Cancels pending orders before the sell orders go out, so shares tied to them are sold too.")),
            h("span", { class: "switch" }, cancelFirst, h("span")))),
        h("div", { class: "ca-progress" },
          h("div", { class: "row" }, h("span", null, "Progress"), progressText),
          h("div", { class: "bar-item" }, h("div", { class: "track" }, bar)),
          resultEl),
        h("div", { class: "ca-foot" }, goBtn, backBtn));
      describe();
      document.body.append(overlay, modal);
      document.addEventListener("keydown", onKey);
      setTimeout(() => backBtn.focus(), 30);
    }

    const tile = (label, value, lines, extra) => h("div", { class: "card pf-tile" },
      h("div", { class: "pf-tile-label" }, label), h("div", { class: "pf-tile-value" }, value), extra || null,
      h("div", { class: "pf-tile-foot" }, lines));

    function paint() {
      const d = data, live = d.live, s = d.stats, ex = d.executions;
      const rangeText = PF_RANGES.find((r) => r[0] === d.range)[2];

      put(clear(noticeEl), d.error ? h("div", { class: "banner amber" }, icon("plug"),
        h("div", { class: "grow" }, h("b", null, `${brokerName()} is not connected. `), h("span", { class: "text" }, live ? "These are the last known numbers. Connect it to update them." : "Connect it to see your portfolio here.")),
        h("a", { class: "btn sm", href: `/${brokerPageId()}` }, "Connect")) : null,
      live && live.note && !d.problem ? h("div", { class: "banner amber" }, icon("info"), h("div", { class: "grow text" }, `${live.note}.`)) : null,
      live && d.problem ? h("div", { class: "banner amber" }, icon("alert"),
        h("div", { class: "grow text" }, `${brokerName()} could not be read just now (${d.problem}). Showing the last known numbers; trying again by itself.`)) : null);

      // headline. A period longer than the recorded history is named by its real start.
      const spans = { "1d": 86400, "1w": 7 * 86400, "1m": 30 * 86400, "3m": 91 * 86400 };
      const sinceText = (since) => {
        const age = d.server_time - since;
        if (d.range !== "all" && age > spans[d.range] * 0.9) return d.range === "1d" ? "in the last 24 hours" : `in ${rangeText}`;
        return `since ${age < 86400 ? `${toDate(since).toDateString() === new Date().toDateString() ? "" : "yesterday "}${pad(toDate(since).getHours())}:${pad(toDate(since).getMinutes())}` : toDate(since).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" })}`;
      };
      const value = live ? live.value : null;
      valueEl.textContent = money(value);
      if (lastValue !== null && value !== null && value !== lastValue) {
        valueEl.classList.remove("tick-up", "tick-down");
        void valueEl.offsetWidth;
        valueEl.classList.add(value > lastValue ? "tick-up" : "tick-down");
      }
      if (value !== null) lastValue = value;
      const c = d.change || {};
      put(clear(changeEl), deltaTag(c.amount, c.pct),
        h("span", { class: "pf-change-note" }, c.amount === null || c.amount === undefined ? "No history for this period yet"
          : `${c.basis === "profit" ? "profit" : "change in value"} ${sinceText(c.since)}`));
      put(clear(liveEl), live && !d.problem && !d.error ? [h("i", { class: "live-dot" }), `Live, updated ${fmtTime(live.fetched_at).replace("Today ", "")}`] : live ? "Last known numbers" : null);

      put(clear(chartEl), live || d.series.length ? portfolioChart(d.series, value) : emptyState("No portfolio yet", `Connect ${brokerName()} to start recording.`, "activity"));
      put(clear(splitEl), live ? [
        h("div", null, h("span", null, "Invested"), h("b", null, money(live.invested))),
        h("div", null, h("span", null, "Cash"), h("b", null, money(live.cash))),
        h("div", null, h("span", null, "Buying power"), h("b", null, money(live.buying_power))),
        h("div", null, h("span", null, "Account"), h("b", null, `${acctShort(live.account)}`)),
      ] : null);

      // tiles
      const decided = s.wins + s.losses;
      const meter = decided ? h("div", { class: "pf-meter", role: "img", "aria-label": `${s.wins} won, ${s.losses} lost` },
        s.wins ? h("i", { class: "won", style: { flexGrow: String(s.wins) } }) : null, s.losses ? h("i", { class: "lost", style: { flexGrow: String(s.losses) } }) : null) : null;
      put(clear(tiles),
        tile("Open profit", live && live.open_pl !== null ? h("span", { class: `num-${toneOf(live.open_pl)}` }, signedMoney(live.open_pl)) : "—",
          live && live.open_pl !== null ? [h("span", null, h("b", null, signedPct(live.open_pl_pct)), " return on ", h("b", null, money(live.cost)), " cost")] : [h("span", null, "On positions you hold now")]),
        tile("Realized profit", s.closed ? h("span", { class: `num-${toneOf(s.realized)}` }, signedMoney(s.realized)) : money(0),
          s.closed ? [h("span", null, "Best ", h("b", null, signedMoney(s.best))), h("span", null, "Worst ", h("b", null, signedMoney(s.worst)))] : [h("span", null, "From trades you have closed")]),
        tile("Trades executed", num(ex.executed),
          [h("span", null, h("b", null, num(ex.executed_today)), " today"), h("span", null, h("b", null, num(ex.open_now)), " open now"), h("span", null, h("b", null, num(s.closed)), " closed")]),
        tile("Win rate", s.win_rate === null ? "—" : `${s.win_rate}%`,
          decided ? [h("span", null, h("b", null, num(s.wins)), " won"), h("span", null, h("b", null, num(s.losses)), " lost"),
            s.average_win !== null ? h("span", null, "Avg win ", h("b", null, money(s.average_win))) : null,
            s.average_loss !== null ? h("span", null, "Avg loss ", h("b", null, money(Math.abs(s.average_loss)))) : null]
            : [h("span", null, "Counted when a trade is closed")], meter));

      // holdings
      const rows = live ? live.holdings : [];
      const opts = live ? live.options : [];
      holdingsSub.textContent = live ? `${rows.length + opts.length} position${rows.length + opts.length === 1 ? "" : "s"}` : "";
      put(clear(closeAllSlot), closingAll ? h("button", { class: "btn sm close-pos", disabled: true }, h("span", { class: "spinner" }), "Closing all")
        : rows.length ? h("button", { class: "btn sm close-pos", title: "Sell every stock position at market", onclick: closeAll }, icon("x"), "Close all") : null);
      drawHoldings();

      // closed trades
      tradesSub.textContent = s.closed ? (d.trades_source === "robinhood" ? "From Robinhood's realized profit and loss" : "From orders placed through ProfitBridge") : "";
      put(clear(tradesEl), d.recent_trades.length ? h("div", { class: "feed" }, d.recent_trades.map((t) => h("div", { class: "feed-item static" },
        h("span", { class: `feed-icon ${t.pnl > 0 ? "tone-green" : t.pnl < 0 ? "tone-red" : "tone-gray"}` }, icon(t.pnl >= 0 ? "check" : "close")),
        h("div", { class: "feed-main" }, h("b", null, `${t.symbol}${t.quantity ? ` × ${num(t.quantity)}` : ""}`),
          h("span", null, [t.pnl > 0 ? "Won" : t.pnl < 0 ? "Lost" : "Even", t.exit_price ? `, closed at ${money(t.exit_price)}` : "", t.asset !== "stock" ? `, ${t.asset}` : ""].join(""))),
        h("div", { class: "feed-side" }, h("b", { class: `num-${toneOf(t.pnl)}` }, signedMoney(t.pnl), t.pct !== null && t.pct !== undefined ? ` (${signedPct(t.pct)})` : ""), h("time", null, t.ts ? fmtTime(t.ts) : "")))))
        : emptyState("No closed trades yet", "When you sell something you bought, the result and your win rate show up here.", "clock"));
    }

    async function load(force) {
      if (busy || !alive) return;
      busy = true;
      try {
        const d = await api(`/api/portfolio?range=${range}${force ? "&refresh=1" : ""}`);
        if (alive && d.range === range) { data = d; paint(); }
      } catch (e) {
        if (!data) put(clear(chartEl), errorBox(e));
      }
      busy = false;
    }
    return { el, load, stop: () => { alive = false; } };
  }

  function activityChart(series) {
    const W = 700, H = 230, n = series.length;
    if (n < 2) return emptyState("Not enough data yet");
    const a = series.map((d) => d.alerts);
    const b = series.map((d) => d.sent + d.dry_run + d.failed);
    const top = Math.max(4, Math.ceil(Math.max(...a, ...b) / 4) * 4);
    const xy = (arr) => arr.map((v, i) => [(i / (n - 1)) * W, H - (v / top) * (H - 10)]);
    const el = svg("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img", "aria-label": "Alerts and orders per day" });
    const defs = svg("defs");
    const grad = (id, color) => defs.appendChild(svg("linearGradient", { id, x1: 0, y1: 0, x2: 0, y2: 1 },
      svg("stop", { offset: "0", "stop-color": color, "stop-opacity": ".26" }), svg("stop", { offset: "1", "stop-color": color, "stop-opacity": "0" })));
    grad("gA", "var(--accent)");
    grad("gB", "var(--green)");
    el.appendChild(defs);
    for (let i = 0; i <= 4; i++) {
      const y = H - ((H - 10) * i) / 4;
      el.appendChild(svg("line", { class: "grid-line", x1: 0, x2: W, y1: y, y2: y }));
    }
    const draw = (arr, gid, color) => {
      const line = smoothPath(xy(arr));
      el.appendChild(svg("path", { d: `${line} L ${W} ${H} L 0 ${H} Z`, fill: `url(#${gid})` }));
      el.appendChild(svg("path", { class: "line", d: line, stroke: color }));
    };
    draw(a, "gA", "var(--accent)");
    draw(b, "gB", "var(--green)");
    const cross = svg("line", { class: "cross", x1: 0, x2: 0, y1: 0, y2: H, style: "display:none" });
    el.appendChild(cross);

    const label = (iso) => { const [, m, d] = iso.split("-"); return `${Number(d)} ${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][Number(m) - 1]}`; };
    const tip = h("div", { class: "chart-tip", style: { display: "none" } });
    const dotA = h("span", { class: "chart-dot", style: { background: "var(--accent)", display: "none" } });
    const dotB = h("span", { class: "chart-dot", style: { background: "var(--green)", display: "none" } });
    const plot = h("div", { style: { position: "relative" } }, el, dotA, dotB, tip);
    const hide = () => { tip.style.display = dotA.style.display = dotB.style.display = "none"; cross.style.display = "none"; };
    plot.addEventListener("mousemove", (e) => {
      const r = plot.getBoundingClientRect();
      const i = Math.max(0, Math.min(n - 1, Math.round(((e.clientX - r.left) / r.width) * (n - 1))));
      const px = (i / (n - 1)) * 100;
      const yPct = (v) => `${((H - (v / top) * (H - 10)) / H) * 100}%`;
      cross.setAttribute("x1", (i / (n - 1)) * W); cross.setAttribute("x2", (i / (n - 1)) * W); cross.style.display = "";
      dotA.style.left = dotB.style.left = `${px}%`;
      dotA.style.top = yPct(a[i]); dotB.style.top = yPct(b[i]);
      dotA.style.display = dotB.style.display = "block";
      put(clear(tip), h("b", null, label(series[i].date)),
        h("div", null, h("span", null, h("i", { style: { background: "var(--accent)" } }), "Alerts"), h("span", null, String(a[i]))),
        h("div", null, h("span", null, h("i", { style: { background: "var(--green)" } }), "Orders"), h("span", null, String(b[i]))));
      tip.style.left = `${Math.max(12, Math.min(88, px))}%`;
      tip.style.display = "block";
    });
    plot.addEventListener("mouseleave", hide);
    const marks = [0, Math.round((n - 1) / 3), Math.round(((n - 1) * 2) / 3), n - 1];
    return h("div", { class: "chart-box" }, h("span", { class: "chart-y" }, `${top} per day`), plot,
      h("div", { class: "chart-x" }, marks.map((i) => h("span", null, label(series[i].date)))));
  }

  // ---------------------------------------------------------------- Alert / order detail drawers
  function showAlert(id) {
    openDrawer(`Alert #${id}`, "Incoming webhook", async () => {
      const a = await api(`/api/alerts/${id}`);
      const parts = [
        h("div", { class: "drawer-section" }, kv([
          ["Received", `${fmtFull(a.ts)} (${rel(a.ts)})`],
          ["Status", badge(a.status, ALERT_STATUS)],
          ["Reason", a.reason || null],
          ["From IP", a.ip ? h("span", { class: "mono" }, a.ip) : null],
          ["Symbol", a.symbol],
          ["Side", sideCell(a.side)],
          ["Quantity", a.qty === null ? null : num(a.qty)],
          ["Asset", a.asset],
          ["Reference", a.ref_id ? h("span", { class: "mono small" }, a.ref_id) : null],
        ])),
        h("div", { class: "drawer-section" }, h("h4", null, "Alert message (secret removed)"), jsonView(a.payload)),
      ];
      if (a.orders && a.orders.length) {
        parts.push(h("div", { class: "drawer-section" }, h("h4", null, "Resulting order"),
          dataTable({ compact: true, rows: a.orders, onRow: (o) => showOrder(o.id), columns: [
            { label: "Time", render: (o) => fmtTime(o.ts) },
            { label: "Status", render: (o) => badge(o.status) },
            { label: "Mode", render: (o) => modeTag(o.live) },
            { label: "Order", render: (o) => o.summary },
          ] })));
      }
      return parts;
    });
  }

  function showOrder(id) {
    openDrawer(`Order #${id}`, `Order attempt and ${brokerName()}'s answer`, async () => {
      const o = await api(`/api/orders/${id}`);
      const parts = [];
      if (o.error) parts.push(h("div", { class: "banner red" }, icon("x"), h("div", { class: "grow" }, h("b", null, "Error: "), h("span", { class: "text" }, o.error))));
      if (o.note) parts.push(h("div", { class: "banner blue" }, icon("info"), h("div", { class: "grow text" }, o.note)));
      parts.push(h("div", { class: "drawer-section" }, kv([
        ["Time", `${fmtFull(o.ts)} (${rel(o.ts)})`],
        ["Status", badge(o.status)],
        ["Mode", h("span", null, modeTag(o.live), " ", o.live ? "Real order attempt" : "Dry run, nothing sent")],
        ["Order", h("b", null, o.summary || "—")],
        ["Source", o.source],
        ["Filled", o.placed ? (fillText(o) || "Nothing yet") : undefined],
        ["Robinhood state", o.rh_state ? String(o.rh_state).replace(/_/g, " ") : undefined],
        ["Robinhood order id", o.rh_order_id ? h("span", { class: "mono small" }, o.rh_order_id) : undefined],
        ["Last checked", o.rh_updated ? `${fmtFull(o.rh_updated)} (${rel(o.rh_updated)})` : undefined],
        ["Account", o.account ? h("span", { class: "mono" }, o.account) : undefined],
        [`${brokerName()} tool`, o.tool ? h("span", { class: "mono" }, o.tool) : null],
        ["Option contract", o.option_id ? h("span", { class: "mono small" }, o.option_id) : undefined],
        ["Reference", o.ref_id ? h("span", { class: "mono small" }, o.ref_id) : null],
      ])));
      if (o.problems && o.problems.length) {
        parts.push(h("div", { class: "drawer-section" }, h("h4", null, "Problems"), h("ul", { class: "steps" }, o.problems.map((p) => h("li", null, p)))));
      }
      if (o.arguments) parts.push(h("div", { class: "drawer-section" }, h("div", { class: "flex between" }, h("h4", null, `Arguments sent to ${brokerName()}`),
        h("button", { class: "btn sm ghost", onclick: () => copyText(JSON.stringify(o.arguments, null, 2)) }, icon("copy"), "Copy")), jsonView(o.arguments)));
      if (o.result) parts.push(h("div", { class: "drawer-section" }, h("h4", null, `${brokerName()}'s answer`), jsonView(o.result)));
      if (o.rh_order) parts.push(h("div", { class: "drawer-section" }, h("h4", null, "Order at Robinhood now"), jsonView(o.rh_order)));
      if (o.signal) parts.push(h("div", { class: "drawer-section" }, h("h4", null, "Parsed alert"), jsonView(o.signal)));
      if (o.alerts && o.alerts.length) {
        parts.push(h("div", { class: "drawer-section" }, h("h4", null, "Original alert"),
          dataTable({ compact: true, rows: o.alerts, onRow: (a) => showAlert(a.id), columns: [
            { label: "Time", render: (a) => fmtTime(a.ts) },
            { label: "Status", render: (a) => badge(a.status, ALERT_STATUS) },
            { label: "IP", render: (a) => a.ip },
          ] })));
      }
      return parts;
    });
  }

  // ---------------------------------------------------------------- Alerts
  RENDER.alerts = async (root, top) => {
    const f = state.alertFilters;
    const listBox = h("div", null, loadingBox());
    put(top, h("button", { class: "btn sm", onclick: () => {
      const params = new URLSearchParams({ ...f });
      params.delete("page");
      window.location.href = `/api/alerts/export.csv?${params}`;
    } }, icon("download"), "Export CSV"), h("button", { class: "btn sm", onclick: () => load() }, icon("refresh"), "Refresh"));

    async function load() {
      const params = new URLSearchParams({ ...f, size: 50 });
      try {
        const r = await api(`/api/alerts?${params}`);
        put(clear(listBox), 
          dataTable({
            rows: r.items,
            onRow: (a) => showAlert(a.id),
            empty: emptyState("No alerts found", f.q || f.status || f.date_from || f.date_to ? "Try other filters." : "Webhook requests from TradingView appear here."),
            columns: [
              { label: "Time", render: (a) => h("span", { class: "time-cell" }, fmtTime(a.ts)) },
              { label: "Status", render: (a) => badge(a.status, ALERT_STATUS) },
              { label: "Symbol", render: (a) => a.symbol ? h("span", { class: "strong" }, a.symbol) : null },
              { label: "Side", render: (a) => sideCell(a.side) },
              { label: "Qty", cls: "num", render: (a) => a.qty === null ? null : num(a.qty) },
              { label: "Asset", render: (a) => a.asset },
              { label: "From", render: (a) => a.ip ? h("span", { class: "mono small" }, a.ip) : null },
              { label: "Reason", render: (a) => a.reason ? h("div", { class: "cell-trunc", title: a.reason }, a.reason) : null },
            ],
          }),
          pager(r, (p) => { f.page = p; load(); }));
      } catch (e) { clear(listBox).appendChild(errorBox(e)); }
    }

    const reload = () => { f.page = 1; load(); };
    const search = h("input", { class: "input search", placeholder: "Search symbol, reason, IP…", value: f.q,
      oninput: debounce((e) => { f.q = e.target.value.trim(); reload(); }, 300) });
    const filters = h("div", { class: "filters" }, search,
      selectInput([["", "All statuses"], ...Object.entries(ALERT_STATUS).map(([k, v]) => [k, v[0]])], f.status, (v) => { f.status = v; reload(); }),
      h("input", { class: "input", type: "date", value: f.date_from, title: "From", onchange: (e) => { f.date_from = e.target.value; reload(); } }),
      h("input", { class: "input", type: "date", value: f.date_to, title: "To", onchange: (e) => { f.date_to = e.target.value; reload(); } }),
      h("button", { class: "btn sm ghost", onclick: () => { Object.assign(f, { status: "", q: "", date_from: "", date_to: "", page: 1 }); route(); } }, "Clear"));

    put(clear(root), 
      h("div", { class: "page-head" }, h("div", null, h("p", null, "Every webhook request that reached the bridge, including rejected and unauthorized ones."))),
      h("section", { class: "card" }, filters, listBox));
    await load();
    state.onChange = () => { if (f.page === 1) load(); };
  };

  // ---------------------------------------------------------------- Orders
  RENDER.orders = async (root, top) => {
    const f = state.orderFilters;
    const listBox = h("div", null, loadingBox());
    const exportBtn = h("button", { class: "btn sm", onclick: () => {
      const params = new URLSearchParams({ ...f });
      params.delete("page");
      window.location.href = `/api/orders/export.csv?${params}`;
    } }, icon("download"), "Export CSV");
    put(top, exportBtn, h("button", { class: "btn sm", onclick: () => load() }, icon("refresh"), "Refresh"));

    async function load() {
      const params = new URLSearchParams({ ...f, size: 50 });
      try {
        const r = await api(`/api/orders?${params}`);
        put(clear(listBox), 
          dataTable({
            rows: r.items,
            onRow: (o) => showOrder(o.id),
            empty: emptyState("No orders found", "Order attempts from alerts and test orders appear here."),
            columns: [
              { label: "Time", render: (o) => h("span", { class: "time-cell" }, fmtTime(o.ts)) },
              { label: "Status", render: (o) => badge(o.status) },
              { label: "Mode", render: (o) => modeTag(o.live) },
              { label: "Order", render: (o) => h("div", null, h("div", { class: "strong cell-trunc" }, o.summary || "—"),
                o.error || o.note ? h("div", { class: "sub cell-trunc", title: o.error || o.note }, o.error || o.note) : null) },
              { label: "Filled", cls: "num", render: (o) => fillText(o) },
              { label: "Source", render: (o) => h("span", { class: "tag" }, o.source || "—") },
            ],
          }),
          pager(r, (p) => { f.page = p; load(); }));
      } catch (e) { clear(listBox).appendChild(errorBox(e)); }
    }

    const reload = () => { f.page = 1; load(); };
    const filters = h("div", { class: "filters" },
      h("input", { class: "input search", placeholder: "Search symbol, error, tool…", value: f.q,
        oninput: debounce((e) => { f.q = e.target.value.trim(); reload(); }, 300) }),
      selectInput([["", "All statuses"], ...Object.entries(ORDER_STATUS).map(([k, v]) => [k, v[0].replace("Robinhood", brokerName())])], f.status, (v) => { f.status = v; reload(); }),
      state.hasOptions ? selectInput([["", "Stocks & options"], ["stock", "Stocks"], ["option", "Options"]], f.asset, (v) => { f.asset = v; reload(); }) : null,
      selectInput([["", "Live & dry run"], ["1", "Live only"], ["0", "Dry run only"]], f.live, (v) => { f.live = v; reload(); }),
      h("input", { class: "input", type: "date", value: f.date_from, title: "From", onchange: (e) => { f.date_from = e.target.value; reload(); } }),
      h("input", { class: "input", type: "date", value: f.date_to, title: "To", onchange: (e) => { f.date_to = e.target.value; reload(); } }),
      h("button", { class: "btn sm ghost", onclick: () => { Object.assign(f, { status: "", asset: "", live: "", q: "", date_from: "", date_to: "", page: 1 }); route(); } }, "Clear"));

    put(clear(root), 
      h("div", { class: "page-head" }, h("div", null, h("p", null, `Every order the bridge built, what was sent to ${brokerName()}, and ${brokerName()}'s answer.`))),
      h("section", { class: "card" }, filters, listBox));
    await load();
    state.onChange = () => load();
  };

  // ---------------------------------------------------------------- Logs (administrators) / Activity (members)
  // Members see what happened in their account in plain words. Administrators see every technical
  // line of their own account, and the server log with every account and the start-up lines.
  RENDER.logs = async (root, top) => {
    const admin = isAdmin();
    const LEVEL_WORD = { INFO: "Info", WARNING: "Warning", ERROR: "Problem", CRITICAL: "Problem", DEBUG: "Debug" };
    const f = { level: "", q: "" };
    let view = "mine";          // "mine" | "server" (administrators only)
    let maxId = 0;
    let minId = 0;
    let liveOn = true;
    let serverTop = "";
    const list = h("div", { class: "log-list" });
    const olderBtn = h("button", { class: "btn sm", onclick: () => loadOlder() }, "Load older");
    const foot = h("span", null);
    const liveLabel = h("span", { class: "flex small muted" }, h("span", { class: "live-dot" }), "Live");

    function line(r) {
      if (!admin) {
        return h("div", { class: "log-line activity" },
          h("span", { class: "t" }, fmtFull(r.ts)),
          h("span", { class: `lv lv-${r.level}` }, h("span", null, LEVEL_WORD[r.level] || r.level)),
          h("span", { class: "m" }, r.message));
      }
      return h("div", { class: "log-line" },
        h("span", { class: "t" }, r.time || fmtFull(r.ts)),
        h("span", { class: `lv lv-${r.level}` }, h("span", null, r.level)),
        h("span", { class: "lg", title: r.logger }, r.logger),
        h("span", { class: "m" }, r.message));
    }

    const empty = () => emptyState(admin ? "No log lines" : "No activity yet",
      f.q || f.level ? "Try other filters." : (admin ? "Bridge activity will be logged here." : "Connections, signals and orders in your account show up here."));

    async function loadServer() {
      const params = new URLSearchParams({ level: f.level, q: f.q, limit: 400 });
      const r = await api(`/api/admin/server-log?${params}`);
      foot.textContent = `Every account and the start-up lines, from ${r.file}`;
      olderBtn.style.display = "none";
      const key = r.items.length ? `${r.items[0].time}|${r.items[0].message}|${r.items.length}` : "";
      if (key === serverTop && list.firstChild) return;
      serverTop = key;
      clear(list);
      if (!r.items.length) { list.appendChild(empty()); return; }
      r.items.forEach((x) => list.appendChild(line(x)));
    }

    async function loadFresh() {
      if (view === "server") { serverTop = ""; return loadServer(); }
      const params = new URLSearchParams({ level: f.level, q: f.q, limit: 200 });
      const r = await api(`/api/logs?${params}`);
      foot.textContent = admin ? "Your account only. Also written to storage/logs/bridge.log on the server." : "";
      olderBtn.style.display = "";
      clear(list);
      if (!r.items.length) { list.appendChild(empty()); maxId = 0; minId = 0; return; }
      r.items.forEach((x) => list.appendChild(line(x)));
      maxId = r.items[0].id;
      minId = r.items[r.items.length - 1].id;
      olderBtn.disabled = r.items.length < 200;
    }

    async function loadNew() {
      if (!liveOn || document.hidden) return;
      try {
        if (view === "server") { await loadServer(); return; }
        const params = new URLSearchParams({ level: f.level, q: f.q, after_id: maxId, limit: 500 });
        const r = await api(`/api/logs?${params}`);
        if (!r.items.length) return;
        if (list.querySelector(".empty")) clear(list);
        for (const x of r.items) list.insertBefore(line(x), list.firstChild);
        maxId = r.items[r.items.length - 1].id;
        if (!minId) minId = r.items[0].id;
      } catch (e) { /* retry next tick */ }
    }

    async function loadOlder() {
      if (!minId || view === "server") return;
      olderBtn.disabled = true;
      try {
        const params = new URLSearchParams({ level: f.level, q: f.q, before_id: minId, limit: 200 });
        const r = await api(`/api/logs?${params}`);
        r.items.forEach((x) => list.appendChild(line(x)));
        if (r.items.length) minId = r.items[r.items.length - 1].id;
        olderBtn.disabled = r.items.length < 200;
      } catch (e) { toast(e.message, "error"); olderBtn.disabled = false; }
    }

    const reload = () => loadFresh().catch((e) => { clear(list).appendChild(errorBox(e)); });
    const liveSwitch = switchInput(true, (on) => { liveOn = on; liveLabel.style.visibility = on ? "visible" : "hidden"; if (on) loadNew(); }, "Live updates");

    let seg = null;
    if (admin) {
      const bMine = h("button", { class: "active", type: "button" }, "My account");
      const bServer = h("button", { type: "button" }, "Server log (all accounts)");
      const pick = (v) => { view = v; bMine.classList.toggle("active", v === "mine"); bServer.classList.toggle("active", v === "server"); reload(); };
      bMine.onclick = () => pick("mine");
      bServer.onclick = () => pick("server");
      seg = h("div", { class: "segmented", role: "group", "aria-label": "Which log" }, bMine, bServer);
    }

    const levels = admin
      ? [["", "All levels"], ["INFO", "Info and above"], ["WARNING", "Warnings and errors"], ["ERROR", "Errors only"]]
      : [["", "Everything"], ["WARNING", "Warnings and problems"], ["ERROR", "Problems only"]];
    const filters = h("div", { class: "filters" },
      seg,
      h("input", { class: "input search", placeholder: admin ? "Search messages…" : "Search your activity…", oninput: debounce((e) => { f.q = e.target.value.trim(); reload(); }, 300) }),
      selectInput(levels, f.level, (v) => { f.level = v; reload(); }),
      h("div", { class: "grow" }),
      liveLabel, liveSwitch);

    const download = () => {
      window.location.href = view === "server" ? "/api/admin/server-log.txt" : `/api/logs/export.txt?${new URLSearchParams(f)}`;
    };
    put(top, h("button", { class: "btn sm", onclick: download }, icon("download"), "Download"),
      h("button", { class: "btn sm", onclick: reload }, icon("refresh"), "Refresh"));
    put(clear(root),
      h("div", { class: "page-head" }, h("div", null, h("p", null, admin
        ? "Every technical line, saved permanently. Newest at the top. Members only see a plain Activity view of their own account."
        : "What happened in your account: broker connection, signals, orders and problems. Newest at the top."))),
      h("section", { class: "card" }, filters, list, h("div", { class: "table-foot" }, foot, olderBtn)));
    await loadFresh();
    addTimer(loadNew, 3000);
  };

  // ---------------------------------------------------------------- Robinhood
  RENDER.robinhood = async (root, top) => {
    const tabs = [
      ["connection", "Connection"],
      ["accounts", "Accounts"],
      ["portfolio", "Portfolio"],
      ["positions", "Stock positions"],
      ["option_positions", "Option positions"],
      ["equity_orders", "Stock orders"],
      ["option_orders", "Option orders"],
      ["approvals", "Pending approvals"],
      ["realized_pnl", "Realized profit"],
      ["trade_history", "Closed trades"],
    ];
    const tabBar = h("div", { class: "tabs", role: "tablist" });
    const body = h("div");
    const refreshBtn = h("button", { class: "btn sm", onclick: () => show(state.rhTab) }, icon("refresh"), "Refresh");
    top.appendChild(refreshBtn);

    // Three lists exist only on Robinhood's Agentic server. With the email and password
    // connection their tabs are hidden instead of showing an error.
    const AGENTIC_ONLY = ["approvals", "realized_pnl", "trade_history"];
    state.onRhMethod = (method) => {
      for (const b of tabBar.children) b.hidden = method === "login" && AGENTIC_ONLY.includes(b.dataset.tab);
      if (method === "login" && AGENTIC_ONLY.includes(state.rhTab)) state.rhTab = "connection";
    };

    function show(id) {
      state.rhTab = id;
      for (const b of tabBar.children) b.classList.toggle("active", b.dataset.tab === id);
      stopTimers();
      addTimer(pulseTick, 2000);
      if (id === "connection") return showConnection(body);
      if (id === "accounts") return showAccounts(body);
      return showData(body, id, tabs.find((t) => t[0] === id)[1]);
    }
    for (const [id, label] of tabs) tabBar.appendChild(h("button", { dataset: { tab: id }, onclick: () => show(id) }, label));
    put(clear(root), 
      h("div", { class: "page-head" }, h("div", null, h("p", null, "Your Robinhood connection and live account data (read-only)."))),
      tabBar, body);
    try { state.onRhMethod((await api("/api/robinhood/status")).method); } catch (e) { /* all tabs stay */ }
    await show(state.rhTab);
  };

  async function showConnection(body) {
    clear(body).appendChild(loadingBox());
    let s;
    try { s = await api("/api/robinhood/status"); } catch (e) { clear(body).appendChild(errorBox(e)); return; }
    const connected = s.logged_in && !s.login_problem;
    // Robinhood has two connections and a person can have one or both at the same time.
    const cons = s.connections || {};
    const agentic = cons.agentic || { logged_in: s.logged_in && s.method !== "login" };
    const viaLogin = cons.login || { logged_in: s.method === "login" };
    const liveCount = Object.values(cons).filter((c) => c.logged_in).length;
    const anyLogin = Object.entries(cons).some(([name, c]) => name !== "agentic" && c.logged_in);
    if (state.onRhMethod) state.onRhMethod(s.logged_in ? s.method : "agentic");
    const loginBox = h("div");
    const signBox = h("div");

    // The second way in: Robinhood email and password, right on this page.
    function openSignIn(initial, slot) {
      clear(loginBox);
      slot = slot || (initial && initial.slot) || "login";
      const another = slot === "new" || (slot !== "login" && !(cons[slot] || {}).logged_in);
      const again = !another && (cons[slot] || {}).logged_in;
      put(clear(signBox), h("div", { class: "result-card mt-16" },
        h("div", null, h("b", null, another ? "Connect another Robinhood login" : again ? "Sign in again with your Robinhood email and password" : "Connect with your Robinhood email and password"),
          h("div", { class: "small muted" }, another
            ? "Sign in with the email and password of the other Robinhood login. Its accounts are added next to the ones you already have; nothing that is connected changes."
            : again ? "The current login keeps working until this sign-in has finished."
            : agentic.logged_in ? "One step, no address to copy. It adds your ordinary Robinhood accounts next to the Agentic one."
            : "One step, no address to copy. It trades your ordinary Robinhood accounts.")),
        rhSignInForm(() => { state.session.robinhood_connected = true; state.session.broker_connected = true; toast("Robinhood is connected"); updateStatus(); showConnection(body); }, { initial, slot }),
        h("div", null, h("button", { class: "btn ghost sm", onclick: async () => { await api("/api/robinhood/signin/cancel", { method: "POST" }).catch(() => {}); clear(signBox); } }, "Close"))));
      signBox.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }

    function renderLoginBox(ls) {
      clear(loginBox);
      if (!ls || ls.state === "idle" || ls.state === "done") return;
      if (ls.state === "error") {
        loginBox.appendChild(h("div", { class: "banner red mt-16" }, icon("x"), h("div", { class: "grow" }, h("b", null, "Login failed. "), h("span", { class: "text" }, ls.error || ""))));
        return;
      }
      const link = ls.url;
      loginBox.appendChild(h("div", { class: "result-card mt-16" },
        h("div", { class: "flex" }, h("span", { class: "spinner" }), h("b", null, link ? "Waiting for you to approve in Robinhood…" : "Starting login…")),
        link ? h("ol", { class: "steps" },
          h("li", null, "Click ", h("b", null, "Open Robinhood login"), " and sign in."),
          h("li", null, "Approve access for the agent."),
          h("li", null, rhNeedsCopy(ls) ? "Copy the address of the page Robinhood ends on and come back here." : "Come back here. This page updates by itself.")) : null,
        link ? h("div", { class: "btn-row" },
          h("a", { class: "btn primary", href: link, target: "_blank", rel: "noopener noreferrer" }, icon("link"), "Open Robinhood login"),
          h("button", { class: "btn", onclick: () => copyText(link, "Login link copied") }, icon("copy"), "Copy link"),
          h("button", { class: "btn ghost", onclick: async () => { await api("/api/robinhood/login/cancel", { method: "POST" }).catch(() => {}); showConnection(body); } }, "Cancel")) : null,
        link && rhNeedsCopy(ls) ? clipboardFinish((st) => {
          if (st.state === "done") { state.session.robinhood_connected = true; toast("Robinhood is connected"); updateStatus(); showConnection(body); } else renderLoginBox(st);
        }) : null));
    }

    async function startLogin(fresh) {
      if (fresh) {
        const ok = await confirmModal({ title: "Log in again?", text: "You sign in on Robinhood's own page again. The current Agentic login keeps working until the new one is finished.", confirmLabel: "Log in again" });
        if (!ok) return;
      }
      clear(signBox);
      try {
        const ls = await api("/api/robinhood/login", { method: "POST", body: { fresh } });
        if (ls.state === "done") { toast("Robinhood is connected"); showConnection(body); updateStatus(); return; }
        renderLoginBox(ls);
        if (ls.url) window.open(ls.url, "_blank", "noopener");
        pollLogin();
      } catch (e) { toast(e.message, "error"); }
    }

    let polling = false;
    async function pollLogin() {
      if (polling) return;
      polling = true;
      for (let i = 0; i < 400 && state.route === "robinhood" && state.rhTab === "connection"; i++) {
        await sleep(2000);
        let st;
        try { st = await api("/api/robinhood/status"); } catch (e) { continue; }
        const ls = st.login;
        if (ls.state === "done") { polling = false; state.session.robinhood_connected = true; toast("Robinhood is connected"); updateStatus(); showConnection(body); return; }
        if (ls.state === "error" || ls.state === "idle") { polling = false; renderLoginBox(ls); return; }
        renderLoginBox(ls);
      }
      polling = false;
    }

    const refreshBtn = (which) => h("button", { class: "btn sm", onclick: async (e) => {
      e.currentTarget.disabled = true;
      try { await api("/api/robinhood/refresh", { method: "POST", body: { which } }); toast("Token refreshed"); showConnection(body); updateStatus(); }
      catch (ex) { toast(ex.message, "error"); showConnection(body); }
    } }, icon("refresh"), "Refresh token");
    const disconnectBtn = (which, other) => h("button", { class: "btn sm ghost", style: { color: "var(--red)" }, onclick: async () => {
      const isLogin = which !== "agentic";
      const name = isLogin ? `email and password${(cons[which] || {}).username ? ` (${cons[which].username})` : ""}` : "Robinhood Agentic";
      const ok = await confirmModal({ title: `Disconnect ${name}?`, text: (isLogin
        ? "The saved login is deleted here and the session is ended at Robinhood. Your Robinhood password is not stored, so there is nothing else to remove."
        : "The saved login is deleted here. To fully remove access, also remove the agent in the Robinhood app.")
        + (other ? " Your other Robinhood connections stay connected." : ""), confirmLabel: "Disconnect", danger: true, typeToConfirm: "DISCONNECT" });
      if (!ok) return;
      try {
        const st = await api("/api/robinhood/logout", { method: "POST", body: { confirm: "DISCONNECT", which } });
        state.session.robinhood_connected = !!st.logged_in;
        if (!st.logged_in) { try { sessionStorage.setItem("tb-skip-connect", "1"); } catch (e2) { /* fine */ } }
        toast("Disconnected"); updateStatus(); showConnection(body);
      } catch (ex) { toast(ex.message, "error", 9000); }
    } }, icon("logout"), "Disconnect");

    // One panel per connection: its state, its facts and its own buttons.
    const panel = (c, which, title, about, connectBtn, againBtn, other) => {
      const on = !!c.logged_in;
      const tone = !on ? "tone-gray" : c.problem ? "tone-amber" : "tone-green";
      return h("div", { class: `rh-conn${on ? " on" : ""}`, dataset: { conn: which } },
        h("div", { class: "rh-conn-head" },
          h("div", null, h("b", null, title), which !== "agentic" && c.username ? h("span", { class: "small muted" }, ` (${c.username})`) : null),
          h("span", { class: `badge ${tone}` }, !on ? "Not connected" : c.problem ? "Needs attention" : "Connected")),
        h("p", { class: "small muted" }, c.problem || about),
        on ? kv([
          ["Access token", `valid for ${duration(c.token_expires_in)}`],
          ["Refreshes by itself", c.has_refresh_token ? "Yes" : "No, log in again when it expires"],
          ["Last refresh", c.last_refresh_at ? `${fmtFull(c.last_refresh_at)} (${rel(c.last_refresh_at)})` : null],
          ["Logged in", c.logged_in_at ? fmtFull(c.logged_in_at) : null],
          ["Server", h("span", { class: "mono small" }, c.server_url)],
        ], true) : null,
        h("div", { class: "btn-row mt-12" }, on ? [refreshBtn(which), againBtn, disconnectBtn(which, other)] : connectBtn));
    };

    const agenticPanel = panel(agentic, "agentic", "Robinhood Agentic",
      "Robinhood's own sign-in page. Trades the Agentic (bot) account; your other accounts are view only through it.",
      h("button", { class: `btn ${viaLogin.logged_in ? "" : "primary"}`, onclick: () => startLogin(false) }, icon("plug"), "Connect Robinhood"),
      h("button", { class: "btn sm", onclick: () => startLogin(true) }, icon("key"), "Log in again"), liveCount > 1);
    // every email + password login: the first one always has a panel, the others once connected
    const loginNames = Object.keys(cons).filter((name) => name !== "agentic" && (name === "login" || cons[name].logged_in));
    if (!loginNames.includes("login")) loginNames.unshift("login");
    const loginPanels = s.login_method_enabled || anyLogin ? loginNames.map((name) => panel(name === "login" ? viaLogin : cons[name], name, "Email and password",
      "Signs in right here in one step. Trades your ordinary Robinhood accounts (individual, IRA…).",
      h("button", { class: "btn", onclick: () => openSignIn(null, name) }, icon("key"), "Use email and password"),
      h("button", { class: "btn sm", onclick: () => openSignIn(null, name) }, icon("key"), "Log in again"), liveCount > 1)) : [];
    const loginPanel = loginPanels.length ? loginPanels : null;
    const both = liveCount > 1;
    const addLogin = s.can_add_login && anyLogin
      ? h("button", { class: "btn mt-12", dataset: { act: "add-robinhood" }, onclick: () => openSignIn(null, "new") }, icon("plug"), "Connect another Robinhood login")
      : null;

    const statusCard = card("Connection", null, h("div", { class: "card-body" },
      h("div", { class: "flex", style: { marginBottom: "16px" } },
        h("span", { class: `kpi-icon ${connected ? "tone-green" : "tone-red"}` }, icon(connected ? "ok" : "plug")),
        h("div", null, h("div", { style: { fontWeight: 650, fontSize: "16px" } }, connected ? "Connected to Robinhood" : "Not connected"),
          h("div", { class: "small muted" }, s.login_problem || (both ? `${liveCount} connections are active. The accounts of all of them are in every account menu.`
            : connected ? "Orders can be placed." : "Connect to place orders.")))),
      kv([
        ["Trading account", s.logged_in ? (s.account ? h("span", { class: "mono" }, s.account) : h("span", { class: "muted" }, "found on first order")) : null],
        ["Account setting", s.logged_in ? (s.account_pinned ? "Chosen by you (Accounts tab or Settings)" : "Found automatically") : null],
        ["Saved tools", s.logged_in ? num(s.tools_saved) : null],
      ], true),
      h("div", { class: "rh-conns" }, agenticPanel, loginPanel),
      addLogin,
      loginPanel ? h("p", { class: "small muted mt-12" },
        h("b", null, "Two ways to connect. "), "You can use one, or both at the same time. Robinhood Agentic reaches the Agentic (bot) account; email and password reaches your ordinary accounts. ",
        `You can also connect more than one Robinhood login with email and password (up to ${s.max_logins || 5}). `,
        "Every account of every connection appears in the account menus, and each order goes through the connection its account belongs to.") : null,
      loginBox, signBox));

    put(clear(body), statusCard);
    if (s.signin && ["working", "approve", "code"].includes(s.signin.state)) openSignIn(s.signin);
    else if (s.login && (s.login.state === "waiting" || s.login.state === "starting")) { renderLoginBox(s.login); pollLogin(); }
    else if (s.login && s.login.state === "error") renderLoginBox(s.login);
  }

  // The Accounts tab: every account of the Robinhood login, with a switch for each one.
  // Switched off = ProfitBridge leaves it out everywhere (account pickers, Trade page, the
  // data tabs). The account itself stays connected at Robinhood; nothing is disconnected.
  async function showAccounts(body, refresh) {
    put(clear(body), loadingBox("Loading your accounts from Robinhood…"));
    let menu;
    try { menu = await api(`/api/robinhood/accounts${refresh ? "?refresh=true" : ""}`); }
    catch (e) {
      put(clear(body), errorBox(e), e.data && e.data.login_required ? h("a", { class: "btn primary", href: "/robinhood", onclick: () => { state.rhTab = "connection"; } }, "Go to connection") : null);
      return;
    }
    if (state.rhTab !== "accounts") return;
    const typeText = (a) => (a.nickname || (a.type ? String(a.type).replace(/_/g, " ") : "account"));
    const countLine = h("div", { class: "small muted" });
    const paintCount = () => {
      const shown = menu.accounts.filter((a) => a.shown).length;
      countLine.textContent = `${shown} of ${menu.accounts.length} account${menu.accounts.length === 1 ? "" : "s"} shown in ProfitBridge`;
    };

    async function save(input) {
      const shown = menu.accounts.filter((a) => a.shown).map((a) => a.account_number);
      try {
        menu = await api("/api/robinhood/accounts", { method: "POST", body: { shown } });
        if (getViewAccount() && !shown.includes(getViewAccount())) setViewAccount("");   // the hidden one was being viewed
        toast("Saved");
        paintCount();
      } catch (ex) { toast(ex.message, "error"); if (input) showAccounts(body); }
    }

    async function trade(a) {
      const ok = await confirmModal({ title: `Trade with ${acctShort(a.account_number)}?`,
        text: `From now on orders you place by hand (the Trade page, the order tester) go to your ${typeText(a)} account ${acctShort(a.account_number)}, and the dashboard shows that account. Your ticker subscriptions are not moved: each keeps trading in the account chosen for it on the Auto trading page.`,
        confirmLabel: "Use this account" });
      if (!ok) return;
      try {
        await api("/api/robinhood/accounts/trading", { method: "POST", body: { account: a.account_number } });
        setViewAccount("");
        toast(`Orders now go to ${acctShort(a.account_number)}`);
        updateStatus();
        showAccounts(body);
      } catch (ex) { toast(ex.message, "error", 7000); }
    }

    const rows = menu.accounts.map((a) => {
      const sw = switchInput(a.shown, (on, input) => { a.shown = on; save(input); }, `Show account ending ${String(a.account_number).slice(-4)}`);
      const usedBy = a.subscriptions || [];
      if (a.trading) { sw.querySelector("input").disabled = true; sw.title = "The trading account is always shown"; }
      else if (usedBy.length) { sw.querySelector("input").disabled = true; sw.title = "Auto trading uses this account"; }
      return h("div", { class: "acct-row" },
        sw,
        h("div", { class: "grow" },
          h("div", { class: "acct-name" }, h("span", { class: "mono" }, `${acctShort(a.account_number)}`), " ", typeText(a),
            a.trading ? h("span", { class: "badge tone-green" }, "Trading account") : null,
            a.connection_label && menu.method === "both" ? h("span", { class: "badge tone-gray" }, `via ${a.connection_label}`) : null,
            a.agent_account && menu.method !== "both" ? h("span", { class: "badge tone-gray" }, "Agentic account") : null),
          h("div", { class: "small muted" }, a.trading ? "Manual orders go here, and the dashboard shows it. Always shown."
            : usedBy.length ? "Always shown while a subscription trades here."
            : a.tradable ? "Can be chosen for a ticker subscription on the Auto trading page."
            : "View only. Robinhood lets the agent trade the Agentic account only; connect with email and password to trade this one."),
          usedBy.length ? h("div", { class: "small" }, "Auto trading: ", h("b", null, usedBy.join(", "))) : null),
        !a.trading && a.tradable && menu.can_choose_trading
          ? h("button", { class: "btn sm", onclick: () => trade(a) }, "Trade with this account") : null);
    });
    paintCount();

    put(clear(body), card("Accounts", "Switch on the accounts you want to work with",
      h("div", { class: "card-body" },
        h("p", { class: "small muted", style: { marginTop: "0" } },
          "Every account of your Robinhood login is listed here. An account that is switched off stays connected at Robinhood, but ProfitBridge leaves it out: it is not in any account menu, on the Trade page or in the tabs of this page."),
        h("div", { class: "acct-list" }, rows),
        h("div", { class: "flex wrap mt-16", style: { justifyContent: "space-between" } }, countLine,
          h("button", { class: "btn sm", onclick: () => showAccounts(body, true) }, icon("refresh"), "Read again from Robinhood")))));
  }

  async function showData(body, kind, label, tabKey = "rhTab") {
    put(clear(body), loadingBox(`Loading ${label.toLowerCase()} from ${brokerName()}…`));
    const perAccount = kind !== "accounts";
    let r, acc;
    try {
      const calls = [api(`/api/robinhood/data/${kind}?account=${encodeURIComponent(perAccount ? getViewAccount() : "")}`)];
      if (perAccount) calls.push(api("/api/trade/accounts"));
      [r, acc] = await Promise.all(calls);
    } catch (e) {
      if (e.status === 400 && getViewAccount()) { setViewAccount(""); return showData(body, kind, label); }
      put(clear(body), errorBox(e), e.data && e.data.login_required ? h("a", { class: "btn primary", href: `/${brokerPageId()}`, onclick: () => { state[tabKey] = "connection"; } }, "Go to connection") : null);
      return;
    }
    if (state[tabKey] !== kind) return;
    const raw = h("details", { class: "mt-16" }, h("summary", { class: "small muted" }, "Show raw answer"), h("div", { class: "mt-8" }, jsonView(r.content && r.content.length === 1 ? r.content[0] : r.content)));
    const value = r.structured || (r.content && r.content.length === 1 ? r.content[0] : r.content);
    const content = r.is_error
      ? h("div", { class: "banner red" }, icon("x"), h("div", { class: "grow" }, h("b", null, `${brokerName()} returned an error`), h("div", { class: "text" }, typeof value === "string" ? value : JSON.stringify(value))))
      : renderAny(value, 0);
    const picker = perAccount && acc && acc.accounts.length > 1 ? h("div", { class: "flex wrap", style: { marginBottom: "14px" } }, h("span", { class: "label" }, "Account"),
      accountSelect(acc.accounts, r.account || acc.trading_account, (v) => { setViewAccount(v === acc.trading_account ? "" : v); showData(body, kind, label, tabKey); })) : null;
    put(clear(body), picker, card(label, `${r.tool}${r.account ? `, account ${r.account}` : ""}, fetched ${fmtTime(r.fetched_at)}`,
      h("div", { class: "card-body" }, content, raw)));
  }

  // generic renderer for Robinhood answers
  const PREFERRED_COLS = ["symbol", "chain_symbol", "name", "account_number", "type", "side", "state", "status", "quantity", "shares",
    "average_buy_price", "average_price", "price", "limit_price", "last_trade_price", "market_value", "equity", "buying_power",
    "cash", "total_value", "direction", "option_level", "agentic_allowed", "created_at", "updated_at", "expiration_date", "strike_price"];

  function isPlain(v) { return v === null || ["string", "number", "boolean"].includes(typeof v); }
  function humanKey(k) { return String(k).replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()); }
  function fmtValue(k, v) {
    if (v === null || v === undefined || v === "") return h("span", { class: "muted" }, "—");
    if (typeof v === "boolean") return v ? "Yes" : "No";
    if (/(_at|date|time)$/.test(k) && typeof v === "string" && /^\d{4}-\d{2}-\d{2}/.test(v)) {
      const d = new Date(v);
      if (!Number.isNaN(d.getTime())) return fmtFull(d.getTime() / 1000);
    }
    if (typeof v === "number" || (typeof v === "string" && /^-?\d+(\.\d+)?$/.test(v))) return num(v);
    if (k === "side") return sideCell(String(v));
    return String(v);
  }

  function renderAny(value, depth) {
    if (value === null || value === undefined) return emptyState("Nothing returned");
    if (isPlain(value)) return h("div", { class: "text" }, String(value));
    if (Array.isArray(value)) {
      if (!value.length) return emptyState("Nothing here", `${brokerName()} returned an empty list.`);
      if (value.every((x) => x && typeof x === "object" && !Array.isArray(x))) return objectTable(value);
      return h("ul", { class: "steps" }, value.map((x) => h("li", null, isPlain(x) ? String(x) : JSON.stringify(x))));
    }
    const plain = Object.entries(value).filter(([k, v]) => isPlain(v) && !(["next", "previous", "cursor"].includes(k) && (v === null || v === "")));
    const nested = Object.entries(value).filter(([, v]) => !isPlain(v));
    const parts = [];
    if (plain.length) parts.push(kv(plain.map(([k, v]) => [humanKey(k), fmtValue(k, v)]), true));
    for (const [k, v] of nested) {
      if (depth >= 3) { parts.push(h("div", { class: "mt-16" }, h("div", { class: "label" }, humanKey(k)), jsonView(v))); continue; }
      parts.push(h("div", { class: "mt-16" }, h("h4", { class: "label", style: { marginBottom: "8px" } }, humanKey(k)), renderAny(v, depth + 1)));
    }
    return parts.length ? h("div", null, parts) : emptyState("Nothing returned");
  }

  function objectTable(rows) {
    const keys = [];
    for (const r of rows) for (const [k, v] of Object.entries(r)) if (isPlain(v) && !keys.includes(k)) keys.push(k);
    const ordered = [...PREFERRED_COLS.filter((k) => keys.includes(k)), ...keys.filter((k) => !PREFERRED_COLS.includes(k) && !/(^id$|_id$|url$|uuid)/.test(k))].slice(0, 9);
    const cols = ordered.length ? ordered : keys.slice(0, 8);
    return h("div", null,
      h("div", { class: "inner-table" }, dataTable({
        compact: true,
        rows,
        onRow: (r) => openDrawer("Details", null, () => [renderAny(r, 1), h("div", { class: "drawer-section" }, h("h4", null, "Raw"), jsonView(r))]),
        columns: cols.map((k) => ({ label: humanKey(k), render: (r) => fmtValue(k, r[k]) })),
      })),
      h("div", { class: "small muted mt-8" }, `${rows.length} item${rows.length === 1 ? "" : "s"} · click a row for all fields`));
  }

  // ---------------------------------------------------------------- Groww (India)
  RENDER.groww = async (root, top) => {
    const tabs = [
      ["connection", "Connection"],
      ["accounts", "Account"],
      ["portfolio", "Balance and margin"],
      ["positions", "Holdings"],
      ["equity_orders", "Orders"],
    ];
    const tabBar = h("div", { class: "tabs", role: "tablist" });
    const body = h("div");
    top.appendChild(h("button", { class: "btn sm", onclick: () => show(state.gwTab) }, icon("refresh"), "Refresh"));

    function show(id) {
      if (!tabs.some((t) => t[0] === id)) id = "connection";
      state.gwTab = id;
      for (const b of tabBar.children) b.classList.toggle("active", b.dataset.tab === id);
      stopTimers();
      addTimer(pulseTick, 2000);
      if (id === "connection") return showGrowwConnection(body);
      return showData(body, id, tabs.find((t) => t[0] === id)[1], "gwTab");
    }
    for (const [id, label] of tabs) tabBar.appendChild(h("button", { dataset: { tab: id }, onclick: () => show(id) }, label));
    put(clear(root),
      h("div", { class: "page-head" }, h("div", null, h("p", null,
        "Your Groww accounts and their live data (read-only). Shares are bought and sold on NSE or BSE, whichever the share is listed on."))),
      tabBar, body);
    await show(state.gwTab);
  };

  // The Connection tab of the Groww page: every connected Groww account with its own buttons,
  // and a way to connect one more.
  async function showGrowwConnection(body) {
    clear(body).appendChild(loadingBox());
    let s;
    try { s = await api("/api/groww/status"); } catch (e) { clear(body).appendChild(errorBox(e)); return; }
    const list = s.accounts || [];
    const connected = s.connected && !s.login_problem;
    const formBox = h("div");
    const done = (text) => () => { state.session.broker_connected = true; state.session.groww_connected = true; toast(text); updateStatus(); showGrowwConnection(body); };
    const keysLink = () => h("a", { href: "https://groww.in/trade-api/api-keys", target: "_blank", rel: "noopener noreferrer" }, "groww.in/trade-api/api-keys");

    function openForm(title, about, opts, text) {
      put(clear(formBox), h("div", { class: "result-card mt-16", dataset: { form: opts.slot || "" } },
        h("div", null, h("b", null, title), h("div", { class: "small muted" }, about)),
        growwForm(done(text), opts),
        h("div", null, h("button", { class: "btn ghost sm", onclick: () => clear(formBox) }, "Close"))));
      formBox.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }

    const change = async (payload, text) => {
      try { await api("/api/groww/account", { method: "POST", body: payload }); toast(text); updateStatus(); showGrowwConnection(body); }
      catch (ex) { toast(ex.message, "error", 8000); }
    };

    // One panel per connected Groww account.
    const panel = (c) => {
      const tone = c.problem ? "tone-amber" : "tone-green";
      const name = h("input", { class: "input", value: c.label, maxlength: "40", "aria-label": "Account name", style: { maxWidth: "220px" } });
      const renameRow = h("div", { class: "btn-row mt-8", style: { display: "none" } }, name,
        h("button", { class: "btn sm", onclick: () => change({ which: c.which, label: name.value.trim() }, "Name saved") }, "Save name"));
      return h("div", { class: "rh-conn on", dataset: { conn: c.which } },
        h("div", { class: "rh-conn-head" },
          h("div", null, h("b", null, c.label), c.trading && list.length > 1 ? h("span", { class: "badge tone-indigo", style: { marginLeft: "8px" } }, "Trading account") : null),
          h("span", { class: `badge ${tone}` }, c.problem ? "Needs attention" : "Connected")),
        h("p", { class: "small muted" }, c.problem || (c.mode === "totp" ? "API key + TOTP: renews by itself, nothing expires."
          : c.mode === "token" ? "A pasted access token: paste a new one each day after 6:00 AM India time."
          : "API key + secret: approve the key once a day on Groww.")),
        kv([
          [c.mode === "token" ? "Access token" : "API key", c.api_key_masked ? h("span", { class: "mono" }, c.api_key_masked) : null],
          ["Valid for", c.logged_in ? duration(c.token_expires_in) : "not fetched yet"],
          ["Last renewed", c.last_refresh_at ? `${fmtFull(c.last_refresh_at)} (${rel(c.last_refresh_at)})` : null],
          ["Connected", c.logged_in_at ? fmtFull(c.logged_in_at) : null],
        ], true),
        renameRow,
        h("div", { class: "btn-row mt-12" },
          !c.trading && list.length > 1 ? h("button", { class: "btn sm primary", dataset: { act: "trade-with" }, onclick: async () => {
            const ok = await confirmModal({ title: `Trade with ${c.label}?`,
              text: `From now on orders you place by hand go to ${c.label}, and the dashboard shows that account. Subscriptions keep trading in the account they were set up with.`,
              confirmLabel: "Use this account" });
            if (ok) change({ which: c.which, trading: true }, `Orders now go to ${c.label}`);
          } }, icon("check"), "Use for trading") : null,
          c.renewable === false ? null : h("button", { class: "btn sm", onclick: async (e) => {
            const b = e.currentTarget;
            b.disabled = true;
            put(clear(b), h("span", { class: "spinner" }), "Renewing…");
            try { await api("/api/groww/refresh", { method: "POST", body: { which: c.which } }); toast("New access token from Groww"); showGrowwConnection(body); updateStatus(); }
            catch (ex) { toast(ex.message, "error", 9000); b.disabled = false; put(clear(b), icon("refresh"), "Renew token"); }
          } }, icon("refresh"), "Renew token"),
          h("button", { class: "btn sm", onclick: () => openForm(`A new key for ${c.label}`,
            "The current key keeps working until the new one has been checked.", { slot: c.which }, "Groww is connected") }, icon("key"), c.mode === "token" ? "Paste a new token" : "Use another key"),
          h("button", { class: "btn sm", onclick: () => { const open = renameRow.style.display === "none"; renameRow.style.display = open ? "" : "none"; if (open) { name.focus(); name.select(); } } }, "Rename"),
          h("button", { class: "btn sm ghost", style: { color: "var(--red)" }, onclick: async () => {
            const ok = await confirmModal({ title: `Disconnect ${c.label}?`,
              text: "The saved key of this Groww account is deleted here." + (list.length > 1 ? " Your other Groww accounts stay connected."
                : " Your subscriptions stay, but no orders can be placed until you connect again."),
              confirmLabel: "Disconnect", danger: true, typeToConfirm: "DISCONNECT" });
            if (!ok) return;
            try {
              const st = await api("/api/groww/disconnect", { method: "POST", body: { confirm: "DISCONNECT", which: c.which } });
              state.session.groww_connected = !!st.connected;
              state.session.broker_connected = !!st.connected;
              if (!st.connected) { try { sessionStorage.setItem("tb-skip-connect", "1"); } catch (e2) { /* fine */ } }
              toast("Disconnected"); updateStatus(); showGrowwConnection(body);
            } catch (ex) { toast(ex.message, "error", 9000); }
          } }, icon("logout"), "Disconnect")));
    };

    const anyToken = list.some((c) => c.mode === "token");
    const anyApproval = list.some((c) => c.mode === "approval");
    const statusCard = card("Connection", null, h("div", { class: "card-body" },
      h("div", { class: "flex", style: { marginBottom: "16px" } },
        h("span", { class: `kpi-icon ${connected ? "tone-green" : "tone-red"}` }, icon(connected ? "ok" : "plug")),
        h("div", null, h("div", { style: { fontWeight: 650, fontSize: "16px" } }, connected ? "Connected to Groww" : "Not connected"),
          h("div", { class: "small muted" }, s.login_problem || (list.length > 1
            ? `${list.length} Groww accounts are connected. Each subscription says which one it trades in.`
            : connected ? "Orders can be placed." : "Add your API key to place orders.")))),
      list.length ? h("div", { class: "rh-conns" }, list.map(panel)) : null,
      list.length && s.can_add ? h("button", { class: "btn mt-12", dataset: { act: "add-groww" }, onclick: () => openForm("Connect another Groww account",
        "Use the key or token of the other Groww account. It is added next to the ones you already have; nothing that is connected changes.",
        { slot: "new", withName: true }, "The Groww account is connected") }, icon("plug"), "Connect another Groww account") : null,
      list.length && !s.can_add ? h("p", { class: "small muted mt-12" }, `You have connected ${s.max_accounts} Groww accounts, which is the most ProfitBridge keeps. Disconnect one to add another.`) : null,
      formBox,
      anyToken ? h("div", { class: "banner amber mt-12" }, icon("info"), h("div", { class: "grow text" },
          "A pasted access token stops working every day at 6:00 AM India time. When orders start failing with "
          + "“your access token has expired”, make a new one at ", keysLink(),
          " and press “Paste a new token”. The TOTP flow never expires."))
        : anyApproval ? h("div", { class: "banner amber mt-12" }, icon("info"), h("div", { class: "grow text" },
          "With the key + secret flow Groww needs the key approved once a day. If orders stop with “refused the API key”, approve it at ", keysLink(),
          " and press Renew token. The TOTP flow has no daily step."))
        : null,
      list.length ? null : growwForm(done("Groww is connected"), { withName: true })));

    const notes = card("What works with Groww", null, h("div", { class: "card-body" },
      h("ul", { class: "steps" },
        h("li", null, h("b", null, "Several Groww accounts"), ` — connect up to ${s.max_accounts || 5}. Choose the account for each subscription on the Auto trading page.`),
        h("li", null, h("b", null, "Stocks on NSE and BSE"), " — nothing to choose: a share is bought on NSE when it is listed there, otherwise on BSE. Market, limit, stop-loss and stop-loss-market orders."),
        h("li", null, h("b", null, "Delivery orders"), " — shares are bought to hold (CNC), which is what a signal that sells days later needs."),
        h("li", null, h("b", null, "Whole shares only"), " — India has no fractional shares, so every quantity is rounded down."),
        h("li", null, h("b", null, "Market hours 9:15 – 15:30 IST"), " — there are no extended hours, so signals outside those hours are skipped and recorded."),
        h("li", null, h("b", null, "Closed trades and profit"), " — worked out by ProfitBridge from your own filled orders, because Groww has no realized-profit list."),
        h("li", null, h("b", null, "Options (FNO)"), " — not supported yet."))));

    put(clear(body), statusCard, h("div", { class: "section-gap" }, notes));
  }

  // ---------------------------------------------------------------- accounts (shared by Trade and Robinhood pages)
  // "…1234" for a Robinhood account; "Groww", "Groww 2" for a Groww one (it has no number)
  function isGrowwAccount(number) { return /^GROWW\d*$/i.test(String(number || "")); }
  function acctShort(number) {
    const text = String(number || "");
    if (isGrowwAccount(text)) return text.length > 5 ? `Groww ${text.slice(5)}` : "Groww";
    return `…${text.slice(-4)}`;
  }
  function getViewAccount() {
    if (state.viewAccount === undefined) {
      try { state.viewAccount = localStorage.getItem("tb-account") || ""; } catch (e) { state.viewAccount = ""; }
    }
    return state.viewAccount;
  }
  function setViewAccount(value) {
    state.viewAccount = value || "";
    try { localStorage.setItem("tb-account", state.viewAccount); } catch (e) { /* ignore */ }
  }
  function accountLabel(a) {
    if (isGrowwAccount(a.account_number)) return a.nickname || acctShort(a.account_number);
    const name = a.nickname || (a.type ? String(a.type).replace(/_/g, " ") : "account");
    return `${acctShort(a.account_number)}  ${name}  ${a.agent_account ? "(Agentic account)" : a.tradable ? "" : "(view only)"}`.trim();
  }
  function accountSelect(accounts, current, onChange) {
    const sel = selectInput(accounts.map((a) => [a.account_number, accountLabel(a)]), current, onChange, { "aria-label": "Account", style: { minWidth: "270px", width: "auto" } });
    return sel;
  }

  // ---------------------------------------------------------------- US market sessions (Robinhood)
  // Robinhood, all times New York (ET):
  //   regular 9:30-16:00 · pre-market 7:00-9:30 · after-hours 16:00-20:00 (extended_hours)
  //   24 Hour Market (all_day_hours): 20:00 the evening before a trading day until 7:00
  //   half days: regular until 13:00, after-hours until 17:00
  // Holidays and half days: NYSE calendar published by ICE for 2026-2028.
  const NYSE_HOLIDAYS = new Set([
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
    "2028-01-17", "2028-02-21", "2028-04-14", "2028-05-29", "2028-06-19", "2028-07-04", "2028-09-04", "2028-11-23", "2028-12-25",
  ]);
  const NYSE_HALF_DAYS = new Set(["2026-11-27", "2026-12-24", "2027-11-26", "2028-07-03", "2028-11-24"]);
  const ET_FORMAT = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
  const SESSION_INFO = {
    regular_hours: { label: "Regular hours", short: "Regular", limitOnly: false },
    extended_hours: { label: "Extended hours", short: "Extended", limitOnly: true },
    all_day_hours: { label: "24 hour market", short: "24 hour", limitOnly: true },
    closed: { label: "Market closed", short: "Closed", limitOnly: false },
  };

  function etNow(now) {
    const parts = {};
    for (const p of ET_FORMAT.formatToParts(now)) parts[p.type] = p.value;
    const y = Number(parts.year), m = Number(parts.month), d = Number(parts.day), hh = Number(parts.hour) % 24, mm = Number(parts.minute);
    // milliseconds to add to an ET wall-clock time (read as UTC) to get the real instant
    const offset = now.getTime() - Date.UTC(y, m - 1, d, hh, mm, Number(parts.second));
    return { day: `${y}-${pad(m)}-${pad(d)}`, minutes: hh * 60 + mm, offset };
  }
  function shiftDay(iso, n) {
    const [y, m, d] = iso.split("-").map(Number);
    const t = new Date(Date.UTC(y, m - 1, d + n));
    return `${t.getUTCFullYear()}-${pad(t.getUTCMonth() + 1)}-${pad(t.getUTCDate())}`;
  }
  function isTradingDay(iso) {
    const [y, m, d] = iso.split("-").map(Number);
    const wd = new Date(Date.UTC(y, m - 1, d)).getUTCDay();
    return wd !== 0 && wd !== 6 && !NYSE_HOLIDAYS.has(iso);
  }
  function etInstant(iso, minutes, offset) {
    const [y, m, d] = iso.split("-").map(Number);
    return new Date(Date.UTC(y, m - 1, d, Math.floor(minutes / 60), minutes % 60) + offset);
  }
  function etClock(minutes) {
    const h24 = Math.floor(minutes / 60) % 24, mm = minutes % 60;
    return `${h24 % 12 || 12}:${pad(mm)} ${h24 < 12 ? "AM" : "PM"}`;
  }
  function dayName(iso, today) {
    if (iso === today) return "today";
    if (iso === shiftDay(today, 1)) return "tomorrow";
    const [y, m, d] = iso.split("-").map(Number);
    return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
  }

  // ---------------------------------------------------------------- India market hours (Groww)
  // NSE and BSE equity: 9:15 - 15:30 India time, Monday to Friday, no extended hours and no
  // daylight saving. Exchange holidays are kept on the server (Tickers page), not here, so a
  // holiday simply shows as "open" until the server skips the signal.
  const IST_FORMAT = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit",
    day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
  const IN_OPEN = 9 * 60 + 15, IN_CLOSE = 15 * 60 + 30;

  function istNow(now) {
    const parts = {};
    for (const p of IST_FORMAT.formatToParts(now)) parts[p.type] = p.value;
    const y = Number(parts.year), m = Number(parts.month), d = Number(parts.day);
    const hh = Number(parts.hour) % 24, mm = Number(parts.minute);
    const offset = now.getTime() - Date.UTC(y, m - 1, d, hh, mm, Number(parts.second));
    return { day: `${y}-${pad(m)}-${pad(d)}`, minutes: hh * 60 + mm, offset };
  }

  function indiaSession(now = new Date()) {
    const { day, minutes, offset } = istNow(now);
    const [y, m, d] = day.split("-").map(Number);
    const weekday = new Date(Date.UTC(y, m - 1, d)).getUTCDay();
    const tradingDay = weekday !== 0 && weekday !== 6;
    const at = (iso, min) => etInstant(iso, min, offset);
    const clock = (min) => `${Math.floor(min / 60)}:${pad(min % 60)}`;
    const local = (date) => date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    if (tradingDay && minutes >= IN_OPEN && minutes < IN_CLOSE) {
      const ends = at(day, IN_CLOSE);
      return { id: "regular_hours", part: "regular", ends, endsDay: day, endsMin: IN_CLOSE, knownCalendar: true,
        text: `Regular hours, open until ${clock(IN_CLOSE)} IST`, localText: `${local(ends)} your time` };
    }
    let nextDay = day;
    for (let i = 0; i < 10; i++) {
      const useToday = i === 0 && tradingDay && minutes < IN_OPEN;
      if (useToday) break;
      nextDay = shiftDay(nextDay, 1);
      const [ny, nm, nd] = nextDay.split("-").map(Number);
      const wd = new Date(Date.UTC(ny, nm - 1, nd)).getUTCDay();
      if (wd !== 0 && wd !== 6) break;
    }
    const next = at(nextDay, IN_OPEN);
    return { id: "closed", part: "closed", next, nextDay, nextMin: IN_OPEN, knownCalendar: true,
      text: `Market closed. NSE and BSE open ${dayName(nextDay, day)} at ${clock(IN_OPEN)} IST`,
      localText: `${next.toLocaleDateString([], { weekday: "short" })} ${local(next)} your time` };
  }

  // Which session is open right now for this person's market.
  function marketSession(now = new Date()) {
    return state.market === "IN" ? indiaSession(now) : usMarketSession(now);
  }

  // Which Robinhood session is open right now, until when, and (when closed) when the next one starts.
  function usMarketSession(now = new Date()) {
    const { day, minutes, offset } = etNow(now);
    const at = (iso, min, id, part) => ({ id, part, endsDay: iso, endsMin: min, ends: etInstant(iso, min, offset) });
    let s = null;
    if (isTradingDay(day)) {
      const half = NYSE_HALF_DAYS.has(day);
      const close = half ? 13 * 60 : 16 * 60, afterEnd = half ? 17 * 60 : 20 * 60;
      if (minutes < 7 * 60) s = at(day, 7 * 60, "all_day_hours", "overnight");
      else if (minutes < 9 * 60 + 30) s = at(day, 9 * 60 + 30, "extended_hours", "pre-market");
      else if (minutes < close) s = at(day, close, "regular_hours", half ? "half day" : "regular");
      else if (minutes < afterEnd) s = at(day, afterEnd, "extended_hours", "after-hours");
    }
    if (!s && minutes >= 20 * 60 && isTradingDay(shiftDay(day, 1))) s = at(shiftDay(day, 1), 7 * 60, "all_day_hours", "overnight");
    if (!s) {
      // closed: the next session is the 24 hour market at 8 PM the evening before the next trading day
      let d = day;
      for (let i = 0; i < 15; i++, d = shiftDay(d, 1)) {
        if (isTradingDay(shiftDay(d, 1)) && (d !== day || minutes < 20 * 60)) break;
      }
      s = { id: "closed", part: "closed", nextDay: d, nextMin: 20 * 60, next: etInstant(d, 20 * 60, offset) };
    }
    const local = (date) => date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    if (s.id === "closed") {
      s.text = `Market closed. The 24 hour market opens ${dayName(s.nextDay, day)} at 8:00 PM ET`;
      s.localText = `${s.next.toLocaleDateString([], { weekday: "short" })} ${local(s.next)} your time`;
    } else {
      const name = s.part === "overnight" ? "24 hour market (overnight)" : s.part === "pre-market" ? "Pre-market (extended hours)"
        : s.part === "after-hours" ? "After-hours (extended hours)" : s.part === "half day" ? "Regular hours (half day)" : "Regular hours";
      s.text = `${name}, open until ${etClock(s.endsMin)} ET${s.endsDay !== day ? ` ${dayName(s.endsDay, day)}` : ""}`;
      s.localText = `${local(s.ends)} your time`;
    }
    s.knownCalendar = Number(day.slice(0, 4)) <= 2028;
    return s;
  }

  // Price that should fill at once: the ask for a buy, the bid for a sell (a "marketable limit").
  function marketablePrice(side, quote) {
    if (!quote) return null;
    const pick = side === "buy" ? quote.ask : quote.bid;
    const fallback = quote.last_extended !== undefined ? quote.last_extended : quote.last;
    const price = pick !== undefined ? pick : fallback;
    if (!(price > 0)) return null;
    const step = price >= 1 ? 100 : 10000;           // whole cents from $1, sub-penny below
    const rounded = side === "buy" ? Math.ceil(price * step - 1e-9) / step : Math.floor(price * step + 1e-9) / step;
    return { price: rounded, from: pick !== undefined ? (side === "buy" ? "ask" : "bid") : "last price" };
  }
  const priceText = (p) => (p >= 1 ? p.toFixed(2) : String(Number(p.toFixed(4))));

  // ---------------------------------------------------------------- Trade (manual desk)
  const ticket = {
    asset: "stock", symbol: "", side: "buy", qty: "1", order_type: "market", limit_price: "", stop_price: "",
    time_in_force: "", market_hours: "", expiration: "", strike: "", option_type: "call", position_effect: "",
    option_id: "", contract: "",
    session_auto: true,   // session follows the clock until the person picks one
    type_auto: false,     // order type was switched to limit by the session
    limit_auto: false,    // limit price follows the bid / ask until the person types one
  };
  // Dollars for Robinhood, rupees for Groww. The symbol comes from the API with every answer.
  const money = (v) => (v === null || v === undefined || v === "" || !Number.isFinite(Number(v)) ? "—"
    : `${state.currencySymbol}${Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
  // Round amounts (a minimum, a limit) read better without the cents.
  const moneyRound = (v) => (v === null || v === undefined || v === "" || !Number.isFinite(Number(v)) ? "—"
    : `${state.currencySymbol}${Number(v).toLocaleString(undefined, { maximumFractionDigits: 0 })}`);

  RENDER.trade = async (root, top) => {
    const f = ticket;
    const summaryBox = h("div", { class: "stat-grid" });
    const accountBox = h("div", { class: "flex wrap" });
    const noticeBox = h("div");
    const positionsBox = h("div", null, loadingBox(`Loading your account from ${brokerName()}…`));
    const formBox = h("div");
    const quoteBox = h("div", { class: "small muted", style: { minHeight: "18px" } });
    const resultBox = h("div");
    let snap = null;
    const refreshBtn = h("button", { class: "btn sm", onclick: () => loadSnapshot(true) }, icon("refresh"), "Refresh");
    put(top, refreshBtn);

    // ---------- account, positions, open orders
    async function loadSnapshot(manual) {
      refreshBtn.disabled = true;
      try {
        try {
          snap = await api(`/api/trade/snapshot?account=${encodeURIComponent(getViewAccount())}`);
        } catch (e) {
          if (e.status !== 400 || !getViewAccount()) throw e;
          setViewAccount("");  // saved account no longer exists
          snap = await api("/api/trade/snapshot");
        }
        drawSnapshot();
        if (manual) toast("Account updated", "success", 1400);
      } catch (e) {
        put(clear(positionsBox), errorBox(e),
          e.data && e.data.login_required ? h("a", { class: "btn primary", href: `/${brokerPageId()}` }, icon("plug"), `Connect ${brokerName()}`) : null);
      }
      refreshBtn.disabled = false;
    }

    function sectionError(section, what) {
      return section && section.error
        ? h("div", { class: "banner amber", style: { margin: "0 20px 14px" } }, icon("alert"), h("div", { class: "grow text" }, `Could not load ${what}: ${section.error}`))
        : null;
    }

    function drawSnapshot() {
      const p = snap.portfolio.items || {};
      const tile = (label, value) => h("div", { class: "stat-tile" }, h("span", null, label), h("b", null, value));
      const tradable = snap.tradable;
      const current = (snap.accounts || []).find((a) => a.account_number === snap.account) || {};
      put(clear(accountBox), h("span", { class: "label" }, "Account"),
        accountSelect(snap.accounts || [], snap.account, (v) => { setViewAccount(v === snap.trading_account ? "" : v); put(clear(positionsBox), loadingBox("Loading account…")); loadSnapshot(false); }),
        h("span", { class: `badge ${tradable ? "tone-green" : "tone-gray"}` }, tradable ? "Trading account" : "View only"));
      put(clear(noticeBox), tradable ? null : h("div", { class: "banner blue" }, icon("info"),
        h("div", { class: "grow text" }, h("b", null, `You are viewing account ${acctShort(snap.account)}. `),
          `Robinhood lets the agent trade only account ${acctShort(snap.trading_account)}, so orders from this page always go there. To trade with this account's money, move it to ${acctShort(snap.trading_account)} in the Robinhood app (Transfers).`),
        h("button", { class: "btn sm", onclick: () => { setViewAccount(""); loadSnapshot(false); } }, "Show trading account")));
      put(clear(summaryBox),
        tile(tradable ? "Trading account" : "Viewing account", `${acctShort(snap.account)}${current.type ? `, ${String(current.type).replace(/_/g, " ")}` : ""}`),
        state.hasOptions ? tile("Options level", current.option_level ? String(current.option_level).replace(/option_level_/, "Level ") : "Not enabled") : null,
        tile("Buying power", money(p.buying_power)),
        tile("Account value", money(p.total_value)),
        tile("Cash", money(p.cash)),
        tile("Open orders", num((snap.open_orders.items || []).length)));

      const stocks = card("Stock positions", `Updated ${fmtTime(snap.fetched_at)}`, h("div", { class: "card-body flush" },
        sectionError(snap.positions, "stock positions"),
        dataTable({
          rows: snap.positions.items,
          empty: emptyState("No stock positions", "Shares you hold in this account appear here.", "orders"),
          columns: [
            { label: "Symbol", render: (r) => h("span", { class: "strong" }, r.symbol) },
            { label: "Shares", cls: "num", render: (r) => num(r.quantity) },
            { label: "Average cost", cls: "num", render: (r) => money(r.average_price) },
            { label: "Value", cls: "num", render: (r) => (r.market_value === null ? null : money(r.market_value)) },
            { label: "", cls: "right", render: (r) => !tradable ? h("span", { class: "muted small" }, "View only") : h("div", { class: "btn-row", style: { justifyContent: "flex-end" } },
              h("button", { class: "btn sm", onclick: () => prefill({ asset: "stock", symbol: r.symbol, side: "buy", qty: "1" }) }, "Buy more"),
              h("button", { class: "btn sm", onclick: () => prefill({ asset: "stock", symbol: r.symbol, side: "sell", qty: String(r.available) }) }, "Close")) },
          ],
        })));

      const options = card("Option positions", null, h("div", { class: "card-body flush" },
        sectionError(snap.option_positions, "option positions"),
        dataTable({
          rows: snap.option_positions.items,
          empty: emptyState("No option positions", "Open option contracts appear here.", "orders"),
          columns: [
            { label: "Contract", render: (r) => h("div", null, h("div", { class: "strong" }, contractName(r)),
              h("div", { class: "sub" }, r.position === "short" ? "Short" : "Long")) },
            { label: "Contracts", cls: "num", render: (r) => num(r.quantity) },
            { label: "Average price", cls: "num", render: (r) => money(r.average_price) },
            { label: "", cls: "right", render: (r) => !tradable ? h("span", { class: "muted small" }, "View only") : h("button", { class: "btn sm", onclick: () => prefill({
              asset: "option", symbol: r.symbol || "", option_id: r.option_id, contract: contractName(r),
              side: r.position === "short" ? "buy" : "sell", position_effect: "close", qty: String(Math.abs(r.quantity)), order_type: "limit",
            }) }, "Close") },
          ],
        })));

      const orders = card("Open orders", `Orders still working at ${brokerName()}`, h("div", { class: "card-body flush" },
        snap.open_orders.error ? h("div", { class: "banner amber", style: { margin: "0 20px 14px" } }, icon("alert"), h("div", { class: "grow text" }, snap.open_orders.error)) : null,
        dataTable({
          rows: snap.open_orders.items,
          empty: emptyState("No open orders", "Orders waiting to fill appear here.", "clock"),
          columns: [
            { label: "Order", render: (r) => h("div", null, h("div", { class: "strong" }, [sideCell(String(r.side || "").toLowerCase()), ` ${r.quantity === null ? "" : num(r.quantity)} ${r.symbol || ""}`]),
              h("div", { class: "sub" }, `${r.kind === "option" ? "Option" : "Stock"}, ${r.type || "order"}${r.price ? ` at ${money(r.price)}` : ""}`)) },
            { label: "State", render: (r) => h("span", { class: "badge tone-blue" }, String(r.state || "open").replace(/_/g, " ")) },
            { label: "", cls: "right", render: (r) => h("div", { class: "btn-row", style: { justifyContent: "flex-end" } },
              h("button", { class: "btn sm ghost", onclick: () => openDrawer("Order details", r.id, () => [jsonView(r.raw)]) }, "Details"),
              tradable ? h("button", { class: "btn sm", style: { color: "var(--red)" }, onclick: () => cancelOrder(r) }, "Cancel") : null) },
          ],
        })));
      put(clear(positionsBox), h("div", { class: "grid" }, stocks, state.hasOptions ? options : null, orders));
    }

    function contractName(r) {
      const parts = [r.symbol, r.expiration, r.strike === null || r.strike === undefined ? null : num(r.strike), r.option_type ? String(r.option_type).toUpperCase() : null];
      return parts.filter(Boolean).join(" ") || r.option_id;
    }

    async function cancelOrder(r) {
      const ok = await confirmModal({ title: "Cancel this order?", text: `${String(r.side || "").toUpperCase()} ${r.quantity === null ? "" : num(r.quantity)} ${r.symbol || ""}. ${brokerName()} may refuse if it has already filled.`, confirmLabel: "Cancel order", danger: true });
      if (!ok) return;
      try {
        const res = await api("/api/trade/cancel", { method: "POST", body: { kind: r.kind, order_id: r.id, confirm: "CANCEL" } });
        if (!res.is_error) toast(`Cancel sent to ${brokerName()}`);
        if (res.is_error) toast(`${brokerName()} refused the cancel: ${_plainContent(res) || "the order may already be filled"}`, "error", 8000);
      } catch (e) { toast(e.message, "error", 7000); }
      setTimeout(() => loadSnapshot(false), 1200);
    }

    function prefill(values) {
      Object.assign(f, { option_id: "", contract: "", position_effect: "", limit_price: "", stop_price: "", order_type: "market",
        session_auto: true, type_auto: false, limit_auto: false }, values);
      buildForm();
      formBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
      if (f.asset === "stock" && f.symbol) loadQuote(false);
      else clear(quoteBox);
    }

    // ---------- order ticket
    function payload() {
      const p = { asset: f.asset, symbol: f.symbol.trim().toUpperCase(), side: f.side, qty: f.qty, order_type: f.order_type };
      if (["limit", "stop_limit"].includes(f.order_type)) p.limit_price = f.limit_price;
      if (["stop_market", "stop_limit"].includes(f.order_type)) p.stop_price = f.stop_price;
      if (f.time_in_force) p.time_in_force = f.time_in_force;
      if (f.market_hours && f.asset === "stock") p.market_hours = f.market_hours;
      if (f.asset === "option") {
        if (f.option_id) p.option_id = f.option_id;
        else { p.expiration = f.expiration; p.strike = f.strike; p.option_type = f.option_type; }
        if (f.position_effect) p.position_effect = f.position_effect;
      }
      for (const k of Object.keys(p)) if (p[k] === "" || p[k] === undefined) delete p[k];
      return p;
    }

    function describe(p) {
      const what = p.asset === "option" ? (f.contract || `${p.symbol} ${p.expiration || ""} ${p.strike || ""} ${(p.option_type || "").toUpperCase()}`) : p.symbol;
      const price = p.limit_price ? ` at ${money(p.limit_price)}` : "";
      const session = p.market_hours === "extended_hours" ? ", extended hours" : p.market_hours === "all_day_hours" ? ", 24 hour market" : "";
      return `${p.side.toUpperCase()} ${p.qty} ${what}, ${p.order_type.replace("_", " ")}${price}${session}`;
    }

    // ---------- session and price that fills, picked from the clock and the live quote
    let sess = marketSession();
    let lastQuote = null, limitInput = null, limitHint = null;
    const limitOnly = () => f.asset === "stock" && (f.market_hours === "extended_hours" || f.market_hours === "all_day_hours");
    function applySession() {
      sess = marketSession();
      if (f.asset !== "stock") return;
      if (f.session_auto) f.market_hours = sess.id === "extended_hours" || sess.id === "all_day_hours" ? sess.id : "";
      if (limitOnly() && f.order_type !== "limit") {
        f.order_type = "limit"; f.type_auto = true; f.limit_auto = true;
      } else if (!limitOnly() && f.type_auto && f.order_type === "limit") {
        f.order_type = "market"; f.type_auto = false; f.limit_auto = false; f.limit_price = "";
      }
      if (f.order_type === "limit" && !f.limit_price) f.limit_auto = true;
      if (f.order_type === "limit" && f.limit_auto) fillLimit();
    }
    function fillLimit() {
      const symbol = f.symbol.trim().toUpperCase();
      if (!lastQuote || lastQuote.symbol !== symbol || f.asset !== "stock") return;
      const mp = marketablePrice(f.side, lastQuote);
      if (!mp) return;
      f.limit_price = priceText(mp.price);
      if (limitInput && document.activeElement !== limitInput) limitInput.value = f.limit_price;
      if (limitHint) limitHint.textContent = `From the ${mp.from}${mp.from === "last price" ? ` (no ${f.side === "buy" ? "ask" : "bid"} right now)` : ""}, so it should fill at once. Follows the price until you type your own.`;
    }

    let quoteTimer = null;
    async function loadQuote(quiet) {
      const symbol = f.symbol.trim().toUpperCase();
      if (!symbol || f.asset !== "stock") { clear(quoteBox); return; }
      if (!quiet || !lastQuote || lastQuote.symbol !== symbol) put(clear(quoteBox), h("span", { class: "spinner", style: { width: "12px", height: "12px" } }), " Getting quote…");
      try {
        const r = await api(`/api/trade/quote?symbol=${encodeURIComponent(symbol)}`);
        if (symbol !== f.symbol.trim().toUpperCase()) return;
        const q = { ...(r.quote || {}), symbol };
        if (q.last === undefined && q.bid === undefined && q.ask === undefined) { lastQuote = null; quoteBox.textContent = "No quote found for this symbol."; return; }
        lastQuote = q;
        const ext = q.last_extended !== undefined && sess.id !== "regular_hours" && q.last_extended !== q.last;
        put(clear(quoteBox), h("b", { style: { color: "var(--text)" } }, `${symbol} ${money(ext ? q.last_extended : q.last)}`),
          ext ? h("span", { "data-tip": `Last regular-hours price ${money(q.last)}` }, " after hours") : "",
          q.bid !== undefined ? `  Bid ${money(q.bid)}` : "  No bid", q.ask !== undefined ? `  Ask ${money(q.ask)}` : "  No ask");
        if (f.order_type === "limit" && f.limit_auto) fillLimit();
      } catch (e) { if (!quiet) quoteBox.textContent = e.message; }
    }

    const field = (label, control, hint, full) => h("div", { class: `field${full ? " full" : ""}` }, h("label", null, label), control, hint || null);
    const text = (key, attrs = {}) => h("input", { class: "input", value: f[key], ...attrs, oninput: (e) => { f[key] = e.target.value; } });
    const choose = (key, options, rerender) => selectInput(options, f[key], (v) => { f[key] = v; if (rerender) buildForm(); });
    function seg(key, options) {
      const wrap = h("div", { class: "segmented" });
      for (const [v, label] of options) wrap.appendChild(h("button", { type: "button", class: `${f[key] === v ? "active" : ""} ${v}`, onclick: () => { f[key] = v; if (key === "asset") { f.option_id = ""; f.contract = ""; } buildForm(); } }, label));
      return wrap;
    }

    function buildForm() {
      applySession();
      if (!state.hasOptions) f.asset = "stock";          // India (Groww): shares only
      const isOption = f.asset === "option";
      const needsLimit = ["limit", "stop_limit"].includes(f.order_type);
      const needsStop = ["stop_market", "stop_limit"].includes(f.order_type);
      const symbolInput = text("symbol", { placeholder: isGroww() ? "RELIANCE" : "AAPL", style: { textTransform: "uppercase" }, autocomplete: "off" });
      symbolInput.addEventListener("input", () => { clearTimeout(quoteTimer); if (f.limit_auto) f.limit_price = ""; quoteTimer = setTimeout(() => loadQuote(false), 600); });
      limitInput = text("limit_price", { type: "number", min: "0", step: "any", placeholder: "0.00" });
      limitInput.addEventListener("input", () => {
        f.limit_auto = !limitInput.value;
        if (limitHint) limitHint.textContent = limitInput.value ? "Your price. Clear the box to follow the bid / ask again." : "";
        if (!limitInput.value) fillLimit();
      });
      limitInput.addEventListener("blur", () => { if (f.limit_auto) fillLimit(); });
      limitHint = h("div", { class: "hint" });
      const typeSelect = selectInput([["market", "Market"], ["limit", "Limit"], ["stop_market", "Stop (market)"], ["stop_limit", "Stop limit"]], f.order_type, (v) => {
        f.order_type = v; f.type_auto = false;
        if ((v === "limit" || v === "stop_limit") && !f.limit_price) f.limit_auto = true;
        buildForm();
      });
      const sessionSelect = selectInput([["", "Regular hours"], ["extended_hours", "Extended hours (limit only)"], ["all_day_hours", "24 hour market (limit only)"]], f.market_hours, (v) => {
        f.market_hours = v; f.session_auto = false; buildForm();
      });
      const sessionHint = h("div", { class: "hint session-hint" },
        h("span", { class: `dot ${sess.id === "regular_hours" ? "green" : sess.id === "closed" ? "" : "amber"}` }),
        h("span", { "data-tip": `${sess.localText}${sess.knownCalendar ? "" : ". Holidays after 2028 are not in the calendar"}` },
          f.session_auto ? `Picked by the clock. ${sess.text}.` : `Set by you. Open now: ${SESSION_INFO[sess.id].label.toLowerCase()}. `),
        f.session_auto ? null : h("a", { href: "#", onclick: (e) => { e.preventDefault(); f.session_auto = true; buildForm(); } }, "Pick automatically"),
        sess.id === "closed" && !limitOnly() ? h("div", null, "A market order placed now waits for the next regular open.") : null);
      const picked = isOption && f.option_id;
      const grid = h("div", { class: "form-grid" },
        state.hasOptions ? field("Asset", seg("asset", [["stock", "Stock"], ["option", "Option"]])) : null,
        field("Side", seg("side", [["buy", "Buy"], ["sell", "Sell"]])),
        picked ? h("div", { class: "field full" }, h("label", null, "Contract"),
          h("div", { class: "copy-box" }, h("span", null, f.contract || f.option_id),
            h("button", { class: "btn sm ghost", onclick: () => { f.option_id = ""; f.contract = ""; buildForm(); } }, "Change"))) : null,
        !picked ? field(isOption ? "Underlying symbol" : "Symbol", symbolInput, isOption ? null : quoteBox, !isOption) : null,
        isOption && !picked ? field("Expiration date", text("expiration", { type: "date" })) : null,
        isOption && !picked ? field("Strike", text("strike", { type: "number", min: "0", step: "any", placeholder: "600" })) : null,
        isOption && !picked ? field("Call or put", seg("option_type", [["call", "Call"], ["put", "Put"]])) : null,
        field(isOption ? "Contracts" : "Shares", text("qty", { type: "number", min: "0", step: isOption ? "1" : "any" })),
        field("Order type", typeSelect, limitOnly() ? h("div", { class: "hint" }, "Only limit orders run outside regular hours.") : null),
        needsLimit ? field(isOption ? "Limit price per share" : "Limit price", limitInput, !isOption ? limitHint : null) : null,
        needsStop ? field("Stop price", text("stop_price", { type: "number", min: "0", step: "any", placeholder: "0.00" })) : null,
        field("Time in force", choose("time_in_force", [["", "Good for day"], ["gtc", "Good till cancelled"]])),
        !isOption ? field("Session", sessionSelect, sessionHint) : null,
        isOption ? field("Position", choose("position_effect", [["", "Automatic (buy opens, sell closes)"], ["open", "Open a position"], ["close", "Close a position"]])) : null);

      const reviewBtn = h("button", { class: "btn", onclick: () => review(reviewBtn) }, icon("eye"), `Review with ${brokerName()}`);
      const sendBtn = h("button", { class: `btn ${f.side === "buy" ? "primary" : "danger"}`, onclick: () => send(sendBtn) }, icon("send"), f.side === "buy" ? "Send buy order" : "Send sell order");
      if (needsLimit && !isOption) {
        if (f.limit_auto) fillLimit();
        else limitHint.textContent = "Your price. Clear the box to follow the bid / ask again.";
        if (f.limit_auto && !f.limit_price) limitHint.textContent = f.symbol ? "Waiting for the quote…" : "Enter a symbol to fill the price.";
      }
      put(clear(formBox), grid, h("div", { class: "btn-row mt-16" }, sendBtn, reviewBtn),
        h("div", { class: "small muted mt-12" }, `Orders from this page are real and go straight to ${brokerName()}. Dry run and the alert limits apply only to TradingView alerts.`));
    }

    function checkTicket(p) {
      if (!p.symbol) return "Enter a symbol.";
      if (!(Number(p.qty) > 0)) return "Enter a quantity above 0.";
      if (limitOnly()) {
        const name = f.market_hours === "extended_hours" ? "extended hours" : "the 24 hour market";
        if (p.order_type !== "limit") return `Only limit orders run in ${name}.`;
        if (!Number.isInteger(Number(p.qty))) return `Only whole shares can be traded in ${name}. Fractional shares trade in regular hours.`;
      }
      if (["limit", "stop_limit"].includes(p.order_type) && !(Number(p.limit_price) > 0)) return "Enter a limit price.";
      if (p.asset === "option" && !p.option_id && !(p.expiration && p.strike)) return "Enter the option's expiration date and strike.";
      return null;
    }

    // ---------- plain words for people (the full answer stays in Orders)
    const sessionWords = (p) => (p.market_hours === "extended_hours" ? "extended hours" : p.market_hours === "all_day_hours" ? "24 hour market" : "");
    function plainOrder(p) {
      const unit = p.asset === "option" ? (Number(p.qty) === 1 ? "contract" : "contracts") : (Number(p.qty) === 1 ? "share" : "shares");
      const what = p.asset === "option" ? (f.contract || `${p.symbol} ${p.expiration || ""} ${p.strike || ""} ${(p.option_type || "").toUpperCase()}`.trim()) : p.symbol;
      return `${p.side === "buy" ? "Buy" : "Sell"} ${num(p.qty)} ${unit} of ${what}`;
    }
    function plainPrice(p) {
      const parts = [p.order_type === "market" ? "At market price" : p.order_type === "limit" ? `Limit ${money(p.limit_price)}`
        : p.order_type === "stop_market" ? `Stop at ${money(p.stop_price)}` : `Stop ${money(p.stop_price)}, limit ${money(p.limit_price)}`];
      if (sessionWords(p)) parts.push(sessionWords(p)[0].toUpperCase() + sessionWords(p).slice(1));
      return parts.join(" · ");
    }
    function plainReason(r) {
      let text = r.error || r.note || "";
      text = text.replace(/^Robinhood refused the order:\s*/i, "").replace(/^Error executing tool \w+:?\s*/i, "").replace(/^API error \d+:\s*/i, "");
      if (!text) text = { login_required: `${brokerName()} is not connected.`, config_error: "The order could not be built.", rejected: "The order was refused before it was sent." }[r.status] || `${brokerName()} did not accept the order.`;
      return text;
    }

    // The window that shows the order going out: a short timeline, then a result that closes by itself.
    function orderFlow(p) {
      const steps = ["Checking your order", `Sending it to ${brokerName()}`, `Waiting for ${brokerName()} to confirm`];
      const items = steps.map((t) => h("li", { class: "flow-step" }, h("span", { class: "flow-mark" }), h("span", null, t)));
      const body = h("div", { class: "flow-body" },
        h("div", { class: "flow-what" }, h("b", null, plainOrder(p)), h("span", null, plainPrice(p))),
        h("ol", { class: "flow-steps" }, items));
      const overlay = h("div", { class: "overlay" });
      const box = h("div", { class: "modal flow-modal", role: "dialog", "aria-live": "polite", "aria-label": "Sending order" }, body);
      document.body.append(overlay, box);
      let closeTimer = 0, onKey = null;
      const close = () => {
        clearTimeout(closeTimer);
        if (onKey) document.removeEventListener("keydown", onKey);
        overlay.remove(); box.remove();
      };
      const closable = () => {
        onKey = (e) => { if (e.key === "Escape" || e.key === "Enter") close(); };
        document.addEventListener("keydown", onKey);
        overlay.addEventListener("click", close);
      };
      return {
        step(i) {
          items.forEach((li, k) => {
            li.className = `flow-step ${k < i ? "done" : k === i ? "now" : ""}`;
            put(clear(li.firstChild), k < i ? icon("check") : k === i ? h("span", { class: "spinner" }) : null);
          });
        },
        success(title, lines, ms = 3500) {
          items.forEach((li) => { li.className = "flow-step done"; put(clear(li.firstChild), icon("check")); });
          const bar = h("i");
          put(clear(box), h("div", { class: "flow-body flow-result ok" },
            h("span", { class: "flow-big tone-green" }, icon("check")),
            h("h3", null, title),
            h("div", { class: "flow-what center" }, h("b", null, plainOrder(p)), h("span", null, plainPrice(p))),
            lines.map((l) => h("p", null, l)),
            h("div", { class: "flow-timer", "aria-hidden": "true" }, bar)));
          requestAnimationFrame(() => { bar.style.transition = `width ${ms}ms linear`; bar.style.width = "0%"; });
          closable();
          closeTimer = setTimeout(close, ms);
        },
        fail(reason, hint) {
          put(clear(box), h("div", { class: "flow-body flow-result bad" },
            h("span", { class: "flow-big tone-red" }, icon("close")),
            h("h3", null, "Order not placed"),
            h("div", { class: "flow-what center" }, h("b", null, plainOrder(p)), h("span", null, plainPrice(p))),
            h("p", { class: "flow-reason" }, reason),
            hint ? h("p", null, hint) : null,
            h("button", { class: "btn primary block", onclick: close }, "OK")));
          closable();
          setTimeout(() => box.querySelector("button").focus(), 30);
        },
        close,
      };
    }

    // The small card under the form: the last order and how it is doing at Robinhood.
    function lastOrderCard(p, r) {
      const badgeSlot = h("span", null, badge(r.status));
      const line = h("div", { class: "last-line" }, r.status === "awaiting_approval" ? "Approve it in the Robinhood app." : `Working at ${brokerName()}…`);
      const cardEl = h("div", { class: "last-order enter" },
        h("div", { class: "last-top" }, h("span", { class: "muted small" }, `Last order · ${fmtTime(Date.now() / 1000).replace("Today ", "")}`), badgeSlot),
        h("b", null, plainOrder(p)),
        h("span", { class: "muted small" }, plainPrice(p)),
        line,
        h("div", { class: "btn-row" }, r.db_id ? h("button", { class: "btn sm ghost", onclick: () => showOrder(r.db_id) }, "Details") : null,
          h("a", { class: "btn sm ghost", href: "/orders" }, "Order history")));
      put(clear(resultBox), cardEl);
      return { badgeSlot, line, title: plainOrder(p) };
    }

    // After an order is placed, keep reading its state until Robinhood finishes it.
    let followToken = 0;
    async function followOrder(dbId, view) {
      const mine = ++followToken;
      let last = "";
      for (let i = 0; i < 400 && mine === followToken && state.route === "trade"; i++) {
        await sleep(i < 40 ? 1500 : 5000);
        let o;
        try { o = await api(`/api/orders/${dbId}`); } catch (e) { continue; }
        const key = `${o.status}|${o.filled_qty}|${o.avg_price}`;
        if (key === last) continue;
        last = key;
        put(clear(view.badgeSlot), badge(o.status));
        const done = TERMINAL.includes(o.status);
        const fill = fillText(o);
        const text = o.status === "filled" ? `Filled: ${fill || "done"}.`
          : o.status === "partially_filled" ? `Partly filled: ${fill}. The rest is still working.`
          : o.status === "cancelled" ? "The order was cancelled."
          : o.status === "rh_rejected" ? `${brokerName()} rejected the order.`
          : o.status === "awaiting_approval" ? "Approve it in the Robinhood app."
          : `Working at ${brokerName()}…`;
        view.line.className = `last-line ${o.status === "filled" ? "good" : o.status === "rh_rejected" ? "bad" : ""}`;
        view.line.textContent = text;
        if (done || o.status === "partially_filled") loadSnapshot(false);
        if (done) { toast(`${view.title}. ${text}`, o.status === "filled" ? "success" : "info", 6000); return; }
      }
    }

    // Robinhood's check of an order, in plain words.
    function reviewFacts(res) {
      const facts = { checks: [] };
      const walk = (n) => {
        if (Array.isArray(n)) { n.forEach(walk); return; }
        if (!n || typeof n !== "object") return;
        for (const [k, v] of Object.entries(n)) {
          const low = k.toLowerCase();
          if (facts.cost === undefined && /estimated_(cost|total|price|credit|proceeds)|^total_cost$/.test(low) && Number(v?.amount ?? v) > 0) facts.cost = Number(v?.amount ?? v);
          if (low === "customer_approval_required") facts.approval = v === true || String(v) === "true";
          if (low === "order_checks" && Array.isArray(v)) v.forEach((c) => facts.checks.push(typeof c === "string" ? c : c.message || c.title || c.detail || c.description || JSON.stringify(c)));
          if (typeof v === "object") walk(v);
        }
      };
      walk(res && (res.structured || res.content));
      return facts;
    }

    async function review(btn) {
      const p = payload();
      const problem = checkTicket(p);
      if (problem) { toast(problem, "error"); return; }
      btn.disabled = true;
      put(clear(resultBox), loadingBox(`Asking ${brokerName()} to check this order…`));
      try {
        const r = await api("/api/trade/review", { method: "POST", body: { payload: p } });
        const bad = !r.result || r.result.is_error || r.error;
        const facts = bad ? { checks: [] } : reviewFacts(r.result);
        put(clear(resultBox), h("div", { class: "last-order enter" },
          h("div", { class: "last-top" }, h("span", { class: "muted small" }, "Check only · nothing was placed"),
            h("span", { class: `badge ${bad || facts.checks.length ? "tone-amber" : "tone-green"}` }, bad ? "Problem" : facts.checks.length ? "Warning" : "Looks good")),
          h("b", null, plainOrder(p)),
          h("span", { class: "muted small" }, plainPrice(p)),
          bad ? h("div", { class: "last-line bad" }, plainReason({ ...r, error: r.error || (r.result ? _plainContent(r.result) : "") }))
            : h("div", { class: "last-line good" }, facts.checks.length ? `${brokerName()} has a warning:` : `${brokerName()} found no problem with this order.`,
              facts.cost ? h("div", { class: "muted small" }, `Estimated ${p.side === "buy" ? "cost" : "amount"}: ${money(facts.cost)}`) : null,
              facts.approval ? h("div", { class: "muted small" }, "You will be asked to approve it in the Robinhood app.") : null),
          facts.checks.length ? h("ul", { class: "steps" }, facts.checks.map((c) => h("li", null, c))) : null,
          h("details", null, h("summary", { class: "small muted" }, `What ${brokerName()} sent back`), h("div", { class: "mt-8" }, jsonView(r.result || r)))));
      } catch (e) { put(clear(resultBox), errorBox(e)); }
      btn.disabled = false;
    }
    function _plainContent(res) {
      const c = (res && res.content) || [];
      const first = c.find((x) => typeof x === "string") || "";
      const m = first.match(/"detail"\s*:\s*"([^"]+)"/);
      return m ? m[1] : first.slice(0, 200);
    }

    async function send(btn) {
      const p = payload();
      const problem = checkTicket(p);
      if (problem) { toast(problem, "error"); return; }
      const ok = await confirmModal({
        title: `${p.side === "buy" ? "Buy" : "Sell"} ${p.symbol}?`,
        text: h("div", null, h("p", null, h("b", null, plainOrder(p))), h("p", { class: "mt-8" }, plainPrice(p)),
          h("p", { class: "mt-8 muted" }, `A real order in account …${snap ? String(snap.trading_account).slice(-4) : ""}. It uses real money.`)),
        confirmLabel: p.side === "buy" ? "Send buy order" : "Send sell order", danger: true,
      });
      if (!ok) return;
      btn.disabled = true;
      const flow = orderFlow(p);
      flow.step(0);
      const started = Date.now();
      const request = api("/api/test-order", { method: "POST", body: { payload: p, live: true, manual: true, confirm: "PLACE" } });
      request.catch(() => {});      // handled below
      await sleep(800);
      flow.step(1);
      let r;
      try { r = await request; } catch (e) {
        flow.fail(e.message);
        btn.disabled = false;
        return;
      }
      flow.step(2);
      await sleep(Math.max(500, 2400 - (Date.now() - started)));     // let each step be seen
      if (r.placed) {
        const approval = r.status === "awaiting_approval";
        flow.success(approval ? "Sent for your approval" : "Order submitted",
          [approval ? "Open the Robinhood app to approve it." : "You can follow it below and in Order history."]);
        updateStatus();
        // back to a fresh ticket, same symbol and side, price following the market again
        Object.assign(f, { limit_price: "", stop_price: "", limit_auto: true, order_type: f.type_auto ? "limit" : f.order_type });
        buildForm();
        const view = lastOrderCard(p, r);
        if (r.db_id) followOrder(r.db_id, view);
        setTimeout(() => loadSnapshot(false), 1500);
      } else {
        flow.fail(plainReason(r), r.status === "failed" && r.note && r.error ? r.note : null);
      }
      btn.disabled = false;
    }

    buildForm();
    put(clear(resultBox), h("div", { class: "muted small" }, `Your last order and its status show here. Use Review with ${brokerName()} to check an order without placing it.`));
    put(clear(root),
      h("div", { class: "page-head" }, h("div", null, h("p", null, `Place orders by hand and manage what you hold. Orders go to your real ${brokerName()} account.`)), accountBox),
      noticeBox, summaryBox,
      h("div", { class: "grid main-side section-gap", style: { gridTemplateColumns: "minmax(0, 1.5fr) minmax(360px, 1fr)", alignItems: "start" } },
        positionsBox,
        h("div", { class: "grid trade-side" }, card("New order", null, h("div", { class: "card-body" }, formBox)), card("Order status", null, h("div", { class: "card-body" }, resultBox)))));
    if (f.asset === "stock" && f.symbol) loadQuote(false);
    await loadSnapshot(false);
    state.onChange = () => loadSnapshot(false);
    // the session follows the clock, the limit price follows the market
    addTimer(() => { const before = `${sess.id}|${f.market_hours}`; applySession(); if (`${sess.id}|${f.market_hours}` !== before) buildForm(); }, 15000);
    addTimer(() => { if (!document.hidden && f.asset === "stock" && f.symbol.trim()) loadQuote(true); }, 5000);
    addTimer(() => { if (!document.hidden) loadSnapshot(false); }, 60000);
  };

  // ---------------------------------------------------------------- Test order
  const testForm = {
    asset: "stock", symbol: "AAPL", side: "buy", qty: "1", order_type: "market", limit_price: "", stop_price: "",
    time_in_force: "", market_hours: "", expiration: "", strike: "", option_type: "call", position_effect: "",
  };

  RENDER.test = async (root) => {
    const o = state.overview || await api("/api/overview").catch(() => null);
    const f = testForm;
    const resultBox = h("div");
    const preview = h("div");
    const formBox = h("div");

    function payload() {
      const p = { asset: f.asset, symbol: f.symbol.trim().toUpperCase(), side: f.side, qty: f.qty, order_type: f.order_type };
      if (["limit", "stop_limit"].includes(f.order_type)) p.limit_price = f.limit_price;
      if (["stop_market", "stop_limit"].includes(f.order_type)) p.stop_price = f.stop_price;
      if (f.time_in_force) p.time_in_force = f.time_in_force;
      if (f.market_hours && f.asset === "stock") p.market_hours = f.market_hours;
      if (f.asset === "option") {
        p.expiration = f.expiration;
        p.strike = f.strike;
        p.option_type = f.option_type;
        if (f.position_effect) p.position_effect = f.position_effect;
      }
      for (const k of Object.keys(p)) if (p[k] === "" || p[k] === undefined) delete p[k];
      return p;
    }

    function updatePreview() {
      put(clear(preview), h("div", { class: "flex between" }, h("div", { class: "label" }, "Same alert as TradingView JSON"),
        h("button", { class: "btn sm ghost", onclick: () => copyText(JSON.stringify({ secret: "YOUR_SECRET", ...payload() }, null, 2), "Alert JSON copied") }, icon("copy"), "Copy")),
      h("div", { class: "mt-8" }, jsonView({ secret: "•••", ...payload() })));
    }

    const field = (label, control, hint, full) => h("div", { class: `field${full ? " full" : ""}` }, h("label", null, label), control, hint ? h("div", { class: "hint" }, hint) : null);
    const text = (key, attrs = {}) => h("input", { class: "input", value: f[key], ...attrs, oninput: (e) => { f[key] = e.target.value; updatePreview(); } });
    const choose = (key, options, rerender) => selectInput(options, f[key], (v) => { f[key] = v; if (rerender) buildForm(); else updatePreview(); });

    function seg(key, options, rerender) {
      const wrap = h("div", { class: "segmented" });
      for (const [v, label] of options) {
        wrap.appendChild(h("button", { type: "button", class: `${f[key] === v ? "active" : ""} ${v}`, onclick: () => { f[key] = v; if (rerender) buildForm(); else { for (const b of wrap.children) b.classList.toggle("active", b.textContent === label); updatePreview(); } } }, label));
      }
      return wrap;
    }

    function buildForm() {
      if (!state.hasOptions) f.asset = "stock";          // India (Groww): shares only
      const isOption = f.asset === "option";
      const needsLimit = ["limit", "stop_limit"].includes(f.order_type);
      const needsStop = ["stop_market", "stop_limit"].includes(f.order_type);
      const grid = h("div", { class: "form-grid" },
        state.hasOptions ? field("Asset", seg("asset", [["stock", "Stock"], ["option", "Option"]], true)) : null,
        field("Side", seg("side", [["buy", "Buy"], ["sell", "Sell"]], false)),
        field(isOption ? "Underlying symbol" : "Symbol", text("symbol", { placeholder: isGroww() ? "RELIANCE" : "AAPL", style: { textTransform: "uppercase" } })),
        field(isOption ? "Contracts" : "Quantity", text("qty", { type: "number", min: "0", step: isOption ? "1" : "any" }),
          o ? `Max per order: ${num(o.settings.MAX_QTY)}` : null),
        field("Order type", choose("order_type", [["market", "Market"], ["limit", "Limit"], ["stop_market", "Stop (market)"], ["stop_limit", "Stop limit"]], true)),
        field("Time in force", choose("time_in_force", [["", "Default (good for day)"], ["gfd", "Good for day"], ["gtc", "Good till cancelled"]])),
        needsLimit ? field(isOption ? "Limit price (per share of contract)" : "Limit price", text("limit_price", { type: "number", min: "0", step: "any", placeholder: "0.00" })) : null,
        needsStop ? field("Stop price", text("stop_price", { type: "number", min: "0", step: "any", placeholder: "0.00" })) : null,
        !isOption ? field("Market hours", choose("market_hours", [["", "Default (regular hours)"], ["regular_hours", "Regular hours"], ["extended_hours", "Extended hours (limit only)"], ["all_day_hours", "24 hour market (limit only)"]])) : null,
        isOption ? field("Expiration date", text("expiration", { type: "date" })) : null,
        isOption ? field("Strike", text("strike", { type: "number", min: "0", step: "any", placeholder: "600" })) : null,
        isOption ? field("Call or put", seg("option_type", [["call", "Call"], ["put", "Put"]], false)) : null,
        isOption ? field("Position", choose("position_effect", [["", "Automatic (buy opens, sell closes)"], ["open", "Open"], ["close", "Close"]]),
          "Needs options trading on your Agentic account.") : null);

      const dryBtn = h("button", { class: "btn primary", onclick: () => run(false, dryBtn) }, icon("play"), "Run dry run");
      const liveBtn = h("button", { class: "btn danger", onclick: () => run(true, liveBtn) }, icon("send"), "Place real order");
      put(clear(formBox), grid, h("div", { class: "hr mt-16" }), h("div", { class: "btn-row mt-16" }, dryBtn, liveBtn,
        h("span", { class: "small muted" }, `Dry run talks to ${brokerName()} with read-only tools only.`)));
      updatePreview();
    }

    async function run(live, btn) {
      const p = payload();
      if (live) {
        const ok = await confirmModal({
          title: "Place a REAL order?",
          text: h("div", null, h("p", null, "This sends a real order to your Robinhood Agentic account:"),
            h("p", { class: "mt-8" }, h("b", null, `${p.side.toUpperCase()} ${p.qty} ${p.symbol}${p.asset === "option" ? ` ${p.expiration || ""} ${p.strike || ""} ${(p.option_type || "").toUpperCase()}` : ""} · ${p.order_type}`))),
          confirmLabel: "Place order", danger: true, typeToConfirm: "PLACE",
        });
        if (!ok) return;
      }
      btn.disabled = true;
      const label = btn.lastChild.textContent;
      btn.lastChild.textContent = live ? "Placing…" : "Checking…";
      clear(resultBox).appendChild(loadingBox(live ? `Sending to ${brokerName()}…` : `Checking with ${brokerName()}…`));
      try {
        const r = await api("/api/test-order", { method: "POST", body: { payload: p, live, confirm: live ? "PLACE" : undefined } });
        showResult(r, live);
        toast(r.placed || r.status === "dry_run" ? (live ? `Order sent to ${brokerName()}` : "Dry run passed") : `Result: ${r.status}`, r.placed || r.status === "dry_run" ? "success" : "error");
        updateStatus();
      } catch (e) {
        clear(resultBox).appendChild(errorBox(e));
      } finally {
        btn.disabled = false;
        btn.lastChild.textContent = label;
      }
    }

    function showResult(r, live) {
      const good = r.placed || r.status === "dry_run";
      put(clear(resultBox), h("div", { class: "result-card" },
        h("div", { class: "flex between wrap" }, h("div", { class: "flex" }, badge(r.status), modeTag(live), h("b", null, r.summary || "")),
          r.db_id ? h("button", { class: "btn sm", onclick: () => showOrder(r.db_id) }, "Open in orders") : null),
        r.error ? h("div", { class: "banner red", style: { margin: 0 } }, icon("x"), h("div", { class: "grow text" }, r.error)) : null,
        r.note ? h("div", { class: "banner blue", style: { margin: 0 } }, icon("info"), h("div", { class: "grow text" }, r.note)) : null,
        r.problems ? h("ul", { class: "steps" }, r.problems.map((x) => h("li", null, x))) : null,
        good && !live ? h("div", { class: "small muted" }, "These are the exact arguments a real order would send.") : null,
        r.arguments ? h("div", null, h("div", { class: "label" }, `Arguments for ${brokerName()}`), h("div", { class: "mt-8" }, jsonView(r.arguments))) : null,
        r.result ? h("div", null, h("div", { class: "label" }, `${brokerName()}'s answer`), h("div", { class: "mt-8" }, jsonView(r.result))) : null));
    }

    buildForm();
    const banner = o && o.mode === "live"
      ? h("div", { class: "banner red" }, icon("bolt"), h("div", { class: "grow text" }, h("b", null, "Live trading is ON. "), "Alerts from TradingView place real orders. Test orders here still need you to choose."))
      : null;
    put(clear(root), 
      h("div", { class: "page-head" }, h("div", null, h("p", null, "Send an order through the same pipeline TradingView uses. Use a dry run to check everything first."))),
      banner,
      h("div", { class: "grid main-side" },
        card("Order", null, h("div", { class: "card-body" }, formBox)),
        card("Alert preview", "Copy this into a TradingView alert", h("div", { class: "card-body" }, preview))),
      h("div", { class: "section-gap" }, card("Result", null, h("div", { class: "card-body" }, resultBox))));
    clear(resultBox).appendChild(emptyState("No test yet", `Run a dry run to see what would be sent to ${brokerName()}.`, "play"));
  };

  // ---------------------------------------------------------------- Setup guide
  RENDER.setup = async (root, top) => {
    const [s, tpl, tun] = await Promise.all([api("/api/setup"), api("/api/templates"), api("/api/tunnel")]);
    put(top, h("button", { class: "btn sm", onclick: () => route() }, icon("refresh"), "Refresh"));
    const copyBox = (text, label) => h("div", { class: "copy-box" }, h("span", null, text),
      h("button", { class: "btn sm ghost icon", title: "Copy", "aria-label": "Copy", onclick: () => copyText(text, label) }, icon("copy")));
    const done = s.steps.filter((x) => x.done).length;
    const nextIndex = s.steps.findIndex((x) => !x.done);
    const stepsCard = card("Getting to live trading", `${done} of ${s.steps.length} steps done`, h("div", { class: "card-body" },
      h("div", { class: "progress", style: { marginBottom: "14px" } }, h("i", { style: { width: `${(done / s.steps.length) * 100}%` } })),
      h("div", { class: "steps-list" }, s.steps.map((st) => (st.id === "public" && !IS_LOCAL
        ? { ...st, done: true, title: "Public address", text: "This site is on the internet already. TradingView reaches it at its /webhook address." } : st))
        .map((st, i) => h("div", { class: `step ${st.done ? "done" : i === nextIndex ? "next" : ""}` },
        h("span", { class: "step-num" }, st.done ? icon("check") : String(i + 1)),
        h("div", { class: "step-body" }, h("b", null, st.title), h("p", null, st.text)),
        st.done ? h("span", { class: "badge tone-green" }, "Done") : h("a", { class: `btn sm ${i === nextIndex ? "primary" : ""}`, href: st.link }, st.action))))));

    const checkOut = h("div", { class: "small muted" }, tpl.public_url_set ? "Checks that the tunnel reaches this bridge." : "Save your public address in Settings first.");
    const checkBtn = h("button", { class: "btn sm", disabled: !tpl.public_url_set, onclick: async () => {
      checkBtn.disabled = true;
      checkOut.textContent = "Checking…";
      try {
        const r = await api("/api/check-public", { method: "POST" });
        checkOut.textContent = r.detail;
        checkOut.style.color = r.ok ? "var(--green)" : "var(--red)";
        toast(r.ok ? "Public address works" : "Public address is not reachable", r.ok ? "success" : "error");
      } catch (e) { checkOut.textContent = e.message; checkOut.style.color = "var(--red)"; }
      checkBtn.disabled = false;
    } }, icon("activity"), "Check connection");

    const cmd = `cloudflared tunnel --url http://localhost:${s.port}`;
    const tunnelBtn = h("button", { class: `btn ${tun.running ? "" : "primary"}`, onclick: async () => {
      tunnelBtn.disabled = true;
      put(clear(tunnelBtn), h("span", { class: "spinner" }), tun.running ? "Stopping…" : "Starting…");
      try {
        const r = await api(tun.running ? "/api/tunnel/stop" : "/api/tunnel/start", { method: "POST" });
        if (r.error) toast(r.error, "error", 9000);
        else if (r.url) toast("Tunnel is running. Address saved.");
        else if (r.running) toast("Tunnel is starting. Refresh in a few seconds.", "info");
        else toast("Tunnel stopped", "info");
      } catch (e) { toast(e.message, "error"); }
      await updateStatus();
      route();
    } }, icon(tun.running ? "close" : "play"), tun.running ? "Stop tunnel" : "Start tunnel");
    const autoSwitch = switchInput(!!tun.autostart, async (v) => {
      try { await api("/api/settings", { method: "POST", body: { values: { TUNNEL_AUTOSTART: v } } }); toast(v ? "Tunnel will start with the bridge" : "Tunnel will not start by itself"); }
      catch (e) { toast(e.message, "error"); }
    }, "Start tunnel with the bridge");
    if (!isAdmin()) {
      for (const el of [tunnelBtn, checkBtn]) { el.disabled = true; el.title = "Only the administrator can do this"; }
      autoSwitch.querySelector("input").disabled = true;
      autoSwitch.title = "Only the administrator can change this";
    }
    const tunnelBox = h("div", { class: "result-card", style: { marginBottom: "16px" } },
      h("div", { class: "flex between wrap" },
        h("div", { class: "flex" }, h("span", { class: `dot ${tun.running && tun.url ? "green" : tun.running ? "amber pulse" : ""}` }),
          h("b", null, tun.running && tun.url ? "Tunnel is running" : tun.running ? "Tunnel is starting…" : "Tunnel is off")),
        tunnelBtn),
      tun.error && !tun.running ? h("div", { class: "banner red" }, icon("x"), h("div", { class: "grow text" }, tun.error)) : null,
      tun.webhook_url ? h("div", null, h("div", { class: "label", style: { marginBottom: "6px" } }, "Webhook URL for TradingView"), copyBox(tun.webhook_url, "Webhook URL copied")) : null,
      !tun.installed ? h("div", { class: "small muted" }, "cloudflared is not installed. Run ", h("span", { class: "mono" }, "winget install Cloudflare.cloudflared"), " in a terminal, then restart start.bat.") : null,
      h("div", { class: "flex between" }, h("span", { class: "small muted" }, "Start the tunnel together with the bridge"), autoSwitch));

    // A hosted install has its own permanent address: no tunnel, nothing to start.
    const hosted = !IS_LOCAL || s.hosted;
    const hook = hookUrl(tpl.webhook_url);
    const tvCard = hosted
      ? card("Connect TradingView", `ProfitBridge is live at ${location.host}`, h("div", { class: "card-body" },
        h("div", { class: "result-card", style: { marginBottom: "16px" } },
          h("div", { class: "flex" }, h("span", { class: "dot green" }), h("b", null, "This site is reachable from the internet")),
          h("div", null, h("div", { class: "label", style: { marginBottom: "6px" } }, "Webhook URL for TradingView"), copyBox(hook, "Webhook URL copied"))),
        h("ol", { class: "steps" },
          h("li", null, "In TradingView, create an alert. Under Notifications, turn on Webhook URL and paste the address above."),
          h("li", null, "Paste one of the messages below into the alert's Message box, replacing everything in it."),
          h("li", null, "When the alert fires it appears on the ", h("a", { href: "/tickers" }, "Tickers"), " page, with what happened in each account.")),
        h("div", { class: "banner blue mt-16", style: { marginBottom: 0 } }, icon("info"),
          h("div", { class: "grow text" }, "This address is permanent. Webhook alerts need a paid TradingView plan with two-factor sign-in."))))
      : card("Connect TradingView", "TradingView needs an internet address for this PC", h("div", { class: "card-body" },
      tunnelBox,
      h("ol", { class: "steps" },
        h("li", null, "Press Start tunnel. The address is saved for you. (By hand: run this in a terminal and save its https address in ", h("a", { href: "/settings" }, "Settings"), ".)", h("div", { class: "mt-8" }, copyBox(cmd, "Command copied"))),
        h("li", null, "In TradingView, create an alert. Under Notifications, turn on Webhook URL and paste:", h("div", { class: "mt-8" }, copyBox(hook, "Webhook URL copied"))),
        h("li", null, "Paste one of the messages below into the alert's Message box, replacing everything in it."),
        h("li", null, "When the alert fires it appears on the ", h("a", { href: "/tickers" }, "Tickers"), " page, with what happened in each account.")),
      h("div", { class: "flex wrap mt-16" }, checkBtn, checkOut),
      h("div", { class: "banner blue mt-16", style: { marginBottom: 0 } }, icon("info"),
        h("div", { class: "grow text" }, "A quick tunnel gets a new address every time it starts, so update your TradingView alerts when it changes. Webhook alerts need a paid TradingView plan with two-factor sign-in."))));

    const messages = card("Alert messages", "Copy includes the real signal secret", h("div", { class: "card-body" },
      h("div", { class: "grid two" }, tpl.messages.map((m) => h("div", null,
        h("div", { class: "flex between" }, h("b", null, m.name),
          h("button", { class: "btn sm ghost", onclick: () => copyText(JSON.stringify(m.body, null, 2), "Message copied") }, icon("copy"), "Copy")),
        h("div", { class: "mt-8" }, jsonView({ ...m.body, secret: "(your secret)" })))))));

    const fields = card("What an alert can contain", null, h("div", { class: "card-body flush" }, dataTable({
      compact: true,
      rows: [
        ["secret", "Required", "The signal secret from the Tickers page. Alerts without it are refused."],
        ["ticker", "Required", "A ticker from your Tickers list, for example SOXL. {{ticker}} works; an exchange prefix is removed."],
        ["side", "Required", "buy or sell. In strategies use {{strategy.order.action}}."],
        ["price", "Optional", "Current price, recorded with the signal. {{close}} works."],
        ["id", "Optional", "Any unique text. A repeated id, or the same ticker and side within 15 seconds, is ignored."],
        ["(size)", "Not in the alert", "How much to buy comes from each person's subscription, not from the alert."],
      ],
      columns: [
        { label: "Field", render: (r) => h("span", { class: "mono strong" }, r[0]) },
        { label: "Needed", render: (r) => h("span", { class: `tag ${r[1] === "Required" ? "live" : ""}` }, r[1]) },
        { label: "Meaning", render: (r) => r[2] },
      ],
    })));

    put(clear(root),
      h("div", { class: "page-head" }, h("div", null, h("p", null, "Everything needed to go from a fresh install to TradingView alerts placing orders, in order."))),
      h("div", { class: "grid two" }, stepsCard, tvCard),
      h("div", { class: "section-gap" }, messages),
      h("div", { class: "section-gap" }, fields));
  };

  // ---------------------------------------------------------------- Tools
  RENDER.tools = async (root, top) => {
    const f = { q: "", kind: "" };
    const listBox = h("div");
    let items = [];
    const refreshBtn = h("button", { class: "btn sm", onclick: async () => {
      refreshBtn.disabled = true;
      try { const r = await api("/api/tools/refresh", { method: "POST" }); toast(`${r.count} tools loaded from Robinhood`); await load(); }
      catch (e) { toast(e.message, "error"); }
      finally { refreshBtn.disabled = false; }
    } }, icon("refresh"), `Reload from ${brokerName()}`);
    top.appendChild(refreshBtn);

    async function load() {
      const r = await api("/api/tools");
      items = r.items;
      draw();
    }

    function draw() {
      const q = f.q.toLowerCase();
      const rows = items.filter((t) => (!q || t.name.toLowerCase().includes(q) || (t.description || "").toLowerCase().includes(q))
        && (!f.kind || (f.kind === "read" ? t.read_only === true : t.read_only !== true)));
      clear(listBox);
      if (!items.length) { listBox.appendChild(emptyState("No tools saved yet", `Connect ${brokerName()}, then click Reload from ${brokerName()}.`, "tools")); return; }
      if (!rows.length) { listBox.appendChild(emptyState("No matching tools")); return; }
      for (const t of rows) {
        listBox.appendChild(h("div", { class: "tool-item", onclick: () => showTool(t.name) },
          h("span", { class: `badge plain ${t.read_only ? "tone-green" : "tone-amber"}` }, t.read_only ? "Read" : "Write"),
          h("div", { class: "grow", style: { minWidth: 0 } },
            h("div", { class: "name" }, t.name),
            h("div", { class: "desc" }, t.description || ""),
            t.args && t.args.length ? h("div", { class: "args" }, t.args.slice(0, 10).map((a) => h("span", { class: "tag mono" }, a)), t.args.length > 10 ? h("span", { class: "tag" }, `+${t.args.length - 10}`) : null) : null)));
      }
    }

    const filters = h("div", { class: "filters" },
      h("input", { class: "input search", placeholder: "Search tools…", oninput: debounce((e) => { f.q = e.target.value.trim(); draw(); }, 150) }),
      selectInput([["", "All tools"], ["read", "Read-only"], ["write", "Can change things"]], f.kind, (v) => { f.kind = v; draw(); }));
    put(clear(root), 
      h("div", { class: "page-head" }, h("div", null, h("p", null, isGroww() ? "Every request ProfitBridge can send to Groww. Orders use place_equity_order." : "Every tool Robinhood's Agentic Trading server offers. The bridge uses place_equity_order and place_option_order."))),
      h("section", { class: "card" }, filters, listBox));
    await load();
  };

  function showTool(name) {
    openDrawer(name, "Robinhood MCP tool", async () => {
      const t = await api(`/api/tools/${encodeURIComponent(name)}`);
      const schema = t.input_schema || {};
      const req = new Set(schema.required || []);
      const args = Object.entries(schema.properties || {}).map(([k, v]) => ({
        name: k, type: Array.isArray(v.type) ? v.type.join(" | ") : (v.type || "—"), required: req.has(k), description: v.description || "",
      }));
      return [
        h("div", { class: "drawer-section" }, h("div", { class: "flex wrap" },
          h("span", { class: `badge plain ${(t.annotations || {}).readOnlyHint ? "tone-green" : "tone-amber"}` }, (t.annotations || {}).readOnlyHint ? "Read-only" : "Can change things"))),
        h("div", { class: "drawer-section" }, h("h4", null, "Description"), h("div", { class: "text", style: { whiteSpace: "pre-wrap", color: "var(--text-2)" } }, t.description || "—")),
        h("div", { class: "drawer-section" }, h("h4", null, "Arguments"), dataTable({
          compact: true, rows: args, empty: emptyState("No arguments"),
          columns: [
            { label: "Name", render: (a) => h("span", { class: "mono strong" }, a.name) },
            { label: "Type", render: (a) => h("span", { class: "mono small" }, a.type) },
            { label: "Required", render: (a) => a.required ? h("span", { class: "tag" }, "required") : null },
            { label: "Description", render: (a) => h("div", { class: "small" }, a.description) },
          ],
        })),
        h("div", { class: "drawer-section" }, h("h4", null, "Schema"), jsonView(schema)),
      ];
    });
  }

  // ---------------------------------------------------------------- Settings
  // ---------------------------------------------------------------- Auto trading (follow the admin's tickers)
  const SUB_STATE = {
    flat: ["Waiting for a buy signal", "tone-gray"], buying: ["Buying…", "tone-blue"], long: ["Holding", "tone-green"], selling: ["Selling…", "tone-blue"],
  };
  RENDER.auto = async (root) => {
    let d = null;
    const box = h("div");
    async function load() {
      try { d = await api("/api/auto"); } catch (e) { if (!d) put(clear(root), errorBox(e)); return; }
      applyBroker(d);
      paint();
    }
    const act = async (symbol, body, done) => {
      try { await api(`/api/auto/${symbol}`, { method: "POST", body }); if (done) toast(done); await load(); updateStatus(); return true; }
      catch (e) { toast(e.message, "error", 7000); return false; }
    };
    const amountInput = (value) => h("input", { class: "input amount-input", type: "text", inputmode: "decimal", placeholder: "5,000", value: value || "", "aria-label": `Amount to invest in ${state.currency}` });
    const nextBuy = (capital) => capital * (1 - d.buffer);

    // ---- which account a subscription runs in
    // Each subscription buys and sells in one broker account. With several accounts to choose
    // from (Robinhood with email and password), the person picks it when subscribing.
    const chosen = new Map();       // symbol -> account picked on a card that is not subscribed yet
    const acctName = (number) => {
      const a = (d.accounts || []).find((x) => x.account_number === number);
      const kind = a ? (a.nickname || (a.type ? String(a.type).replace(/_/g, " ") : "")) : "";
      if (isGrowwAccount(number)) return (a && a.nickname) || acctShort(number);
      return `${acctShort(number || "")}${kind ? ` ${kind}` : ""}${a && a.agent_account ? " (Agentic)" : ""}`;
    };
    const acctOf = (t) => {
      const want = chosen.get(t.symbol);
      return (d.accounts || []).some((a) => a.account_number === want) ? want : d.trading_account;
    };
    const acctRoom = (number) => (d.accounts || []).find((a) => a.account_number === number) || null;
    const acctOptions = () => (d.accounts || []).map((a) => [a.account_number,
      `${acctName(a.account_number)}${a.available !== null && a.available !== undefined ? ` · ${money(a.available)} available` : ""}`]);
    const acctPicker = (t) => (d.can_choose_account ? h("div", { class: "tk-account" },
      h("label", { class: "label" }, "Account for this subscription"),
      selectInput(acctOptions(), acctOf(t), (v) => { chosen.set(t.symbol, v); paint(); }, { "aria-label": `Account for ${t.symbol}` })) : null);

    function subscribeCard(t) {
      const head = h("div", { class: "tk-top" }, h("div", null, h("div", { class: "tk-symbol" }, t.symbol), h("div", { class: "tk-name" }, t.name || "\u00a0")),
        h("div", { class: "tk-price" }, t.price ? money(t.price) : "", h("span", null, `${num(t.subscribers)} subscribed`)));
      if (!d.connected) {
        return h("div", { class: "card tk-card" }, head,
          h("div", { class: "tk-note" }, `Connect your ${brokerName()} account to subscribe. Your balance is checked first.`),
          h("a", { class: "btn primary", href: "/connect" }, icon("plug"), `Connect ${brokerName()}`));
      }
      const c = closing.get(t.symbol);
      if (c) {
        return h("div", { class: "card tk-card" }, head,
          h("div", { class: "tk-note closing" }, h("span", { class: "spinner" }), h("span", null, h("b", null, `Closing your ${t.symbol} position… `), c.detail)),
          h("div", { class: "btn-row" }, h("button", { class: "btn close-pos", disabled: true }, h("span", { class: "spinner" }), "Closing"),
            c.orderId ? h("button", { class: "btn ghost", onclick: () => showOrder(c.orderId) }, "Order details") : null));
      }
      const account = acctOf(t);
      const room = acctRoom(account);
      const available = room && room.available !== null && room.available !== undefined ? room.available : (d.can_choose_account ? null : d.available);
      const heldHere = d.can_choose_account ? (t.held_by_account || {})[account] : t.held_in_robinhood;
      const whereText = d.can_choose_account ? `your ${brokerName()} account ${acctName(account)}` : `your ${brokerName()} account`;
      if (heldHere) {
        return h("div", { class: "card tk-card" }, head,
          acctPicker(t),
          h("div", { class: "tk-note warn" }, `You already have an open ${t.symbol} position in ${whereText} (${num(heldHere)} shares). Please close the open position to subscribe${d.can_choose_account ? ", or choose another account" : ""}.`),
          h("div", { class: "btn-row" },
            h("button", { class: "btn close-pos", onclick: () => closePosition(t, account, heldHere) }, icon("x"), "Close position"),
            h("a", { class: "btn ghost", href: "/trade" }, "Go to Trade")));
      }
      const input = amountInput("");
      const btn = h("button", { class: "btn primary", type: "submit" }, "Subscribe");
      const err = h("div", { class: "form-error tk-error", role: "alert" });
      const fresh = justClosed.has(t.symbol);
      if (fresh) setTimeout(() => input.focus(), 50);
      const minAmount = t.min_amount || d.min;
      const tooLittle = available !== null && available !== undefined && available < minAmount;
      input.addEventListener("input", () => { err.textContent = ""; });
      return h("form", { class: "card tk-card", onsubmit: async (e) => {
        e.preventDefault();
        err.textContent = "";
        const amount = Number(input.value.replace(/[$₹,\s]/g, ""));
        if (!(amount > 0)) { err.textContent = `Enter the amount, for example ${state.currencySymbol}5000.`; input.focus(); return; }
        if (amount < d.min) { err.textContent = `The minimum subscription is ${money(d.min)}.`; input.focus(); return; }
        if (amount < minAmount) { err.textContent = `${money(amount)} is not enough for one share of ${t.symbol}. Subscribe with at least ${money(minAmount)}.`; input.focus(); return; }
        if (available !== null && available !== undefined && amount > available) {
          err.textContent = `Only ${money(available)} is available to trade in ${whereText}. Please add balance or reduce the subscription size.`; input.focus(); return;
        }
        const ok = await confirmModal({ title: `Subscribe to ${t.symbol} with ${money(amount)}?`,
          text: h("div", null, h("p", null, `On every buy signal ProfitBridge buys ${t.symbol} for about ${money(nextBuy(amount))} (${Math.round((1 - d.buffer) * 100)}% of your subscription) in ${whereText}, and sells those shares there on the sell signal.`),
            h("p", { class: "mt-8" }, "These are real orders with your money. Profit is reinvested, a loss makes the next buy smaller."), h("p", { class: "mt-8 muted" }, "You can pause or unsubscribe at any time.")),
          confirmLabel: `Subscribe to ${t.symbol}` });
        if (!ok) return;
        btn.disabled = true;
        put(clear(btn), h("span", { class: "spinner" }), "Checking balance…");
        try { await api(`/api/auto/${t.symbol}`, { method: "POST", body: { action: "subscribe", amount, account } }); chosen.delete(t.symbol); toast(`Subscribed to ${t.symbol}`); await load(); updateStatus(); }
        catch (ex) { err.textContent = ex.message; btn.disabled = false; put(clear(btn), "Subscribe"); }
      } },
        head,
        fresh ? h("div", { class: "tk-note good" }, icon("check"), h("span", null, h("b", null, "Position closed. "), "Subscribe now.")) : null,
        acctPicker(t),
        h("label", { class: "label" }, "Subscription size"),
        h("div", { class: "amount-row" }, h("span", { class: "amount-prefix" }, state.currencySymbol), input, btn),
        err,
        h("p", { class: "tk-help" }, tooLittle ? h("span", { style: { color: "var(--amber)" } }, `You need at least ${money(minAmount)} available${d.can_choose_account ? " in this account" : ""}. You have ${money(available)}.`)
          : `Minimum ${money(minAmount)}${available !== null && available !== undefined ? ` · up to ${money(available)} available` : ""}. Buys with ${Math.round((1 - d.buffer) * 100)}% of it on each buy signal.`));
    }

    // ---- one-click close of a broker position that blocks subscribing
    const closing = new Map();      // symbol -> { orderId, detail }
    const justClosed = new Set();
    async function closePosition(t, account, heldQty) {
      account = account || d.trading_account;
      heldQty = heldQty || t.held_in_robinhood;
      const ses = marketSession();
      const how = ses.id === "regular_hours" ? "a market order, right now"
        : ses.id === "closed" ? "a market order. The market is closed, so it fills when regular hours open"
        : `a limit order at the current bid (${ses.id === "extended_hours" ? "extended hours" : "24 hour market"}: only limit orders run now)`;
      const ok = await confirmModal({ title: `Close your ${t.symbol} position?`, danger: true,
        text: h("div", null, h("p", null, h("b", null, `Sell all ${num(heldQty)} ${t.symbol} shares${d.can_choose_account ? ` in account ${acctName(account)}` : ""} with ${how}.`)),
          h("p", { class: "mt-8 small muted" }, `${ses.text}.`),
          h("p", { class: "mt-8" }, `This is a real order in your ${brokerName()} account. When it fills you can subscribe.`)),
        confirmLabel: "Close position" });
      if (!ok) return;
      closing.set(t.symbol, { orderId: null, detail: `Sending the order to ${brokerName()}.` });
      paint();
      let r;
      try { r = await api(`/api/auto/${t.symbol}/close-position`, { method: "POST", body: { confirm: "CLOSE", account } }); }
      catch (e) { closing.delete(t.symbol); paint(); toast(e.message, "error", 9000); return; }
      if (r.status === "nothing") { closing.delete(t.symbol); justClosed.add(t.symbol); toast(r.detail); await load(); return; }
      closing.set(t.symbol, { orderId: r.order_id, detail: r.detail });
      paint();
      watchClose(t.symbol, r);
    }
    async function watchClose(symbol, r) {
      for (let i = 0; i < 240 && state.route === "auto"; i++) {
        await sleep(i < 40 ? 1500 : 5000);
        let o;
        try { o = await api(`/api/orders/${r.order_id}`); } catch (e) { continue; }
        if (o.status === "filled") {
          closing.delete(symbol);
          justClosed.add(symbol);
          toast(r.left ? `${symbol}: sold ${num(o.filled_qty)} at ${money(o.avg_price)}. ${num(r.left)} fractional share(s) are left; sell them in regular hours.`
            : `${symbol} position closed at ${money(o.avg_price)}. You can subscribe now.`, "success", 7000);
          for (let k = 0; k < 4; k++) {          // the broker may need a moment to show the position as gone
            await load();
            const row = d.tickers.find((x) => x.symbol === symbol);
            if (!row || !(d.can_choose_account ? (row.held_by_account || {})[acctOf(row)] : row.held_in_robinhood) || r.left) break;
            await sleep(2000);
          }
          return;
        }
        if (TERMINAL.includes(o.status)) {
          closing.delete(symbol); paint();
          toast(`${symbol} was not closed: ${String(o.status).replace(/_/g, " ")}${o.error ? `. ${o.error}` : ""}`, "error", 9000);
          return;
        }
        const c = closing.get(symbol);
        if (c && o.status === "partially_filled") { c.detail = `Sold ${fillText(o)} so far.`; paint(); }
      }
    }

    function subCard(t) {
      const s = t.subscription;
      const [label, tone] = s.active ? SUB_STATE[s.state] || [s.state, "tone-gray"] : ["Paused", "tone-amber"];
      const holding = s.state === "long" || s.state === "selling";
      const changeAmount = async () => {
        const input = amountInput(String(s.capital_start));
        const ok = await confirmModal({ title: `New subscription size for ${t.symbol}`, text: h("div", null,
          h("p", null, "This starts the count again from the new size. Profit so far is not kept in the count."),
          h("div", { class: "amount-row mt-12" }, h("span", { class: "amount-prefix" }, state.currencySymbol), input),
          h("p", { class: "mt-8 muted small" }, `Minimum ${money(t.min_amount || d.min)}. Your ${brokerName()} balance is checked.`)), confirmLabel: "Save size" });
        if (ok) act(t.symbol, { action: "amount", amount: input.value.replace(/[$,\s]/g, "") }, "Subscription size saved");
      };
      const changeAccount = async () => {
        const pick = selectInput(acctOptions(), s.account || d.trading_account, () => {}, { "aria-label": `Account for ${t.symbol}` });
        const ok = await confirmModal({ title: `Account for your ${t.symbol} subscription`, text: h("div", null,
          h("p", null, `Every buy and sell for ${t.symbol} goes to the account you choose here. The subscription keeps its ${money(s.capital)}; that money has to be available in the new account.`),
          h("div", { class: "mt-12" }, pick)), confirmLabel: "Use this account" });
        if (ok && pick.value !== s.account) act(t.symbol, { action: "account", account: pick.value }, `${t.symbol} now trades in ${acctName(pick.value)}`);
      };
      const stop = async () => {
        const ok = await confirmModal({ title: `Unsubscribe from ${t.symbol}?`, danger: holding,
          text: holding ? `You hold ${num(s.qty)} ${t.symbol} through this subscription. The shares stay in your ${brokerName()} account and ProfitBridge will not sell them. Sell them yourself on the Trade page if you want.`
            : "No more orders for this ticker. You can subscribe again later.", confirmLabel: "Unsubscribe" });
        if (ok) act(t.symbol, { action: "unsubscribe", keep_shares: true }, `Unsubscribed from ${t.symbol}`);
      };
      return h("div", { class: `card tk-card following ${s.active ? "" : "paused"}` },
        h("div", { class: "tk-top" }, h("div", null, h("div", { class: "tk-symbol" }, t.symbol), h("div", { class: "tk-name" }, t.name || " ")),
          h("span", { class: `badge ${tone}` }, holding && s.active ? `Holding ${num(s.qty)}` : label)),
        h("div", { class: "tk-money" },
          h("div", null, h("span", null, "Money now"), h("b", null, money(s.capital))),
          h("div", null, h("span", null, "Profit"), h("b", { class: `num-${toneOf(s.profit)}` }, signedMoney(s.profit), h("small", null, ` ${signedPct(s.profit_pct)}`)))),
        h("div", { class: "tk-facts" },
          h("div", null, h("span", null, "Subscribed with"), h("b", null, money(s.capital_start))),
          h("div", null, h("span", null, holding ? "In shares" : "Next buy"), h("b", null, holding ? `${money(s.cost)}` : `≈ ${money(nextBuy(s.capital))}`)),
          h("div", null, h("span", null, "Trades"), h("b", null, s.trades ? `${num(s.trades)} · ${num(s.wins)} won` : "None yet"))),
        s.account && (d.can_choose_account || s.account !== d.trading_account)
          ? h("div", { class: "tk-acct" }, icon("shield"), h("span", null, "Trades in account ", h("b", null, acctName(s.account)))) : null,
        s.last_note ? h("div", { class: "tk-note" }, s.last_note) : null,
        h("div", { class: "btn-row tk-actions" },
          h("button", { class: "btn sm", onclick: () => act(t.symbol, { action: s.active ? "pause" : "resume" }, s.active ? `${t.symbol} paused` : `${t.symbol} resumed`) },
            icon(s.active ? "pause" : "play"), s.active ? "Pause" : "Resume"),
          s.state === "flat" ? h("button", { class: "btn sm", onclick: changeAmount }, "Change size") : null,
          s.state === "flat" && d.can_choose_account ? h("button", { class: "btn sm", onclick: changeAccount }, "Change account") : null,
          h("button", { class: "btn sm ghost", style: { color: "var(--red)" }, onclick: stop }, "Unsubscribe")),
        !t.enabled ? h("div", { class: "tk-note warn" }, "The admin turned this ticker off: no new buys, but the next sell signal still sells.") : null);
    }

    function paint() {
      const following = d.tickers.filter((t) => t.subscription);
      const open = d.tickers.filter((t) => !t.subscription);
      const capital = following.reduce((a, t) => a + t.subscription.capital, 0);
      const profit = following.reduce((a, t) => a + t.subscription.profit, 0);
      const start = following.reduce((a, t) => a + t.subscription.capital_start, 0);
      put(clear(box),
        !d.connected ? h("div", { class: "banner amber" }, icon("plug"), h("div", { class: "grow" }, h("b", null, `${brokerName()} is not connected. `), h("span", { class: "text" }, "Connect your account first. Your balance is checked before you subscribe.")),
          h("a", { class: "btn sm", href: "/connect" }, "Connect")) : null,
        d.paused ? h("div", { class: "banner amber" }, icon("pause"), h("div", { class: "grow" }, h("b", null, "Auto trading is paused. "), h("span", { class: "text" }, "Signals are skipped for your account until you resume.")),
          h("button", { class: "btn sm", onclick: togglePause }, icon("play"), "Resume")) : null,
        d.room_error ? h("div", { class: "banner amber" }, icon("alert"), h("div", { class: "grow text" }, `Your ${brokerName()} balance could not be read: ${d.room_error}`)) : null,
        d.connected ? h("div", { class: "stat-grid" },
          h("div", { class: "stat-tile card" }, h("span", { "data-tip": d.reserved ? `Buying power ${money(d.buying_power)} minus ${money(d.reserved)} set aside for your subscriptions` : `Buying power in your ${brokerName()} trading account` }, d.can_choose_account ? `Available in ${acctName(d.trading_account)}` : "Available to subscribe"),
            h("b", null, d.available === null || d.available === undefined ? "—" : money(d.available))),
          h("div", { class: "stat-tile card" }, h("span", null, "Subscriptions"), h("b", null, `${num(following.length)}`)),
          h("div", { class: "stat-tile card" }, h("span", null, "Subscribed with"), h("b", null, money(start))),
          h("div", { class: "stat-tile card" }, h("span", null, "Money now"), h("b", null, money(capital))),
          h("div", { class: "stat-tile card" }, h("span", null, "Profit"), h("b", { class: `num-${toneOf(profit)}` }, `${signedMoney(profit)} ${start ? signedPct((profit / start) * 100) : ""}`))) : null,
        following.length ? h("h2", { class: "sec-title" }, "Your subscriptions") : null,
        following.length ? h("div", { class: "tk-grid" }, following.map(subCard)) : null,
        h("h2", { class: "sec-title" }, following.length ? "More tickers" : "Choose a ticker to subscribe"),
        open.length ? h("div", { class: "tk-grid" }, open.map(subscribeCard))
          : emptyState(d.tickers.length ? "You are subscribed to every ticker" : "No tickers yet", d.tickers.length ? null : "The admin has not added any tickers yet.", "activity"),
        h("div", { class: "section-gap" }, card("Recent signals in your account", "What happened with each buy and sell signal", h("div", { class: "card-body flush" },
          d.history.length ? h("div", { class: "feed" }, d.history.map((r) => h("div", { class: "feed-item static" },
            h("span", { class: `feed-icon ${r.status === "placed" ? "tone-green" : r.status === "failed" ? "tone-red" : "tone-gray"}` }, icon(r.status === "placed" ? "check" : r.status === "failed" ? "close" : "info")),
            h("div", { class: "feed-main" }, h("b", null, `${String(r.side).toUpperCase()} ${r.symbol}`), h("span", null, r.detail || "")),
            h("div", { class: "feed-side" }, h("span", { class: `badge ${r.status === "placed" ? "tone-green" : r.status === "failed" ? "tone-red" : "tone-gray"}` }, r.status === "placed" ? "Order sent" : r.status === "failed" ? "Failed" : "Skipped"),
              h("time", null, fmtTime(r.ts))))))
            : emptyState("No signals yet", "Buy and sell signals for your subscriptions appear here.", "clock")))));
    }
    const intro = h("p");
    put(clear(root), h("div", { class: "page-head" }, h("div", null, intro)), box);
    await load();
    intro.textContent = `Subscribe to a ticker with the amount you want to invest (at least ${moneyRound(d ? d.min : state.minInvest)}). `
      + `On a buy signal ProfitBridge buys it in your ${brokerName()} account, on a sell signal it sells. `
      + "Profit is reinvested, and a little is kept back on every buy.";
    state.onChange = () => load();
    addTimer(() => { if (!document.hidden) load(); }, 30000);
  };

  // ---------------------------------------------------------------- Tickers (administrator)
  RENDER.tickers = async (root) => {
    let d = null, sig = null, sigPage = 1;
    const tickerBox = h("div"), signalBox = h("div"), hookBox = h("div");
    async function load() {
      try { [d, sig] = await Promise.all([api("/api/admin/tickers"), api(`/api/admin/signals?page=${sigPage}&size=15`)]); }
      catch (e) { if (!d) put(clear(root), errorBox(e)); return; }
      paint();
    }
    const call = async (path, body, done) => {
      try { await api(path, { method: "POST", body }); if (done) toast(done); await load(); }
      catch (e) { toast(e.message, "error", 7000); }
    };
    const sendSignal = async (t, side) => {
      const ok = await confirmModal({ title: `Send a ${side.toUpperCase()} signal for ${t.symbol}?`, danger: true, typeToConfirm: "SEND",
        text: `This works like a TradingView alert: real ${side} orders in the accounts of all ${num(t.active)} active subscribers of ${t.symbol}.`, confirmLabel: `Send ${side}` });
      if (ok) call("/api/admin/signals/send", { ticker: t.symbol, side, confirm: "SEND" }, `${side.toUpperCase()} signal sent for ${t.symbol}`);
    };

    function paintHook() {
      const secretText = h("span", null, "••••••••••••••••••••••");
      let shown = false;
      const reveal = async () => {
        if (shown) { secretText.textContent = "••••••••••••••••••••••"; shown = false; return; }
        try { secretText.textContent = (await api("/api/admin/signal-secret")).secret; shown = true; } catch (e) { toast(e.message, "error"); }
      };
      const msgTabs = h("div", { class: "msg-list" }, d.messages.map((m) => h("div", { class: "msg-item" },
        h("div", { class: "flex between" }, h("b", null, m.name), h("button", { class: "btn sm ghost", onclick: () => copyText(JSON.stringify(m.body, null, 2), "Message copied") }, icon("copy"), "Copy")),
        h("pre", { class: "json" }, JSON.stringify({ ...m.body, secret: "••••• (copied in full)" }, null, 2)))));
      const bufferInput = h("input", { class: "input", type: "number", min: "0", max: "50", step: "0.5", value: String(Math.round(d.buffer * 1000) / 10), style: { width: "90px" } });
      const holidayInput = h("input", { class: "input", placeholder: "2027-01-26, 2027-03-29", value: (d.nse_holidays || []).join(", "), style: { minWidth: "260px" } });
      put(clear(hookBox), card("TradingView alerts", "One alert per ticker. ProfitBridge trades it for everyone subscribed to that ticker", h("div", { class: "card-body" },
        !d.public_url_set && IS_LOCAL ? h("div", { class: "banner amber" }, icon("alert"), h("div", { class: "grow text" }, "Start the tunnel on the Setup guide page (or set your public address) so TradingView can reach ProfitBridge."),
          h("a", { class: "btn sm", href: "/setup" }, "Setup guide")) : null,
        h("div", { class: "setting-row" }, h("div", { class: "info" }, h("b", null, "Webhook URL"), h("span", null, "TradingView alert → Notifications → Webhook URL.")),
          h("div", { class: "control" }, h("div", { class: "copy-box", style: { width: "100%" } }, h("span", null, hookUrl(d.webhook_url)),
            h("button", { class: "btn sm ghost icon", title: "Copy", onclick: () => copyText(hookUrl(d.webhook_url), "Webhook URL copied") }, icon("copy"))))),
        h("div", { class: "setting-row" }, h("div", { class: "info" }, h("b", null, "Signal secret"), h("span", null, "Part of every alert message. Keep it private.")),
          h("div", { class: "control", style: { gap: "8px", flexWrap: "wrap", justifyContent: "flex-end" } }, h("div", { class: "copy-box" }, secretText,
            h("button", { class: "btn sm ghost icon", title: "Show", onclick: reveal }, icon("eye")),
            h("button", { class: "btn sm ghost icon", title: "Copy", onclick: async () => { try { copyText((await api("/api/admin/signal-secret")).secret, "Secret copied"); } catch (e) { toast(e.message, "error"); } } }, icon("copy"))),
            h("button", { class: "btn sm", onclick: async () => {
              if (!(await confirmModal({ title: "Make a new signal secret?", text: "Every TradingView alert stops working until you paste the new message into it.", confirmLabel: "Make new secret", danger: true }))) return;
              call("/api/admin/signal-secret", {}, "New secret saved. Update your TradingView alerts.");
            } }, icon("key"), "New secret"))),
        h("div", { class: "setting-row" }, h("div", { class: "info" }, h("b", null, "Kept back on every buy"),
          h("span", null, `Each buy uses ${Math.round((1 - d.buffer) * 1000) / 10}% of a subscriber's money, so a moving price never needs more than they have.`)),
          h("div", { class: "control", style: { gap: "8px" } }, bufferInput, h("span", { class: "muted" }, "%"),
            h("button", { class: "btn sm", onclick: () => call("/api/admin/signal-settings", { buffer: Number(bufferInput.value) }, "Saved") }, "Save"))),
        h("div", { class: "setting-row" }, h("div", { class: "info" }, h("b", null, "Market hours now"),
          h("span", null, "A signal that arrives while a market is closed is recorded and skipped for that market.")),
          h("div", { class: "control", style: { gap: "10px", flexWrap: "wrap", justifyContent: "flex-end" } },
            h("span", { class: `badge ${d.sessions.US === "closed" ? "tone-gray" : "tone-green"}` }, `US ${String(d.sessions.US).replace(/_/g, " ")}`),
            h("span", { class: `badge ${d.sessions.IN === "closed" ? "tone-gray" : "tone-green"}` }, `India ${String(d.sessions.IN).replace(/_/g, " ")}`))),
        h("div", { class: "setting-row" }, h("div", { class: "info" }, h("b", null, "NSE / BSE holidays"),
          h("span", null, "Dates the Indian market is shut, as YYYY-MM-DD, separated by commas. Weekends are handled already.")),
          h("div", { class: "control", style: { gap: "8px", flexWrap: "wrap", justifyContent: "flex-end" } }, holidayInput,
            h("button", { class: "btn sm", onclick: () => call("/api/admin/signal-settings", { nse_holidays: holidayInput.value }, "Holiday list saved") }, "Save"))),
        h("div", { class: "label mt-12" }, "Alert message"),
        h("p", { class: "small muted", style: { margin: "4px 0 10px" } }, "Paste one of these into the alert's Message box. {{ticker}} must be a ticker from the list below."),
        msgTabs)));
    }

    const MARKET_NAME = { US: "US · Robinhood", IN: "India · Groww" };
    // ---- add a ticker: checked with the broker of its market while typing, name filled in by itself
    const market = selectInput([["US", "US · Robinhood"], ["IN", "India · Groww"]], state.market,
      () => { verified = null; addBtn.disabled = true; lookup(); }, { "aria-label": "Market", style: { maxWidth: "170px" } });
    const sym = h("input", { class: "input", placeholder: "SOXL", autocomplete: "off", spellcheck: "false", maxlength: "24", style: { textTransform: "uppercase", maxWidth: "170px" }, "aria-label": "Ticker" });
    const name = h("input", { class: "input", placeholder: "Full name, filled in from the broker", maxlength: "80", "aria-label": "Name" });
    const addBtn = h("button", { class: "btn primary", type: "submit", disabled: true }, icon("check"), "Add ticker");
    const check = h("div", { class: "ticker-check", "aria-live": "polite" });
    let nameAuto = true, verified = null, lookupTimer = 0, lookupSeq = 0;
    name.addEventListener("input", () => { nameAuto = !name.value.trim(); });
    function setCheck(kind, ...content) { check.className = `ticker-check ${kind}`; put(clear(check), ...content); }
    const marketBroker = () => (market.value === "IN" ? "Groww" : "Robinhood");
    async function lookup() {
      const value = sym.value.trim().toUpperCase();
      verified = null; addBtn.disabled = true;
      if (!value) { setCheck(""); if (nameAuto) name.value = ""; return; }
      const mine = ++lookupSeq;
      setCheck("busy", h("span", { class: "spinner" }), `Checking ${value} with ${marketBroker()}…`);
      try {
        const r = await api(`/api/admin/tickers/lookup?symbol=${encodeURIComponent(value)}&market=${encodeURIComponent(market.value)}`);
        if (mine !== lookupSeq) return;
        if (nameAuto) name.value = r.name || "";
        if (r.in_list) { setCheck("bad", icon("info"), `${r.symbol} is already in the list.`); return; }
        if (r.tradable === false) { setCheck("bad", icon("x"), `${r.symbol}${r.name ? ` (${r.name})` : ""} cannot be traded on ${marketBroker()}.`); return; }
        verified = r.symbol; addBtn.disabled = false;
        if (r.checked === false) {
          setCheck("warn", icon("info"), h("span", null, h("b", null, r.symbol), ` · added for the ${MARKET_NAME[market.value]} market without a check, because your own account trades the ${MARKET_NAME[state.market]} market.`));
          return;
        }
        setCheck("good", icon("check"), h("span", null, h("b", null, r.symbol), r.name ? ` · ${r.name}` : ` · ${marketBroker()} gives no name for it`, r.price ? ` · ${money(r.price)}` : ""));
      } catch (e) {
        if (mine !== lookupSeq) return;
        if (nameAuto) name.value = "";
        setCheck("bad", icon("x"), e.message);
      }
    }
    sym.addEventListener("input", () => { clearTimeout(lookupTimer); verified = null; addBtn.disabled = true; lookupTimer = setTimeout(lookup, 450); });
    const addForm = h("form", { class: "add-row", onsubmit: async (e) => {
      e.preventDefault();
      if (!sym.value.trim()) { sym.focus(); return; }
      if (verified !== sym.value.trim().toUpperCase()) { clearTimeout(lookupTimer); await lookup(); if (!verified) return; }
      addBtn.disabled = true;
      try {
        const r = await api("/api/admin/tickers", { method: "POST", body: { symbol: verified, name: name.value, market: market.value } });
        toast(`${r.added.symbol} added${r.added.name ? `: ${r.added.name}` : ""}`);
        sym.value = ""; name.value = ""; nameAuto = true; verified = null; setCheck("");
        await load();
        sym.focus();
      } catch (ex) { toast(ex.message, "error", 7000); addBtn.disabled = false; }
    } }, market, sym, name, addBtn);
    const addBox = h("div", { class: "card-body" }, addForm, check);

    // tickers added before names were filled in: ask Robinhood once
    let namesFilled = false;
    async function fillMissingNames() {
      if (namesFilled) return;
      namesFilled = true;
      const missing = d.tickers.filter((t) => !t.name && (t.market || "US") === state.market);
      let changed = false;
      for (const t of missing) {
        try {
          const r = await api(`/api/admin/tickers/lookup?symbol=${encodeURIComponent(t.symbol)}&market=${encodeURIComponent(t.market || "US")}`);
          if (r.name) { await api(`/api/admin/tickers/${t.symbol}`, { method: "POST", body: { name: r.name } }); changed = true; }
        } catch (e) { /* leave it without a name */ }
      }
      if (changed) load();
    }

    function paintTickers() {
      put(clear(tickerBox), card("Tickers", `${d.tickers.length} in the list · everyone can subscribe to the ones that are on`, h("div", null,
        addBox,
        h("div", { class: "card-body flush" }, dataTable({ rows: d.tickers, empty: emptyState("No tickers yet", "Add the tickers your TradingView strategy trades.", "activity"), columns: [
          { label: "Ticker", render: (t) => [h("b", null, t.symbol), h("div", { class: "sub" }, t.name || "")] },
          { label: "Market", render: (t) => h("span", { class: `badge ${(t.market || "US") === "IN" ? "tone-amber" : "tone-blue"}` }, MARKET_NAME[t.market || "US"]) },
          { label: "Subscribers", cls: "num", render: (t) => [num(t.subscribers), t.subscribers !== t.active ? h("div", { class: "sub" }, `${num(t.active)} active`) : null] },
          { label: "Holding now", cls: "num", render: (t) => num(t.holding) },
          { label: "Money subscribed", cls: "num", render: (t) => `${(t.market || "US") === "IN" ? "₹" : "$"}${Number(t.capital || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` },
          { label: "Last signal", render: (t) => (t.last_signal ? rel(t.last_signal) : h("span", { class: "muted" }, "None yet")) },
          { label: "On", render: (t) => switchInput(t.enabled, (v) => call(`/api/admin/tickers/${t.symbol}`, { enabled: v }, v ? `${t.symbol} is on` : `${t.symbol} is off: no new buys`), `${t.symbol} on`) },
          { label: "", cls: "num", render: (t) => h("div", { class: "btn-row", style: { justifyContent: "flex-end", flexWrap: "nowrap" } },
            h("button", { class: "btn sm", title: "Send a buy signal by hand", onclick: () => sendSignal(t, "buy") }, "Buy"),
            h("button", { class: "btn sm", title: "Send a sell signal by hand", onclick: () => sendSignal(t, "sell") }, "Sell"),
            h("button", { class: "btn sm ghost icon", title: "Remove ticker", "aria-label": `Remove ${t.symbol}`, onclick: async () => {
              if (await confirmModal({ title: `Remove ${t.symbol}?`, text: `${num(t.subscribers)} subscriber(s) are unsubscribed. Removing is not possible while someone holds it.`, confirmLabel: "Remove", danger: true }))
                call(`/api/admin/tickers/${t.symbol}/delete`, {}, `${t.symbol} removed`);
            } }, icon("x"))) },
        ] })))));
    }

    function paintSignals() {
      const tone = (x) => (["rejected", "missed", "error"].includes(x.status) ? "tone-red" : x.status === "ignored" ? "tone-gray" : x.failed ? "tone-amber" : x.status === "received" ? "tone-blue" : "tone-green");
      put(clear(signalBox), card("Signals", "Every alert TradingView sent and what happened", h("div", { class: "card-body flush" },
        dataTable({ rows: sig.items, onRow: (x) => showSignal(x.id), empty: emptyState("No signals yet", "Signals appear here the moment TradingView sends them.", "clock"), columns: [
          { label: "Time", render: (x) => fmtTime(x.ts) },
          { label: "Signal", render: (x) => (x.symbol ? [sideCell(x.side), ` ${x.symbol}`] : "Unreadable") },
          { label: "Result", render: (x) => h("span", { class: `badge ${tone(x)}` }, x.status === "done" ? (x.failed ? "Some failed" : "Done") : x.status === "received" ? "Working…" : x.status[0].toUpperCase() + x.status.slice(1)) },
          { label: "Accounts", render: (x) => x.detail || "" },
        ] }),
        sig.pages > 1 ? h("div", { class: "table-foot" }, h("span", null, `Page ${sig.page} of ${sig.pages}`), h("div", { class: "btn-row" },
          h("button", { class: "btn sm", disabled: sigPage <= 1, onclick: () => { sigPage--; load(); } }, "Newer"),
          h("button", { class: "btn sm", disabled: sigPage >= sig.pages, onclick: () => { sigPage++; load(); } }, "Older"))) : null)));
    }

    function showSignal(id) {
      openDrawer(`Signal #${id}`, "What happened in each account", async () => {
        const x = await api(`/api/admin/signals/${id}`);
        const tone = (s) => (s === "placed" ? "tone-green" : s === "failed" ? "tone-red" : "tone-gray");
        return [
          h("div", { class: "drawer-section" }, kv([["Received", `${fmtFull(x.ts)} (${rel(x.ts)})`], ["Signal", x.symbol ? [sideCell(x.side), ` ${x.symbol}`] : "—"],
            ["Price in alert", x.price ? money(x.price) : null], ["From", x.ip], ["Result", x.detail]])),
          h("div", { class: "drawer-section" }, h("h4", null, "Accounts"), dataTable({ compact: true, rows: x.results, empty: h("div", { class: "muted small" }, "Nobody was subscribed to this ticker."), columns: [
            { label: "Person", render: (r) => [h("b", null, r.name || (r.email || "").split("@")[0]), h("div", { class: "sub" }, r.email || `Account ${r.user_id}`)] },
            { label: "Result", render: (r) => h("span", { class: `badge ${tone(r.status)}` }, r.status === "placed" ? "Order sent" : r.status[0].toUpperCase() + r.status.slice(1)) },
            { label: "Details", render: (r) => r.detail || "" },
          ] })),
          x.payload ? h("div", { class: "drawer-section" }, h("h4", null, "Alert message (secret removed)"), jsonView(x.payload)) : null,
        ];
      });
    }

    function paint() { paintHook(); paintTickers(); paintSignals(); fillMissingNames(); }
    put(clear(root), h("div", { class: "page-head" }, h("div", null, h("p", null,
      "Add the tickers your TradingView strategy trades. A ticker belongs to one market: US tickers are traded through Robinhood, "
      + "Indian tickers through Groww, and only people in that country can subscribe to them."))),
      tickerBox, h("div", { class: "grid two section-gap", style: { alignItems: "start" } }, signalBox, hookBox));
    await load();
    state.onChange = () => load();
  };

  // ---------------------------------------------------------------- Users (administrator)
  // ---- Users (administrator): the list, and for each person everything that helps to know who it is
  // What a browser says about itself, in a few words: "Chrome 131 on Windows".
  function uaText(ua) {
    ua = String(ua || "");
    if (!ua) return "";
    const m = (re) => { const x = ua.match(re); return x ? x[1] : ""; };
    let browser = "";
    if (/bot|crawl|spider|curl|wget|python|httpx|headless|postman|okhttp|go-http/i.test(ua)) browser = "A script or bot";
    else if (/Edg\//.test(ua)) browser = `Edge ${m(/Edg\/(\d+)/)}`;
    else if (/OPR\//.test(ua)) browser = `Opera ${m(/OPR\/(\d+)/)}`;
    else if (/SamsungBrowser\//.test(ua)) browser = `Samsung Internet ${m(/SamsungBrowser\/(\d+)/)}`;
    else if (/Firefox\//.test(ua)) browser = `Firefox ${m(/Firefox\/(\d+)/)}`;
    else if (/CriOS\//.test(ua)) browser = `Chrome ${m(/CriOS\/(\d+)/)}`;
    else if (/Chrome\//.test(ua)) browser = `Chrome ${m(/Chrome\/(\d+)/)}`;
    else if (/Safari\//.test(ua)) browser = `Safari ${m(/Version\/(\d+)/)}`;
    let os = "";
    if (/Windows NT 10/.test(ua)) os = "Windows";
    else if (/Windows/.test(ua)) os = "Windows (old)";
    else if (/iPhone/.test(ua)) os = "iPhone";
    else if (/iPad/.test(ua)) os = "iPad";
    else if (/Android/.test(ua)) os = `Android ${m(/Android (\d+)/)}`.trim();
    else if (/Mac OS X/.test(ua)) os = "Mac";
    else if (/CrOS/.test(ua)) os = "Chromebook";
    else if (/Linux/.test(ua)) os = "Linux";
    const text = [browser.trim(), os].filter(Boolean).join(" on ");
    return text || ua.slice(0, 60);
  }
  const uaCell = (ua) => (ua ? h("span", { title: ua }, uaText(ua)) : null);
  const privateIp = (ip) => /^(127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|::1$|localhost$|dashboard$)/.test(String(ip || ""));
  // An address, with a link that shows where in the world it is (opens a lookup site in a new tab).
  const ipCell = (ip) => (!ip ? null : h("span", { class: "ip-cell" }, h("span", { class: "mono" }, ip),
    privateIp(ip) ? h("span", { class: "muted small" }, " this network")
      : h("a", { class: "small", href: `https://ipinfo.io/${encodeURIComponent(ip)}`, target: "_blank", rel: "noopener noreferrer", title: "Country, city and provider of this address" }, "Where is this?")));
  const EVENT_WORDS = { signup: ["Created the account", "tone-indigo"], login: ["Signed in", "tone-green"], login_failed: ["Sign-in failed", "tone-red"],
    logout: ["Signed out", "tone-gray"], password: ["Changed the password", "tone-amber"], admin: ["Changed by an administrator", "tone-amber"] };

  RENDER.users = async (root) => {
    if (state.userDetail) return showUser(root, state.userDetail);
    const d = await api("/api/admin/users");
    const change = async (u, body, done) => {
      try { await api(`/api/admin/users/${u.id}`, { method: "POST", body }); toast(done); route(); }
      catch (e) { toast(e.message, "error"); }
    };
    const open = (u) => { state.userDetail = u.id; route(); };
    const signupSwitch = switchInput(!!d.signup_allowed, async (v, input) => {
      try { await api("/api/settings", { method: "POST", body: { values: { ALLOW_SIGNUP: v } } }); toast(v ? "Anyone can create an account" : "New accounts are turned off"); }
      catch (e) { input.checked = !v; toast(e.message, "error"); }
    }, "Allow new accounts");
    put(clear(root),
      h("div", { class: "page-head" }, h("div", null, h("p", null, "Everyone with an account. Click a person to see who they are: where they signed up and sign in from, their browser, what they connected and everything they did."))),
      card("New accounts", null, h("div", { class: "card-body" },
        h("div", { class: "setting-row" }, h("div", { class: "info" }, h("b", null, "Allow new accounts"), h("span", null, "On: anyone who can open this app can create an account on the sign-in page.")),
          h("div", { class: "control" }, signupSwitch)))),
      h("div", { class: "section-gap" }, card("Accounts", `${d.users.length} in total`, h("div", { class: "card-body flush" }, dataTable({ rows: d.users, onRow: open, columns: [
        { label: "Person", render: (u) => [h("b", null, u.name || u.email.split("@")[0]), h("div", { class: "sub" }, u.email)] },
        { label: "Role", render: (u) => h("span", { class: `badge ${u.is_admin ? "tone-indigo" : "tone-gray"}` }, u.is_admin ? "Administrator" : "Member") },
        { label: "Broker", render: (u) => [h("span", { class: `badge ${u.broker_connected ? "tone-green" : "tone-gray"}` }, u.broker_connected ? `${u.broker_label} connected` : "Not connected"),
          u.subscriptions ? h("div", { class: "sub" }, `${u.subscriptions} subscription${u.subscriptions === 1 ? "" : "s"}`) : null] },
        { label: "Status", render: (u) => h("span", { class: `badge ${u.disabled ? "tone-red" : "tone-green"}` }, u.disabled ? "Turned off" : "Active") },
        { label: "Joined", render: (u) => h("span", { class: "nowrap" }, fmtTime(u.created_at)) },
        { label: "Last seen", cls: "nowrap", render: (u) => [u.last_seen_at ? rel(u.last_seen_at) : (u.last_login_at ? rel(u.last_login_at) : "Never"),
          u.last_ip ? h("div", { class: "sub mono" }, u.last_ip) : null] },
        { label: "", cls: "num", render: (u) => h("div", { class: "btn-row user-actions", onclick: (e) => e.stopPropagation() },
          h("button", { class: "btn sm", onclick: () => open(u) }, icon("eye"), "Details"),
          u.id === d.me ? h("span", { class: "muted small" }, "This is you") : [
          h("button", { class: "btn sm", onclick: async () => {
            if (!u.is_admin && !(await confirmModal({ title: `Make ${u.email} an administrator?`, text: "Administrators can see the user list, turn accounts off and change server settings. They cannot see other people's portfolios.", confirmLabel: "Make administrator" }))) return;
            change(u, { is_admin: !u.is_admin }, u.is_admin ? "Administrator rights removed" : "Now an administrator");
          } }, u.is_admin ? "Remove admin" : "Make admin"),
          h("button", { class: `btn sm ${u.disabled ? "" : "close-pos"}`, onclick: async () => {
            if (!u.disabled && !(await confirmModal({ title: `Turn off ${u.email}?`, text: "This person is signed out and cannot sign in. Their TradingView alerts are refused. Their data is kept and nothing is changed at Robinhood.", confirmLabel: "Turn off account", danger: true }))) return;
            change(u, { disabled: !u.disabled }, u.disabled ? "Account turned on" : "Account turned off");
          } }, u.disabled ? "Turn on" : "Turn off")]) },
      ] })))));
  };

  // One person: who they are, where they come from and what they did.
  async function showUser(root, id) {
    const back = () => { state.userDetail = null; route(); };
    let d;
    try { d = await api(`/api/admin/users/${id}`); }
    catch (e) { put(clear(root), h("button", { class: "btn sm", onclick: back }, "← All accounts"), errorBox(e)); return; }
    const u = d.user;
    const b = d.broker || {};
    const failed = (d.event_counts || {}).login_failed || 0;
    const logins = (d.event_counts || {}).login || 0;
    const domain = String(u.email).split("@")[1] || "";
    const rhWays = (b.robinhood || []).map((w) => (w === "login" ? "email and password" : "Agentic"));
    const connection = b.groww && b.country === "IN" ? "Groww connected" : rhWays.length ? `Robinhood connected (${rhWays.join(" + ")})` : "Nothing connected";
    const orderTotal = Object.values(d.orders || {}).reduce((a, n) => a + n, 0);
    const liveOrders = Object.entries(d.orders || {}).filter(([k]) => k.startsWith("live:")).reduce((a, [, n]) => a + n, 0);
    const sr = d.signal_results || {};
    const noAddresses = !(d.addresses || []).length;

    const who = card("Who this is", null, h("div", { class: "card-body" }, kv([
      ["Email", h("span", null, h("span", { class: "mono" }, u.email), " ", h("button", { class: "btn sm ghost", onclick: () => copyText(u.email, "Email copied") }, icon("copy")))],
      ["Email provider", domain ? h("a", { href: `https://${domain}`, target: "_blank", rel: "noopener noreferrer" }, domain) : null],
      ["Name given", u.name || null],
      ["Joined", `${fmtFull(u.created_at)} (${rel(u.created_at)})`],
      ["Signed up from", u.signup_ip ? ipCell(u.signup_ip) : h("span", { class: "muted" }, "Not recorded (the account is older than this feature)")],
      ["Signed up with", u.signup_agent ? uaCell(u.signup_agent) : null],
      ["Last sign-in", u.last_login_at ? `${fmtFull(u.last_login_at)} (${rel(u.last_login_at)})` : "Never"],
      ["Last seen", d.last_seen_at ? `${fmtFull(d.last_seen_at)} (${rel(d.last_seen_at)})` : h("span", { class: "muted" }, "Not signed in on any browser right now")],
      ["Signed in on", `${d.sessions.length} browser${d.sessions.length === 1 ? "" : "s"} right now`],
      ["Sign-ins recorded", logins || failed ? `${logins} successful, ${failed} failed` : null],
    ], true)));

    const doing = card("What they set up", null, h("div", { class: "card-body" }, kv([
      ["Country", b.country_chosen ? `${b.country_label} (${b.broker_label})` : h("span", { class: "muted" }, "Not chosen yet (stopped at the first screen)")],
      ["Broker", connection],
      ["Trading account", d.trading_account ? h("span", { class: "mono" }, `${acctShort(d.trading_account)}`) : null],
      ["Subscriptions", d.subscriptions.length ? d.subscriptions.map((x) => x.symbol).join(", ") : "None"],
      ["Signals traded for them", sr.placed || sr.skipped || sr.failed ? `${sr.placed || 0} placed, ${sr.skipped || 0} skipped, ${sr.failed || 0} failed` : "None"],
      ["Orders", orderTotal ? `${orderTotal} in total, ${liveOrders} live` : "None"],
      ["Auto trading", d.trading_paused ? "Paused by them" : null],
      ["First activity", d.first_activity ? fmtFull(d.first_activity) : null],
      ["Latest activity", d.last_activity ? `${fmtFull(d.last_activity)} (${rel(d.last_activity)})` : null],
    ], true)));

    const addresses = card("Addresses", "Every internet address this account was seen from", h("div", { class: "card-body flush" },
      dataTable({ rows: d.addresses, empty: emptyState("No address recorded yet", "This account has not signed in since ProfitBridge started keeping addresses. The next sign-in appears here.", "globe"), columns: [
        { label: "Address", render: (x) => ipCell(x.ip) },
        { label: "Used for", render: (x) => x.used_for.join(", ") },
        { label: "Times", cls: "num", render: (x) => num(x.times) },
        { label: "First seen", render: (x) => (x.first ? fmtTime(x.first) : null) },
        { label: "Last seen", render: (x) => (x.last ? rel(x.last) : null) },
      ] })));

    const same = (d.same_address || []).length ? card("Other accounts from the same address", "The same person twice, or people on one network", h("div", { class: "card-body flush" },
      dataTable({ rows: d.same_address, onRow: (x) => { state.userDetail = x.id; route(); }, columns: [
        { label: "Person", render: (x) => [h("b", null, x.name || x.email.split("@")[0]), h("div", { class: "sub" }, x.email)] },
        { label: "Shared address", render: (x) => h("span", { class: "mono" }, x.ips.join(", ")) },
      ] }))) : null;

    const sessions = card("Signed in right now", "Each browser that holds a sign-in", h("div", { class: "card-body flush" },
      dataTable({ rows: d.sessions, empty: emptyState("Not signed in anywhere", "They signed out, or the sign-in expired.", "clock"), columns: [
        { label: "Signed in", render: (x) => fmtTime(x.created_at) },
        { label: "Last active", render: (x) => rel(x.last_seen_at) },
        { label: "Address", render: (x) => ipCell(x.last_ip || x.ip) },
        { label: "Browser", render: (x) => uaCell(x.agent) || h("span", { class: "muted" }, "Not recorded yet") },
      ] })));

    const history = card("Account history", "Sign-up, every sign-in and wrong password, sign-outs", h("div", { class: "card-body flush" },
      dataTable({ rows: d.events, compact: true, empty: emptyState("Nothing recorded yet", "History starts with this version. Their next sign-in is the first line.", "clock"), columns: [
        { label: "Time", render: (x) => fmtTime(x.ts) },
        { label: "What", render: (x) => { const [text, tone] = EVENT_WORDS[x.kind] || [x.kind, "tone-gray"]; return h("span", { class: `badge ${tone}` }, text); } },
        { label: "Address", render: (x) => ipCell(x.ip) },
        { label: "Browser", render: (x) => uaCell(x.agent) },
        { label: "More", render: (x) => x.detail || null },
      ] })));

    const subs = d.subscriptions.length ? card("Subscriptions", null, h("div", { class: "card-body flush" },
      dataTable({ rows: d.subscriptions, compact: true, columns: [
        { label: "Ticker", render: (x) => h("b", null, x.symbol) },
        { label: "Money", cls: "num", render: (x) => money(x.capital) },
        { label: "Now", render: (x) => ({ flat: "Waiting for a buy", long: `Holding ${num(x.qty)}`, buying: "Buying", selling: "Selling" }[x.state] || x.state) },
        { label: "Account", render: (x) => (x.account ? h("span", { class: "mono" }, `${acctShort(x.account)}`) : null) },
        { label: "Trades", cls: "num", render: (x) => num(x.trades) },
        { label: "Profit", cls: "num", render: (x) => h("span", { class: `num-${toneOf(x.realized)}` }, signedMoney(x.realized)) },
        { label: "Since", render: (x) => fmtTime(x.created_at) },
      ] }))) : null;

    const orders = (d.last_orders || []).length ? card("Latest orders", `${orderTotal} in total`, h("div", { class: "card-body flush" },
      dataTable({ rows: d.last_orders, compact: true, columns: [
        { label: "Time", render: (x) => fmtTime(x.ts) },
        { label: "Order", render: (x) => [sideCell(x.side), ` ${num(x.qty)} ${x.symbol || ""}`] },
        { label: "From", render: (x) => x.source },
        { label: "Kind", render: (x) => h("span", { class: `badge ${x.live ? "tone-indigo" : "tone-gray"}` }, x.live ? "Live" : "Test") },
        { label: "Result", render: (x) => badge(x.status) },
        { label: "Problem", render: (x) => (x.error ? h("span", { class: "small" }, String(x.error).slice(0, 90)) : null) },
      ] }))) : null;

    const activity = card("Activity", "The latest things that happened in this account", h("div", { class: "card-body flush" },
      dataTable({ rows: d.activity, compact: true, empty: emptyState("No activity", "Nothing has happened in this account yet.", "activity"), columns: [
        { label: "Time", render: (x) => fmtTime(x.ts) },
        { label: "", render: (x) => (x.level === "INFO" ? null : h("span", { class: `badge ${x.level === "WARNING" ? "tone-amber" : "tone-red"}` }, x.level === "WARNING" ? "Note" : "Error")) },
        { label: "What happened", render: (x) => h("span", { class: "small" }, x.message) },
      ] })));

    put(clear(root),
      h("div", { class: "user-head" },
        h("button", { class: "btn sm", onclick: back }, "← All accounts"),
        h("div", { class: "grow" }, h("h2", null, u.name || u.email.split("@")[0]), h("div", { class: "small muted" }, `Account #${u.id} · ${u.email}`)),
        h("span", { class: `badge ${u.is_admin ? "tone-indigo" : "tone-gray"}` }, u.is_admin ? "Administrator" : "Member"),
        h("span", { class: `badge ${u.disabled ? "tone-red" : "tone-green"}` }, u.disabled ? "Turned off" : "Active")),
      noAddresses ? h("div", { class: "banner blue" }, icon("info"), h("div", { class: "grow text" },
        h("b", null, "Little is known about this account so far. "), "It was created before ProfitBridge kept addresses and browsers. Everything is recorded from their next sign-in on.")) : null,
      h("div", { class: "grid two section-gap" }, who, doing),
      h("div", { class: "section-gap" }, addresses),
      same ? h("div", { class: "section-gap" }, same) : null,
      h("div", { class: "section-gap" }, sessions),
      h("div", { class: "section-gap" }, history),
      subs ? h("div", { class: "section-gap" }, subs) : null,
      orders ? h("div", { class: "section-gap" }, orders) : null,
      h("div", { class: "section-gap" }, activity));
    window.scrollTo({ top: 0 });
  }

  RENDER.settings = async (root) => {
    const [s, tpl] = await Promise.all([api("/api/settings"), api("/api/templates")]);
    applyBroker(s);
    const original = { ...s.values };
    const draft = { ...s.values };
    const savebar = h("div");
    const changedMarks = {};

    const changedKeys = () => Object.keys(draft).filter((k) => JSON.stringify(draft[k]) !== JSON.stringify(original[k]));

    function refreshSavebar() {
      const keys = changedKeys();
      for (const [k, el] of Object.entries(changedMarks)) el.style.display = keys.includes(k) ? "inline-block" : "none";
      clear(savebar);
      if (!keys.length) return;
      savebar.appendChild(h("div", { class: "savebar" },
        h("span", null, `${keys.length} unsaved change${keys.length === 1 ? "" : "s"}`),
        h("div", { class: "btn-row" },
          h("button", { class: "btn sm", onclick: () => route() }, "Discard"),
          h("button", { class: "btn sm primary", onclick: save }, "Save changes"))));
    }

    async function save() {
      const keys = changedKeys();
      const values = {};
      for (const k of keys) values[k] = draft[k];
      let confirm;
      if (keys.includes("DRY_RUN") && draft.DRY_RUN === false) {
        const ok = await confirmModal({
          title: "Turn on live trading?",
          text: `Every accepted TradingView alert will place a REAL order in your ${s.broker_label} account. Make sure your limits are set and you have tested with dry runs.`,
          confirmLabel: "Turn on live trading", danger: true, typeToConfirm: "LIVE",
        });
        if (!ok) return;
        confirm = "LIVE";
      }
      try {
        const r = await api("/api/settings", { method: "POST", body: { values, confirm } });
        toast("Settings saved");
        if (r.restart_needed && r.restart_needed.length) toast(`Restart start.bat to apply: ${r.restart_needed.join(", ")}`, "info", 8000);
        if (keys.includes("COUNTRY")) {
          try { state.session = await api("/api/session"); applyBroker(state.session); } catch (e) { /* the overview below still updates it */ }
          history.replaceState(null, "", "/settings");
        }
        await updateStatus();
        route();
      } catch (e) { toast(e.message, "error", 6000); }
    }

    function mark(key) {
      const el = h("span", { class: "changed-dot", style: { display: "none" }, title: "Changed" });
      changedMarks[key] = el;
      return el;
    }

    function row(key, title, desc, control) {
      return h("div", { class: "setting-row" }, h("div", { class: "info" }, h("b", null, title, mark(key)), h("span", null, desc)), h("div", { class: "control" }, control));
    }
    function boolRow(key, title, desc) {
      return row(key, title, desc, switchInput(!!draft[key], (v) => { draft[key] = v; refreshSavebar(); }, title));
    }
    function inputRow(key, title, desc, attrs = {}, toValue = (v) => v) {
      const input = h("input", { class: "input", value: draft[key] === null || draft[key] === undefined ? "" : draft[key], ...attrs,
        oninput: (e) => { draft[key] = toValue(e.target.value); refreshSavebar(); } });
      return row(key, title, desc, input);
    }
    const numberValue = (v) => (v === "" ? "" : Number(v));

    // trading mode
    const autoCard = card("Auto trading", null, h("div", { class: "card-body" },
      boolRow("TRADING_PAUSED", "Pause auto trading", "On: buy and sell signals are skipped for your account. Shares you hold stay as they are."),
      h("div", { class: "setting-row" }, h("div", { class: "info" }, h("b", null, "Your subscriptions"), h("span", null, "Subscription sizes, profit and unsubscribing are on the Auto trading page.")),
        h("div", { class: "control" }, h("a", { class: "btn sm", href: "/auto" }, "Open auto trading")))));
    const modeCard = card("Trading mode", null, h("div", { class: "card-body" },
      boolRow("DRY_RUN", "Dry run", `On: alerts are checked with ${brokerName()} but nothing is traded. Turn off only when you are ready for real orders.`),
      boolRow("TRADING_PAUSED", "Pause trading", "On: alerts are recorded but ignored. Use it to stop everything quickly without closing the bridge.")));

    const limitsCard = card("Safety limits", "Applied to every alert before anything is sent", h("div", { class: "card-body" },
      inputRow("MAX_QTY", "Max quantity per order", "Largest number of shares or contracts in one order.", { type: "number", min: "0", step: "any" }, numberValue),
      inputRow("MAX_ORDER_USD", `Max order value (${s.currency || "USD"})`, "0 turns it off. Needs \"price\": \"{{close}}\" in the alert.", { type: "number", min: "0", step: "any" }, numberValue),
      inputRow("MAX_ORDERS_PER_DAY", "Max real orders per day", "Stops runaway alerts. 0 means no limit.", { type: "number", min: "0", step: "1" }, numberValue),
      inputRow("COOLDOWN_SECONDS", "Cooldown (seconds)", "The same symbol and side again inside this time is ignored.", { type: "number", min: "0", step: "1" }, numberValue),
      inputRow("ALLOWED_SYMBOLS", "Allowed symbols", "Comma separated, e.g. AAPL, SPY. Empty allows any symbol.", { placeholder: "Any symbol" },
        (v) => v.split(/[\s,]+/).map((x) => x.trim().toUpperCase()).filter(Boolean))));
    // ALLOWED_SYMBOLS input shows a list; render it as text
    const symInput = limitsCard.querySelectorAll(".setting-row")[4].querySelector("input");
    symInput.value = (draft.ALLOWED_SYMBOLS || []).join(", ");

    function selectRow(key, title, desc, options) {
      const sel = selectInput(options, String(draft[key] ?? ""), (v) => { draft[key] = v; refreshSavebar(); }, { "aria-label": title });
      return row(key, title, desc, sel);
    }

    const countries = s.countries || [];
    const brokerCard = card("Country and broker", null, h("div", { class: "card-body" },
      selectRow("COUNTRY", "Country you trade in",
        "Decides the broker, the market your tickers come from and the currency shown everywhere. Changing it keeps both logins saved.",
        countries.map((c) => [c.code, `${c.label} — ${c.broker_label} (${c.currency})`])),
      h("div", { class: "setting-row" }, h("div", { class: "info" }, h("b", null, `${s.broker_label} connection`),
        h("span", null, s.broker === "groww"
          ? "Your Groww accounts and their keys."
          : "Your Robinhood login, accounts and live data.")),
        h("div", { class: "control" }, h("a", { class: "btn sm", href: s.broker === "groww" ? "/groww" : "/robinhood" },
          icon("plug"), `Open ${s.broker_label}`))),
      s.broker === "groww" ? null
        : inputRow("ROBINHOOD_ACCOUNT_NUMBER", "Trading account", "Leave empty to use the one account Robinhood lets the agent trade.", { placeholder: "Found automatically" })));
    const rhCard = brokerCard;

    // webhook
    const secretText = h("span", null, s.values.WEBHOOK_SECRET);
    let revealed = false;
    const secretBox = h("div", { class: "copy-box", style: { width: "100%" } }, secretText,
      h("button", { class: "btn sm ghost icon", title: "Show", onclick: async () => {
        if (revealed) { secretText.textContent = s.values.WEBHOOK_SECRET; revealed = false; return; }
        try { const r = await api("/api/settings/secret"); secretText.textContent = r.secret; revealed = true; } catch (e) { toast(e.message, "error"); }
      } }, icon("eye")),
      h("button", { class: "btn sm ghost icon", title: "Copy", onclick: async () => {
        try { const r = await api("/api/settings/secret"); copyText(r.secret, "Secret copied"); } catch (e) { toast(e.message, "error"); }
      } }, icon("copy")));
    const regenBtn = h("button", { class: "btn sm", onclick: async () => {
      const ok = await confirmModal({ title: "Make a new webhook secret?", text: "Your TradingView alerts stop working until you paste the new secret into each alert message.", confirmLabel: "Make new secret", danger: true });
      if (!ok) return;
      try { await api("/api/settings/secret", { method: "POST" }); toast("New secret saved. Update your TradingView alerts."); route(); } catch (e) { toast(e.message, "error"); }
    } }, icon("key"), "New secret");

    const webhookCard = card("Webhook & TradingView", null, h("div", { class: "card-body" },
      s.is_admin ? inputRow("PUBLIC_URL", "Public address", "Your Cloudflare Tunnel or server address, e.g. https://name.trycloudflare.com", { placeholder: "https://…", type: "url" }) : null,
      h("div", { class: "setting-row" }, h("div", { class: "info" }, h("b", null, "Webhook URL"), h("span", null, "Paste this into the TradingView alert's Webhook URL box.")),
        h("div", { class: "control" }, h("div", { class: "copy-box", style: { width: "100%" } }, h("span", null, tpl.webhook_url),
          h("button", { class: "btn sm ghost icon", title: "Copy", onclick: () => copyText(tpl.webhook_url, "Webhook URL copied") }, icon("copy"))))),
      h("div", { class: "setting-row" }, h("div", { class: "info" }, h("b", null, "Webhook secret"), h("span", null, "Every alert message must contain this secret.")),
        h("div", { class: "control", style: { flexDirection: "column", gap: "8px", alignItems: "flex-end" } }, secretBox, regenBtn)),
      s.is_admin ? boolRow("ONLY_TRADINGVIEW_IPS", "Only TradingView servers", "Refuse webhooks that do not come from TradingView's published IP addresses. Applies to everyone.") : null,
      s.is_admin ? boolRow("BEHIND_PROXY", "Behind a tunnel or proxy", "Keep on with Cloudflare Tunnel or ngrok so the real sender IP is recorded.") : null));

    // your account
    const me = state.session.user;
    const nameInput = h("input", { class: "input", value: me.name || "", maxlength: "80", placeholder: "Your name" });
    const saveName = h("button", { class: "btn sm", onclick: async () => {
      try { state.session.user = await api("/api/account", { method: "POST", body: { name: nameInput.value } }); toast("Name saved"); shell = null; route(); }
      catch (e) { toast(e.message, "error"); }
    } }, "Save");
    const pwNow = h("input", { class: "input", type: "password", placeholder: "Current password", autocomplete: "current-password" });
    const pwNew = h("input", { class: "input", type: "password", placeholder: "New password, at least 8 characters", autocomplete: "new-password" });
    const pwBtn = h("button", { class: "btn sm", type: "submit" }, "Change password");
    const pwForm = h("form", { class: "pw-form", onsubmit: async (e) => {
      e.preventDefault();
      if (pwNew.value.length < 8) { toast("The new password needs at least 8 characters", "error"); pwNew.focus(); return; }
      pwBtn.disabled = true;
      try { await api("/api/account/password", { method: "POST", body: { current: pwNow.value, new: pwNew.value } }); pwNow.value = pwNew.value = ""; toast("Password changed. Other browsers were signed out."); }
      catch (ex) { toast(ex.message, "error", 6000); }
      pwBtn.disabled = false;
    } }, pwNow, pwNew, pwBtn);
    const accountCard = card("Your account", null, h("div", { class: "card-body" },
      h("div", { class: "setting-row" }, h("div", { class: "info" }, h("b", null, "Email"), h("span", null, "You sign in with this address.")),
        h("div", { class: "control" }, h("span", { class: "mono small" }, me.email), me.is_admin ? h("span", { class: "badge tone-indigo", style: { marginLeft: "8px" } }, "Administrator") : null)),
      h("div", { class: "setting-row" }, h("div", { class: "info" }, h("b", null, "Name"), h("span", null, "Shown in the sidebar.")),
        h("div", { class: "control", style: { gap: "8px" } }, nameInput, saveName)),
      h("div", { class: "setting-row" }, h("div", { class: "info" }, h("b", null, "Password"), h("span", null, "Changing it signs out your other browsers.")),
        h("div", { class: "control" }, pwForm)),
      h("div", { class: "setting-row" }, h("div", { class: "info" }, h("b", null, "Sign out"), h("span", null, "On this browser only.")),
        h("div", { class: "control" }, h("button", { class: "btn sm", onclick: doLogout }, icon("logout"), "Sign out")))));

    const serverCard = !s.is_admin ? null : card("Server", "For everyone. Only administrators see this", h("div", { class: "card-body" },
      // start.bat options: only on a PC. On a hosted install the port is fixed by the web server in front.
      IS_LOCAL ? boolRow("OPEN_DASHBOARD", "Open dashboard on start", "Open this dashboard in your browser when start.bat runs.") : null,
      !IS_LOCAL ? null : inputRow("PORT", "Port", "The bridge listens on 127.0.0.1 at this port. Changing it needs a restart of start.bat (and the tunnel).", { type: "number", min: "1", max: "65535" }, numberValue),
      h("div", { class: "mt-12" }, kv([
        ["Settings file", h("span", { class: "mono small" }, s.readonly.env_file)],
        ["Database", h("span", { class: "mono small" }, s.readonly.database)],
        ["Database size", s.readonly.database_size],
        ["Robinhood server", h("span", { class: "mono small" }, s.readonly.ROBINHOOD_MCP_URL)],
        ["Groww server", h("span", { class: "mono small" }, s.readonly.GROWW_API_BASE || "https://api.groww.in")],
        ["Login callback port", String(s.readonly.OAUTH_CALLBACK_PORT)],
      ], true))));

    put(clear(root), 
      h("div", { class: "page-head" }, h("div", null, h("p", null, "These settings are yours alone. Changes take effect right away."))),
      h("div", { class: "grid two" }, h("div", { class: "grid", style: { alignContent: "start" } }, autoCard, rhCard, accountCard),
        h("div", { class: "grid", style: { alignContent: "start" } }, serverCard || h("div"))),
      savebar);
    void modeCard; void limitsCard; void webhookCard;
  };

  // =========================================================================
  // Boot
  // =========================================================================
  async function boot() {
    try {
      state.session = await api("/api/session");
      applyBroker(state.session);
    } catch (e) {
      const root = clear(document.getElementById("root"));
      root.appendChild(h("div", { class: "login-wrap" }, h("div", { class: "card login-card" }, errorBox(e),
        h("button", { class: "btn", onclick: () => location.reload() }, "Try again"))));
      return;
    }
    window.addEventListener("popstate", route);
    // in-app links change the address without reloading the page
    document.addEventListener("click", (e) => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const a = e.target.closest ? e.target.closest("a[href]") : null;
      if (!a || a.target === "_blank" || a.origin !== location.origin) return;
      const id = a.pathname.replace(/^\/+|\/+$/g, "");
      if (!pages().some((p) => p.id === id) && !["connect", "login", "signup"].includes(id)) return;
      e.preventDefault();
      if (a.pathname !== location.pathname) history.pushState(null, "", a.pathname);
      route();
    });
    route();
  }

  boot();
})();
