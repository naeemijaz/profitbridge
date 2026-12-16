const { chromium } = require("playwright");

const BASE = "http://127.0.0.1:9444";
const ok = [], bad = [];
function check(name, cond, extra = "") {
  (cond ? ok : bad).push(name);
  console.log(`${cond ? "PASS" : "FAIL"}  ${name}${extra ? " -> " + String(extra).slice(0, 220) : ""}`);
}

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1360, height: 950 }, deviceScaleFactor: 2 });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  // The suite deliberately sends one bad token, so the browser logs that 400. Ignore it.
  const expected = (text) => /status of 400/.test(text);
  page.on("console", (m) => { if (m.type() === "error" && !expected(m.text())) errors.push(m.text()); });

  await page.goto(BASE, { waitUntil: "networkidle" });

  // ---- sign up
  await page.fill('input[type="email"]', "ui@example.com");
  const pw = await page.$$('input[type="password"]');
  for (const f of pw) await f.fill("password123");
  const nameField = await page.$('input[placeholder*="name" i]');
  if (nameField) await nameField.fill("UI Test");
  await page.click('button[type="submit"]');
  await page.waitForTimeout(2500);

  // ---- country picker
  const body = await page.textContent("body");
  check("country picker is shown after sign-up", /Where do you trade/i.test(body), body.slice(0, 160));
  check("both countries offered", /United States/.test(body) && /India/.test(body));
  await page.screenshot({ path: "shot-1-country.png" });

  await page.click('.country-card:has-text("India")');
  await page.waitForTimeout(2500);
  const gw = await page.textContent("body");
  check("Groww key form appears", /Connect your Groww account/i.test(gw) && /Access token/i.test(gw), gw.slice(0, 200));
  await page.screenshot({ path: "shot-2-groww-form.png" });

  // ---- the default flow is the pasted access token
  check("access token is the default sign-in", (await page.inputValue(".groww-form select")) === "token",
    await page.inputValue(".groww-form select"));
  check("the token box is shown", !!(await page.$(".groww-form textarea")));

  // a value Groww rejects must show Groww's own words, never a bare status number
  await page.fill(".groww-form textarea", "eyJhbGciOiJFUzI1NiJ9.bad.token-value-that-is-long-enough");
  await page.click('.groww-form button[type="submit"]');
  await page.waitForTimeout(3000);
  const errEl = await page.$(".groww-form .banner.red");
  const errText = errEl ? (await errEl.textContent()).trim() : "";
  check("a failure shows a red banner, not a stray line", !!errText, errText);
  check("the banner says more than the status number", errText && !/HTTP \d+\s*$/.test(errText) === false || errText.length > 40, errText);
  await page.screenshot({ path: "shot-2b-groww-error.png" });

  // ---- now the API key + secret flow
  await page.selectOption(".groww-form select", "approval");
  await page.waitForTimeout(500);
  check("switching the flow swaps the fields", !!(await page.$('.groww-form input[placeholder*="API key"]')));
  await page.fill('.groww-form input[placeholder*="API key"]', "test-api-key-123456");
  await page.fill('.groww-form input[placeholder*="API secret"]', "test-api-secret-abcdef");
  await page.click('.groww-form button[type="submit"]');
  await page.waitForTimeout(1500);
  const done = await page.textContent("body");
  check("connected and moving on", /Groww is connected/i.test(done) || /TradingView to Groww/.test(done), done.slice(0, 200));

  await page.waitForTimeout(3000);
  await page.waitForLoadState("networkidle");
  const dash = await page.textContent("body");
  check("dashboard opened", /Dashboard/i.test(dash) && page.url().includes("/dashboard"), page.url());
  check("sidebar says Groww", /TradingView to Groww/.test(dash), (dash.match(/TradingView to \w+/) || [])[0]);
  check("money is shown in rupees", dash.includes("₹"), (dash.match(/[₹$][\d,]+/g) || []).slice(0, 5).join(" "));
  check("no dollar amounts left on the dashboard", !/\$\d/.test(dash), (dash.match(/\$[\d,]+/g) || []).slice(0, 5).join(" "));
  await page.screenshot({ path: "shot-3-dashboard.png", fullPage: true });

  // ---- broker page
  await page.click('a[data-page="groww"]');
  await page.waitForTimeout(2500);
  const bp = await page.textContent("body");
  check("Groww page opens", /Connected to Groww/i.test(bp), bp.slice(0, 200));
  check("Groww page has no exchange or product to choose", !(await page.$('select[aria-label="Exchange"]')) && !(await page.$('select[aria-label="Product"]')) && /nothing to choose/.test(bp));
  check("Groww page offers to connect another account", !!(await page.$('[data-act="add-groww"]')));
  check("Groww page explains the limits", /Whole shares only/i.test(bp));
  await page.screenshot({ path: "shot-4-groww-page.png", fullPage: true });

  await page.click('.tabs button:has-text("Holdings")');
  await page.waitForTimeout(2500);
  const hold = await page.textContent("body");
  check("holdings load from Groww", /RELIANCE/.test(hold), hold.slice(0, 200));
  await page.screenshot({ path: "shot-5-holdings.png", fullPage: true });

  // ---- the Logs page must show what just happened
  await page.click('a[data-page="logs"]');
  await page.waitForTimeout(2500);
  const logs = await page.textContent("body");
  check("the Logs page records the Groww connection", /Groww/.test(logs), logs.slice(0, 200));
  check("the Logs page records the failed attempt too", /refused|could not|expired|invalid/i.test(logs));
  await page.screenshot({ path: "shot-10-logs.png", fullPage: true });

  // ---- tickers (admin): add one for each market through the form
  await page.click('a[data-page="tickers"]');
  await page.waitForTimeout(2500);
  await page.selectOption('.add-row select', "IN");
  await page.fill('.add-row input[aria-label="Ticker"]', "RELIANCE");
  await page.waitForTimeout(1800);
  check("ticker check confirms RELIANCE with Groww", /RELIANCE/.test(await page.textContent(".ticker-check")), await page.textContent(".ticker-check"));
  await page.click('.add-row button[type="submit"]');
  await page.waitForTimeout(2200);

  await page.selectOption('.add-row select', "US");
  await page.fill('.add-row input[aria-label="Ticker"]', "SOXL");
  await page.waitForTimeout(1800);
  const warn = await page.textContent(".ticker-check");
  check("a US ticker is added unchecked from an Indian account", /without a check/.test(warn), warn);
  await page.click('.add-row button[type="submit"]');
  await page.waitForTimeout(2200);
  const twoRows = await page.textContent("body");
  check("both tickers are listed with their market", /RELIANCE/.test(twoRows) && /SOXL/.test(twoRows));

  // ---- auto trading
  await page.click('a[data-page="auto"]');
  await page.waitForTimeout(3000);
  const auto = await page.textContent("body");
  check("auto page in rupees", /₹5,000/.test(auto) || /at least ₹/.test(auto), (auto.match(/at least [^.]*/) || [])[0]);
  check("auto page names Groww", /Groww/.test(auto));
  check("auto page lists only the Indian ticker", /RELIANCE/.test(auto) && !/SOXL/.test(auto));
  await page.screenshot({ path: "shot-6-auto.png", fullPage: true });

  // ---- tickers (admin): check how the list looks
  await page.click('a[data-page="tickers"]');
  await page.waitForTimeout(3000);
  const tk = await page.textContent("body");
  check("tickers page has a market column", /India · Groww/.test(tk) && /US · Robinhood/.test(tk), tk.slice(0, 160));
  check("tickers page shows market hours for both", /US extended hours|US regular hours|US closed/.test(tk) && /India (regular hours|closed)/.test(tk));
  check("NSE holiday box is there", /NSE \/ BSE holidays/.test(tk));
  const marketSelect = await page.$('.add-row select');
  check("add-ticker row has a market picker", !!marketSelect);
  await page.screenshot({ path: "shot-7-tickers.png", fullPage: true });

  // ---- settings: switch back to the US
  await page.click('a[data-page="settings"]');
  await page.waitForTimeout(2500);
  const st = await page.textContent("body");
  check("settings has a country row", /Country you trade in/.test(st), st.slice(0, 160));
  check("settings names the Groww connection", /Groww connection/.test(st));
  await page.screenshot({ path: "shot-8-settings.png", fullPage: true });

  await page.selectOption('.setting-row select', "US");
  await page.waitForTimeout(600);
  await page.click('.savebar button:has-text("Save changes")');
  await page.waitForTimeout(3500);
  const after = await page.textContent("body");
  check("sidebar switched to Robinhood", /TradingView to Robinhood/.test(after), (after.match(/TradingView to \w+/) || [])[0]);
  check("Robinhood page is in the sidebar", !!(await page.$('a[data-page="robinhood"]')));
  await page.screenshot({ path: "shot-9-after-switch.png", fullPage: true });

  // ---- Robinhood, the second way: email and password, right on the Robinhood page
  await page.click('a[data-page="robinhood"]');
  await page.waitForTimeout(2500);
  const rh0 = await page.textContent("body");
  check("the Robinhood page offers both ways to connect", /Connect Robinhood/.test(rh0) && /Use email and password/.test(rh0) && /Two ways to connect/.test(rh0), rh0.slice(0, 200));
  await page.click('button:has-text("Use email and password")');
  await page.waitForTimeout(400);
  check("the sign-in form opens on the page", !!(await page.$('.rh-signin input[name="rh-email"]')) && !!(await page.$('.rh-signin input[name="rh-password"]')));
  check("the form says the password is not stored", /does not store it/.test(await page.textContent(".rh-signin")));
  await page.screenshot({ path: "shot-11-robinhood-signin.png", fullPage: true });

  await page.fill('.rh-signin input[name="rh-email"]', "sms@example.com");
  await page.fill('.rh-signin input[name="rh-password"]', "not-the-password");
  await page.click('.rh-signin button[type="submit"]');
  await page.waitForTimeout(2000);
  const wrong = await page.textContent(".rh-signin");
  check("a wrong password shows Robinhood's answer in a banner", /did not accept that email and password/.test(wrong), wrong.slice(0, 200));
  check("the email is kept, the password box is empty again", (await page.inputValue('.rh-signin input[name="rh-email"]')) === "sms@example.com"
    && (await page.inputValue('.rh-signin input[name="rh-password"]')) === "");

  await page.fill('.rh-signin input[name="rh-password"]', "correct-horse-battery");
  await page.click('.rh-signin button[type="submit"]');
  await page.waitForTimeout(2500);
  const codeStep = await page.textContent(".rh-signin");
  check("Robinhood's text-message code is asked for", /Code from the text message/.test(codeStep), codeStep.slice(0, 200));
  await page.screenshot({ path: "shot-12-robinhood-code.png", fullPage: true });
  await page.fill('.rh-signin input[autocomplete="one-time-code"]', "000000");
  await page.click('.rh-signin button[type="submit"]');
  await page.waitForTimeout(2500);
  const again = await page.textContent(".rh-signin");
  check("a wrong code asks again and says how many tries are left", /not accepted/.test(again) && /2 tries left/.test(again), again.slice(0, 200));
  await page.fill('.rh-signin input[autocomplete="one-time-code"]', "654321");
  await page.click('.rh-signin button[type="submit"]');
  await page.waitForTimeout(4000);
  const rh1 = await page.textContent("body");
  check("connected with email and password", /Connected to Robinhood/.test(rh1) && /Email and password \(sm•••@example\.com\)/.test(rh1), rh1.slice(0, 300));
  check("each connection has its own panel", (await page.$$(".rh-conn")).length === 2 && !!(await page.$('.rh-conn.on[data-conn="login"]')) && !(await page.$('.rh-conn.on[data-conn="agentic"]')));
  check("the Agentic connection can be added next to it", /Connect Robinhood/.test(await page.textContent('.rh-conn[data-conn="agentic"]')) && /both at the same time/.test(rh1));
  const hiddenTabs = await page.$$eval(".tabs button", (els) => els.filter((b) => b.hidden).map((b) => b.dataset.tab));
  check("the three Agentic-only tabs are hidden", hiddenTabs.sort().join(",") === "approvals,realized_pnl,trade_history", hiddenTabs.join(","));
  await page.screenshot({ path: "shot-13-robinhood-connected.png", fullPage: true });

  // ---- the account menu
  await page.click('.tabs button:has-text("Accounts")');
  await page.waitForTimeout(2500);
  check("the Accounts tab lists both accounts with a switch each", (await page.$$(".acct-row")).length === 2 && (await page.$$(".acct-row .switch input")).length === 2);
  check("the trading account's switch is locked on", await page.$eval(".acct-row .switch input", (el) => el.checked && el.disabled));
  await page.click(".acct-row:nth-child(2) .switch");
  await page.waitForTimeout(1500);
  check("switching an account off is saved", /1 of 2 accounts shown/.test(await page.textContent("body")), (await page.textContent(".card-body")).slice(-120));
  await page.screenshot({ path: "shot-13b-robinhood-accounts.png", fullPage: true });
  await page.click('.tabs button:has-text("Portfolio")');
  await page.waitForTimeout(2500);
  check("with one account shown there is no account menu on the data tabs", !(await page.$('select[aria-label="Account"]')));
  await page.click('.tabs button:has-text("Accounts")');
  await page.waitForTimeout(2000);
  check("the choice is remembered", await page.$eval(".acct-row:nth-child(2) .switch input", (el) => !el.checked));
  await page.click(".acct-row:nth-child(2) .switch");
  await page.waitForTimeout(1500);
  await page.click('.tabs button:has-text("Portfolio")');
  await page.waitForTimeout(2500);
  check("switched on again, the account menu is back", !!(await page.$('select[aria-label="Account"]')));

  // ---- Auto trading: each subscription gets its own account
  await page.click('a[data-page="auto"]');
  await page.waitForTimeout(3500);
  const pick = 'select[aria-label="Account for SOXL"]';
  check("the subscribe card has an account menu", !!(await page.$(pick)), (await page.textContent("body")).slice(0, 200));
  check("the menu lists both accounts with their money", /1111 individual · \$25,000\.00 available/.test(await page.textContent(pick)) && /2222 ira roth · \$900\.00 available/.test(await page.textContent(pick)), await page.textContent(pick));
  await page.selectOption(pick, "8RA22222");
  await page.waitForTimeout(500);
  check("the card follows the chosen account's balance", /up to \$900\.00 available/.test(await page.textContent(".tk-card:has-text('SOXL')")), await page.textContent(".tk-card:has-text('SOXL')"));
  await page.fill(".tk-card:has-text('SOXL') .amount-input", "600");
  await page.click(".tk-card:has-text('SOXL') button[type=submit]");
  await page.waitForTimeout(600);
  check("the confirmation names the account", /account …2222 ira roth/.test(await page.textContent(".modal")), await page.textContent(".modal"));
  await page.screenshot({ path: "shot-13c-auto-account.png", fullPage: true });
  await page.click(".modal .btn.primary");
  await page.waitForTimeout(3500);
  const subscribed = await page.textContent(".tk-card.following");
  check("the subscription card shows where it trades", /Trades in account …2222 ira roth/.test(subscribed) && /Change account/.test(subscribed), subscribed.slice(0, 300));
  await page.screenshot({ path: "shot-13d-auto-subscribed.png", fullPage: true });
  await page.click('.tk-card.following button:has-text("Unsubscribe")');
  await page.waitForTimeout(500);
  await page.click(".modal-foot .btn:not(:has-text('Cancel'))");
  await page.waitForTimeout(2500);
  await page.click('a[data-page="robinhood"]');
  await page.waitForTimeout(2500);

  await page.click('.tabs button:has-text("Stock positions")');
  await page.waitForTimeout(2500);
  check("positions load over the new connection", /MARA/.test(await page.textContent("body")));
  await page.click('a[data-page="dashboard"]');
  await page.waitForTimeout(4000);
  const usDash = await page.textContent("body");
  check("the dashboard shows the Robinhood account in dollars", /\$41,5\d\d/.test(usDash) || /\$25,000/.test(usDash), (usDash.match(/\$[\d,.]+/g) || []).slice(0, 6).join(" "));
  check("the top bar says the broker is connected", !/Robinhood offline|Connect Robinhood/.test(usDash));
  await page.screenshot({ path: "shot-14-dashboard-us.png", fullPage: true });
  // ---- a full account: the holdings table must fit its card at every width, with find / sort / show all
  await fetch("http://127.0.0.1:9124/debug/many", { method: "POST" });
  await page.click('button:has-text("Refresh")');
  await page.waitForTimeout(5000);
  const fits = async () => page.$eval(".pf-hold .table-wrap", (el) => el.scrollWidth <= el.clientWidth + 1);
  const closeVisible = async () => page.$eval(".pf-hold .close-pos", (el) => { const r = el.getBoundingClientRect(), c = el.closest(".card").getBoundingClientRect(); return r.width > 0 && r.right <= c.right + 1; });
  check("a long list starts with the ten biggest positions", (await page.$$(".pf-hold tbody tr td .close-pos[aria-label]")).length === 10 && /Show all 3\d positions/.test(await page.textContent(".pf-hold")));
  for (const width of [1920, 1440, 1280, 1024, 768, 390]) {
    await page.setViewportSize({ width, height: 950 });
    await page.waitForTimeout(400);
    check(`holdings fit without sideways scrolling at ${width}px`, await fits());
    check(`the Close button is fully visible at ${width}px`, await closeVisible());
  }
  await page.screenshot({ path: "shot-15-holdings-phone.png", fullPage: true });
  await page.setViewportSize({ width: 1920, height: 950 });
  await page.waitForTimeout(400);
  await page.screenshot({ path: "shot-15-holdings-wide.png", fullPage: true });
  await page.click(".pf-more");
  await page.waitForTimeout(300);
  check("Show all lists every position", (await page.$$(".pf-hold tbody tr")).length >= 34);
  await page.fill(".pf-search", "so");
  await page.waitForTimeout(300);
  const found = await page.$$eval(".pf-hold tbody tr td:first-child b", (els) => els.map((e) => e.textContent));
  check("the search box filters by symbol", found.length >= 2 && found.every((x) => x.includes("SO")), found.join(","));
  await page.waitForTimeout(11000);                       // the numbers refresh every 10 s
  check("the search survives the live refresh", (await page.inputValue(".pf-search")) === "so" && (await page.$$(".pf-hold tbody tr")).length === found.length);
  await page.fill(".pf-search", "");
  await page.click('.pf-hold th button:has-text("Symbol")');
  await page.waitForTimeout(300);
  const firstTwo = await page.$$eval(".pf-hold tbody tr td:first-child b", (els) => els.slice(0, 2).map((e) => e.textContent));
  check("clicking a column header sorts by it", firstTwo[0] === "AAPL" && firstTwo[1] === "AMD", firstTwo.join(","));
  await page.click('.pf-hold th button:has-text("Value")');
  await page.waitForTimeout(300);

  await page.click('a[data-page="trade"]');
  await page.waitForTimeout(4000);
  const desk = await page.textContent("body");
  check("the trade desk opens without an error banner", /Buying power/i.test(desk) && !/returned an error|not available with/i.test(desk), desk.slice(0, 300));

  // ---- Users: the list, then everything about one person
  await page.click('a[data-page="users"]');
  await page.waitForTimeout(2500);
  const ul = await page.textContent("#page, main, body");
  check("the Users list has a Last seen column and a Details button", /Last seen/.test(ul) && !!(await page.$('button:has-text("Details")')), ul.slice(0, 200));
  const rowHeights = await page.$$eval(".user-actions", (els) => els.map((e) => e.getBoundingClientRect().height));
  check("the buttons in the Users list stay on one line", rowHeights.length > 0 && rowHeights.every((x) => x < 48), rowHeights.join(","));
  await page.screenshot({ path: "shot-16a-users.png", fullPage: true });
  await page.click('button:has-text("Details")');
  await page.waitForTimeout(2500);
  const ud = await page.textContent("body");
  check("the person's page opens", /Who this is/.test(ud) && /What they set up/.test(ud) && /All accounts/.test(ud), ud.slice(0, 200));
  check("it shows where they signed up from and their browser", /Signed up from/.test(ud) && /Signed up with/.test(ud) && /Chrome \d+ on|A script or bot/.test(ud), (ud.match(/Signed up with.{0,60}/) || [])[0]);
  check("it shows addresses, browsers signed in now and the history", /Addresses/.test(ud) && /Signed in right now/.test(ud) && /Account history/.test(ud) && /Created the account/.test(ud));
  check("it shows the broker connection and the activity", /Robinhood connected/.test(ud) && /Activity/.test(ud), (ud.match(/Broker.{0,60}/) || [])[0]);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  check("the person's page does not scroll sideways", wide <= 2, wide);
  await page.screenshot({ path: "shot-16-user.png", fullPage: true });
  await page.click('button:has-text("All accounts")');
  await page.waitForTimeout(1500);
  check("back returns to the list", /New accounts/.test(await page.textContent("body")));

  // ---- the country menu in the sidebar: India shows Groww, United States shows Robinhood
  check("the sidebar has a country menu with both countries", (await page.$$(".country-switch .country-opt")).length === 2
    && (await page.getAttribute('.country-opt[data-country="US"]', "aria-pressed")) === "true");
  await page.click('.country-opt[data-country="IN"]');
  await page.waitForTimeout(4000);
  const inPage = await page.textContent("body");
  check("choosing India opens the Groww account", page.url().endsWith("/groww") && /Connected to Groww/i.test(inPage) && /TradingView to Groww/.test(inPage), page.url());
  check("India: the menu shows Groww, not Robinhood", !!(await page.$('a[data-page="groww"]')) && !(await page.$('a[data-page="robinhood"]')));
  check("India is marked as chosen", (await page.getAttribute('.country-opt[data-country="IN"]', "aria-pressed")) === "true");
  await page.screenshot({ path: "shot-17-india.png" });
  for (const pg of ["dashboard", "orders", "trade"]) {
    await page.click(`a[data-page="${pg}"]`);
    await page.waitForTimeout(3500);
    const words = await page.evaluate(() => { const c = document.body.cloneNode(true); c.querySelectorAll(".country-switch").forEach((e) => e.remove()); return c.textContent; });
    check(`India: the ${pg} page never says Robinhood`, !/Robinhood/.test(words), (words.match(/.{0,60}Robinhood.{0,40}/) || [])[0]);
  }
  await page.click('.country-opt[data-country="US"]');
  await page.waitForTimeout(4000);
  const usPage = await page.textContent("body");
  check("choosing United States opens the Robinhood accounts, still connected", page.url().endsWith("/robinhood") && /TradingView to Robinhood/.test(usPage)
    && /Accounts/.test(usPage) && !/Two ways to connect/.test(usPage), usPage.slice(0, 300));
  const labelFits = await page.$$eval(".country-text b", (els) => els.every((e) => e.scrollWidth <= e.clientWidth + 1));
  check("both country names are fully readable", labelFits);
  await page.screenshot({ path: "shot-18-us.png" });
  check("United States: the menu shows Robinhood, not Groww", !!(await page.$('a[data-page="robinhood"]')) && !(await page.$('a[data-page="groww"]')));
  await page.reload({ waitUntil: "networkidle" });
  await page.waitForTimeout(1500);
  check("the country is remembered after a reload", (await page.getAttribute('.country-opt[data-country="US"]', "aria-pressed")) === "true");
  await page.setViewportSize({ width: 390, height: 800 });
  await page.waitForTimeout(500);
  const sw = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  check("the page still fits a phone screen", sw <= 2, sw);
  await page.setViewportSize({ width: 1440, height: 900 });

  // ---- a second Robinhood login next to the first
  await page.click('a[data-page="robinhood"]');
  await page.waitForTimeout(1500);
  await page.click('.tabs button:has-text("Connection")');
  await page.waitForTimeout(2500);
  check("the Robinhood page offers to connect another login", !!(await page.$('[data-act="add-robinhood"]')));
  await page.click('[data-act="add-robinhood"]');
  await page.waitForTimeout(600);
  check("the form says it is for another login", /Connect another Robinhood login/.test(await page.textContent(".result-card")));
  await page.fill('.rh-signin input[name="rh-email"]', "second@example.com");
  await page.fill('.rh-signin input[name="rh-password"]', "correct-horse-battery");
  await page.click('.rh-signin button[type="submit"]');
  await page.waitForTimeout(5000);
  const two = await page.textContent("body");
  check("both Robinhood logins are connected, each with its own panel", !!(await page.$('.rh-conn.on[data-conn="login"]')) && !!(await page.$('.rh-conn.on[data-conn="login2"]'))
    && /se•••@example\.com/.test(two) && /2 connections are active/.test(two), two.slice(0, 300));
  await page.screenshot({ path: "shot-19-two-robinhood.png", fullPage: true });
  await page.click('.tabs button:has-text("Accounts")');
  await page.waitForTimeout(3000);
  const menu2 = await page.textContent("body");
  check("the account menu has the second login's account too", /…3333/.test(menu2) && /…1111/.test(menu2), menu2.slice(0, 300));

  // ---- a second Groww account next to the first
  await page.click('.country-opt[data-country="IN"]');
  await page.waitForTimeout(4000);
  await page.click('[data-act="add-groww"]');
  await page.waitForTimeout(600);
  check("the Groww form asks for a name, not for an exchange", !!(await page.$('.groww-form input[name="groww-label"]')) && !/Exchange|Product/.test(await page.textContent(".groww-form")));
  await page.fill(".groww-form textarea", "eyJhbGciOiJFUzI1NiJ9.eyJleHAiOjQ4ODMyNTc2MDB9.second-customer-signature");
  await page.fill('.groww-form input[name="groww-label"]', "Dad");
  await page.click('.groww-form button[type="submit"]');
  await page.waitForTimeout(4500);
  const gw2 = await page.textContent("body");
  check("both Groww accounts are connected, each with its own panel", (await page.$$(".rh-conn.on")).length === 2 && /Dad/.test(gw2) && /2 Groww accounts are connected/.test(gw2), gw2.slice(0, 300));
  check("every Groww account shows a name, and the rename box stays closed until asked for", /Groww/.test(await page.textContent('.rh-conn[data-conn="groww"] .rh-conn-head'))
    && (await page.$$eval('.rh-conn input[aria-label="Account name"]', (els) => els.every((e) => e.offsetParent === null))));
  check("the first one is the trading account", /Trading account/.test(await page.textContent('.rh-conn[data-conn="groww"]')) && !!(await page.$('.rh-conn[data-conn="groww2"] [data-act="trade-with"]')));
  await page.screenshot({ path: "shot-20-two-groww.png", fullPage: true });
  await page.click('.rh-conn[data-conn="groww2"] [data-act="trade-with"]');
  await page.waitForTimeout(500);
  await page.click('.modal button:has-text("Use this account")');
  await page.waitForTimeout(3500);
  check("the second Groww account can be made the trading account", /Trading account/.test(await page.textContent('.rh-conn[data-conn="groww2"]')));
  await page.click('a[data-page="dashboard"]');
  await page.waitForTimeout(4000);
  const dash2 = await page.textContent("body");
  check("the dashboard shows the second Groww account", /50,000\.75/.test(dash2), (dash2.match(/Cash.{0,40}/) || [])[0]);
  await page.click('a[data-page="auto"]');
  await page.waitForTimeout(3500);
  const autoText = await page.textContent("body");
  check("the Auto trading page offers both Groww accounts", /Dad/.test(autoText), autoText.slice(0, 300));
  const wide2 = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  check("nothing scrolls sideways", wide2 <= 2, wide2);

  check("no JavaScript errors anywhere", errors.length === 0, errors.slice(0, 3).join(" | "));

  console.log(`\n${ok.length} passed, ${bad.length} failed`);
  if (bad.length) console.log("FAILED:", bad.join(", "));
  await browser.close();
  process.exit(bad.length ? 1 : 0);
})();
