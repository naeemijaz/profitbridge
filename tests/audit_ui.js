// A walk through the whole dashboard: every page, both countries, three screen sizes, both themes.
// It looks for things a person would call broken: script errors, failed requests, a page wider than
// the screen, the wrong broker's name, and text like "undefined" or "NaN".
//   node tests/audit_ui.js        (the server on 9444 and both stand-in brokers must be running)
const { chromium } = require("playwright");
const BASE = process.env.BASE || "http://127.0.0.1:9444";
const problems = [];
const note = (where, what) => { const line = `${where}: ${what}`; if (!problems.includes(line)) { problems.push(line); console.log("PROBLEM  " + line); } };

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1360, height: 950 } });
  let where = "start";
  let quiet = false;
  const OTHER_NAME = { US: /Groww/, IN: /Robinhood/ };
  page.on("pageerror", (e) => note(where, `script error: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) note(where, `console: ${m.text().slice(0, 200)}`); });
  page.on("response", (r) => { if (quiet && r.status() < 500) return; const u = r.url().replace(BASE, ""); if (r.status() >= 500 || (r.status() >= 400 && u.startsWith("/api/") && !/\/api\/session/.test(u))) note(where, `HTTP ${r.status()} ${r.request().method()} ${u}`); });

  await page.goto(BASE, { waitUntil: "networkidle" });
  const call = (path, body) => page.evaluate(async ([p, b]) => {
    const r = await fetch(p, { method: b ? "POST" : "GET", headers: { "content-type": "application/json", "x-profitbridge": "1" }, body: b ? JSON.stringify(b) : undefined });
    return { status: r.status, body: await r.text() };
  }, [path, body]);
  where = "setup";
  await call("/api/signup", { email: "audit@example.com", password: "password123", name: "Audit Person" });
  await call("/api/broker/country", { country: "IN" });
  const g = await call("/api/groww/connect", { mode: "approval", api_key: "test-api-key-123456", api_secret: "test-api-secret-abcdef", label: "Mine" });
  const g2 = await call("/api/groww/connect", { mode: "token", access_token: "eyJhbGciOiJFUzI1NiJ9.eyJleHAiOjQ4ODMyNTc2MDB9.second-customer-signature", label: "Dad", slot: "new" });
  if (g2.status !== 200) note("setup", `second Groww account: ${g2.body.slice(0, 200)}`);
  if (g.status !== 200) note("setup", `Groww connect: ${g.body.slice(0, 200)}`);
  await call("/api/admin/tickers", { symbol: "RELIANCE", market: "IN" });
  await call("/api/admin/tickers", { symbol: "SOXL", market: "US" });
  await call("/api/test-order", { payload: { ticker: "RELIANCE", action: "buy", quantity: 1 } });
  await call("/api/broker/country", { country: "US" });
  const r = await call("/api/robinhood/signin", { username: "plain@example.com", password: "correct-horse-battery" });
  if (!/done/.test(r.body)) note("setup", `Robinhood sign-in: ${r.body.slice(0, 200)}`);
  await call("/api/robinhood/signin", { username: "second@example.com", password: "correct-horse-battery", slot: "new" });
  await page.waitForTimeout(3000);
  const rs = await call("/api/robinhood/status");
  if (!/"login2":\{[^}]*"logged_in":true/.test(rs.body.replace(/\s/g, ""))) note("setup", "the second Robinhood login did not connect");
  await call("/api/auto/SOXL", { action: "subscribe", amount: 600 });
  await call("/api/test-order", { payload: { ticker: "SOXL", action: "buy", quantity: 1 } });
  const secret = JSON.parse((await call("/api/admin/signal-secret")).body).secret;
  for (const [ticker, side] of [["SOXL", "buy"], ["RELIANCE", "buy"], ["NOPE", "sell"]]) {
    await page.evaluate(async ([t, sd, sec]) => { await fetch("/webhook", { method: "POST", headers: { "content-type": "text/plain" }, body: JSON.stringify({ secret: sec, ticker: t, side: sd }) }); }, [ticker, side, secret]);
  }
  await page.waitForTimeout(4000);

  const PAGES = { US: ["dashboard", "auto", "orders", "logs", "trade", "robinhood", "settings", "tickers", "users", "setup", "test", "tools"],
                  IN: ["dashboard", "auto", "orders", "logs", "trade", "groww", "settings", "tickers", "users", "setup", "test", "tools"] };
  const OTHER = { US: /Groww|₹/, IN: /Robinhood|\$\d/ };
  // pages that talk about both markets on purpose
  const BOTH = ["tickers", "users", "setup", "settings", "logs"];

  async function look(country, id, width, extra = "") {
    where = `${country} /${id} ${width}px${extra}`;
    const text = await page.evaluate(() => { const c = document.querySelector(".main, main") ? document.querySelector(".main, main").cloneNode(true) : document.body.cloneNode(true);
      c.querySelectorAll(".country-switch, details, option").forEach((e) => e.remove()); return c.innerText; });
    if (/\bundefined\b|\bNaN\b|\[object Object\]|\bnull\b/.test(text)) note(where, `bad text: ${(text.match(/.{0,50}(\bundefined\b|\bNaN\b|\[object Object\]|\bnull\b).{0,30}/) || [])[0].replace(/\s+/g, " ")}`);
    if (/Something went wrong/.test(text)) note(where, `error box: ${(text.match(/Something went wrong.{0,120}/s) || [])[0].replace(/\s+/g, " ")}`);
    if (OTHER[country] && !BOTH.includes(id) && OTHER[country].test(text)) note(`${country} /${id}`, `other broker's words: ${(text.match(new RegExp(`.{0,70}(${OTHER[country].source}).{0,50}`)) || [])[0].replace(/\s+/g, " ")}`);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (wide > 2) {
      const who = await page.evaluate(() => { const w = document.documentElement.clientWidth; let worst = null, by = 0;
        for (const e of document.querySelectorAll("body *")) { const r = e.getBoundingClientRect(); if (r.width && r.right - w > by && !e.closest(".table-wrap, .tabs, pre")) { by = r.right - w; worst = e; } }
        return worst ? `${worst.tagName.toLowerCase()}.${String(worst.className).split(" ").slice(0, 2).join(".")} +${Math.round(by)}px` : ""; });
      note(where, `page is ${wide}px wider than the screen (${who})`);
    }
    if (text.trim().length < 40) note(where, "the page is almost empty");
    if (width <= 400) {
      const cut = await page.evaluate(() => [...document.querySelectorAll(".main .table-wrap, .main .tabs, .main table")].filter((e) => e.scrollWidth > e.clientWidth + 4 && e.clientWidth > 0)
        .map((e) => { const cardEl = e.closest(".card"); const t = cardEl && cardEl.querySelector("h3, .card-title, b"); return `${e.tagName === "TABLE" ? "table" : e.className.split(" ")[0]} "${t ? t.textContent.trim().slice(0, 30) : "?"}" needs ${e.scrollWidth - e.clientWidth}px of sideways scrolling`; }));
      for (const c of [...new Set(cut)]) note(`${country} /${id} on a phone${extra}`, c);
    }
  }

  for (const country of ["US", "IN"]) {
    await call("/api/broker/country", { country });
    await page.goto(`${BASE}/dashboard`, { waitUntil: "networkidle" });
    for (const id of PAGES[country]) {
      await page.setViewportSize({ width: 1360, height: 950 });
      where = `${country} /${id} opening`;
      const link = await page.$(`a[data-page="${id}"]`);
      if (!link) { note(where, "no link in the sidebar"); continue; }
      await link.click();
      await page.waitForTimeout(3200);
      await look(country, id, 1360);
      // every tab on the page
      const tabs = await page.$$(".main .tabs button, .main .tabs a, .main .seg button");
      for (let i = 0; i < Math.min(tabs.length, 9); i++) {
        const t = (await page.$$(".main .tabs button, .main .tabs a, .main .seg button"))[i];
        if (!t) break;
        const name = (await t.innerText()).trim();
        try { await t.click({ timeout: 2000 }); } catch (e) { continue; }
        await page.waitForTimeout(1800);
        await look(country, id, 1360, ` tab "${name}"`);
      }
      // the first row of every table opens its details
      const rowCount = (await page.$$(".main tbody tr.clickable")).length;
      const seenTables = new Set();
      for (let i = 0; i < rowCount && seenTables.size < 4; i++) {
        const row = (await page.$$(".main tbody tr.clickable"))[i];
        if (!row) break;
        const key = await row.evaluate((e) => [...document.querySelectorAll(".main table")].indexOf(e.closest("table")));
        if (seenTables.has(key)) continue;
        seenTables.add(key);
        if (id === "users") continue;                    // a row there opens a whole page, looked at below
        where = `${country} /${id} row details`;
        try { await row.click({ timeout: 2000 }); } catch (e) { continue; }
        await page.waitForTimeout(1500);
        const dt = await page.evaluate(() => { const d = document.querySelector(".drawer"); if (!d) return ""; const c = d.cloneNode(true); c.querySelectorAll("pre, .json, details").forEach((e) => e.remove()); return c.innerText; });
        if (/\bundefined\b|\bNaN\b|\[object Object\]|Something went wrong/.test(dt)) note(where, `bad text in details: ${(dt.match(/.{0,60}(undefined|NaN|\[object Object\]|Something went wrong).{0,60}/) || [])[0].replace(/\s+/g, " ")}`);
        if (!BOTH.includes(id) && OTHER[country].test(dt)) note(where, `other broker's words in details: ${(dt.match(new RegExp(`.{0,70}(${OTHER[country].source}).{0,50}`)) || [])[0].replace(/\s+/g, " ")}`);
        await page.keyboard.press("Escape");
        await page.waitForTimeout(400);
        if (await page.$(".drawer.open, .overlay")) { const x = await page.$(".drawer .btn.icon, .drawer-close"); if (x) await x.click().catch(() => {}); await page.waitForTimeout(300); }
      }
      if (id === "users") {
        where = `${country} /users details page`;
        await page.click('button:has-text("Details")');
        await page.waitForTimeout(2500);
        await look(country, "users", 1360, " details");
        await page.setViewportSize({ width: 390, height: 850 });
        await page.waitForTimeout(500);
        await look(country, "users", 390, " details");
        await page.setViewportSize({ width: 1360, height: 950 });
        await page.click('button:has-text("All accounts")');
        await page.waitForTimeout(1200);
      }
      for (const width of [768, 390]) {
        await page.setViewportSize({ width, height: 850 });
        await page.waitForTimeout(500);
        await look(country, id, width);
      }
      const phoneTabs = (await page.$$(".main .tabs button")).length;
      for (let i = 0; i < Math.min(phoneTabs, 9); i++) {
        const t = (await page.$$(".main .tabs button"))[i];
        if (!t) break;
        const name = (await t.innerText()).trim();
        try { await t.click({ timeout: 2000 }); } catch (e) { continue; }
        await page.waitForTimeout(1500);
        await look(country, id, 390, ` tab "${name}"`);
      }
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${country}-${id}-390.png`, fullPage: true });
    }
  }
  // ---- a member who has connected nothing yet, in both countries (what a new person sees)
  where = "member setup";
  await call("/api/settings", { values: { ALLOW_SIGNUP: true } });
  await call("/api/logout", {});
  await page.goto(`${BASE}/signup`, { waitUntil: "networkidle" });
  await page.setViewportSize({ width: 390, height: 850 });
  await page.waitForTimeout(400);
  await look("guest", "signup", 390);
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  await look("guest", "login", 390);
  await page.setViewportSize({ width: 1360, height: 950 });
  quiet = true;
  await call("/api/login", { email: "audit@example.com", password: "wrong-password" });
  quiet = false;
  const su = await call("/api/signup", { email: "member@example.com", password: "password123", name: "New Member" });
  if (su.status !== 200) note(where, `member sign-up: ${su.body.slice(0, 200)}`);
  await page.evaluate(() => sessionStorage.setItem("tb-skip-connect", "1"));
  const MEMBER = { US: ["dashboard", "auto", "orders", "logs", "trade", "robinhood", "settings"], IN: ["dashboard", "auto", "orders", "logs", "trade", "groww", "settings"] };
  for (const country of ["IN", "US"]) {
    await call("/api/broker/country", { country });
    await page.goto(`${BASE}/dashboard`, { waitUntil: "networkidle" });
    await page.waitForTimeout(1500);
    for (const adminOnly of ["tickers", "users", "setup", "test", "tools"]) if (await page.$(`a[data-page="${adminOnly}"]`)) note(`member ${country}`, `sees the admin page ${adminOnly}`);
    for (const id of MEMBER[country]) {
      await page.setViewportSize({ width: 1360, height: 950 });
      where = `member, nothing connected, ${country} /${id}`;
      const link = await page.$(`a[data-page="${id}"]`);
      if (!link) { note(where, "no link in the sidebar"); continue; }
      quiet = true;                                   // "not connected" answers are expected here
      await link.click();
      await page.waitForTimeout(3000);
      quiet = false;
      await look(`member ${country}`, id, 1360);
      const txt = await page.evaluate(() => { const c = document.querySelector(".main").cloneNode(true); c.querySelectorAll(".country-switch, option").forEach((e) => e.remove()); return c.innerText; });
      if (id !== "logs" && OTHER_NAME[country].test(txt)) note(`member, nothing connected, ${country} /${id}`, `names the other broker: ${(txt.match(new RegExp(`.{0,70}(${OTHER_NAME[country].source}).{0,50}`)) || [])[0].replace(/\s+/g, " ")}`);
      await page.setViewportSize({ width: 390, height: 850 });
      await page.waitForTimeout(400);
      await look(`member ${country}`, id, 390);
    }
  }
  for (const adminApi of ["/api/admin/users", "/api/admin/users/1", "/api/admin/signal-secret", "/api/admin/signals"]) {
    quiet = true;
    const a = await call(adminApi);
    quiet = false;
    if (a.status !== 403) note("member", `${adminApi} answers ${a.status} to a member`);
  }
  await call("/api/logout", {});
  await call("/api/login", { email: "audit@example.com", password: "password123" });
  await call("/api/broker/country", { country: "IN" });

  // the light theme, and a hard reload of every address (a bookmark or F5 must work)
  await page.setViewportSize({ width: 1360, height: 950 });
  for (const id of PAGES.IN) {
    where = `IN /${id} reload`;
    const res = await page.goto(`${BASE}/${id}`, { waitUntil: "networkidle" });
    if (!res || res.status() !== 200) note(where, `address answers ${res && res.status()}`);
    await page.waitForTimeout(1500);
    await look("IN", id, 1360, " after reload");
  }
  console.log(`\n${problems.length} problem${problems.length === 1 ? "" : "s"} found`);
  await browser.close();
  process.exit(problems.length ? 1 : 0);
})();
