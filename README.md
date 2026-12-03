# TradeBridge

TradeBridge turns TradingView alerts into real broker orders, automatically, in two countries.

| You trade in | Broker | How it connects | Money |
|---|---|---|---|
| **United States** | Robinhood Agentic Trading | OAuth sign-in, MCP | USD |
| **India** | Groww Trade API | Access token, or API key + secret / TOTP, REST | INR |

TradingView can only send a simple web message (a webhook) when an alert fires. Neither broker speaks that language. TradeBridge sits between them: it receives the alert, checks it against your safety limits, translates it into an order for *your* broker, and records everything. No AI model is involved at any point.

Each account picks its country once. Everything after that — the dashboard, the currency, the market hours, the tickers you may follow — follows from it, and two people can use the same install with different brokers.

```
TradingView alert
      │  HTTPS POST (JSON with the signal secret)
      ▼
Cloudflare Tunnel  ──►  TradeBridge on your PC (127.0.0.1)
                              │ 1. check secret, ticker, quantity, limits
                              │ 2. answer TradingView at once, queue the order
                              │ 3. build the order for the subscriber's broker
                              │ 4. validate it against that broker's own schema
                              ▼
         ┌────────────────────┴────────────────────┐
         ▼                                         ▼
Robinhood Agentic Trading            Groww Trade API
(MCP, OAuth, USD)                    (REST, access token, INR)
         │                                         │
         ▼                                         ▼
 Order in your Robinhood              Order on NSE / BSE in
 Agentic account                      your Groww account
```

## Contents

1. [What it does](#what-it-does)
2. [Choosing your country](#choosing-your-country)
3. [India: Groww](#india-groww)
4. [United States: Robinhood](#united-states-robinhood)
5. [Current status](#current-status)
6. [Requirements](#requirements)
7. [Install](#install)
8. [Daily use](#daily-use)
9. [The dashboard](#the-dashboard)
10. [Signals and auto trading](#signals-and-auto-trading)
11. [Accounts](#accounts)
12. [Connecting TradingView](#connecting-tradingview)
13. [Alert message format](#alert-message-format)
14. [Settings reference](#settings-reference)
15. [The activity log](#the-activity-log)
16. [Safety and security](#safety-and-security)
17. [Where data is stored](#where-data-is-stored)
18. [Command line](#command-line)
19. [Tests](#tests)
20. [Project structure](#project-structure)
21. [How it works inside](#how-it-works-inside)
22. [Troubleshooting](#troubleshooting)
23. [Roadmap](#roadmap)
24. [Known limits](#known-limits)

## What it does

- Receives TradingView webhook alerts and places orders at **Robinhood** (United States) or **Groww** (India), whichever the account is set to.
- Robinhood: **stock** and **single-leg option** orders, market / limit / stop / stop-limit, good-for-day or good-till-cancelled, regular, extended and 24 hour sessions.
- Groww: **stock** orders on NSE and BSE in the CASH segment, market / limit / SL / SL-M, whole shares, regular hours (9:15–15:30 IST).
- **Dry run mode** (the default): every alert is checked against the broker with read-only calls, but nothing is traded.
- Safety limits: maximum quantity, maximum order value, allowed symbols, cooldown, duplicate protection, daily order cap.
- **Pause switch**: stop acting on alerts instantly without closing the program.
- A local **dashboard** with live status, history, logs, broker account data, test orders and all settings.
- Stores every alert, order attempt and log line permanently in a local database.
- Keeps the broker login alive by itself (automatic token refresh, where the broker allows it).

## Choosing your country

The first thing a new account is asked is **where do you trade**. The answer sets the broker and everything that follows from it, and it can be changed later in **Settings → Country and broker**.

| | United States | India |
|---|---|---|
| Broker | Robinhood Agentic Trading | Groww Trade API |
| Money | USD, `$` | INR, `₹` |
| Smallest subscription | $500 | ₹5,000 |
| Fractional shares | Yes | No — every quantity is rounded down to whole shares |
| Sessions | Regular, extended, 24 hour market | Regular only, 9:15–15:30 IST, Monday to Friday |
| Options | Single-leg option orders | Not supported yet (FNO) |
| Closed trades and realized profit | Read from Robinhood | Worked out by TradeBridge from your own filled orders |
| Accounts | Several, one of them tradable | One Groww account per login |
| Dashboard page | **Robinhood** | **Groww** |

Switching country rebuilds the sidebar, swaps the broker page, re-reads the currency and drops the cached broker session, so nothing from the old broker is left behind. Your alerts, orders and logs are kept.

## India: Groww

Pick **India** and the **Groww** page replaces the Robinhood page in the sidebar.

### Connecting

Open [groww.in/trade-api/api-keys](https://groww.in/trade-api/api-keys) in your Groww profile. Groww offers two kinds of credential there, which gives TradeBridge three ways to sign in:

| Flow | What you paste | Daily step | Renews itself |
|---|---|---|---|
| **Access token** (the default) | The long token Groww shows under **Access token** | Paste a new one each morning | No |
| **API key + secret** | The key and its secret | Approve the key once a day on the Groww Cloud API keys page | Yes, until the daily approval lapses |
| **API key + TOTP secret** | The key and the base32 TOTP secret | None | Yes, always |

**Which to use.** The access token is the quickest way to see TradeBridge working, because there is nothing to approve — but Groww retires every access token at **6:00 AM India time**, so you paste a new one each day. For anything unattended use **API key + TOTP secret**: TradeBridge works out the 6-digit code itself from the base32 secret, so the token is renewed without you and nothing ever expires.

The Groww page tells you which flow is in use, when the current token dies, and shows a **Renew token** button only for the flows that can actually renew. Whatever you paste is stored only on this computer, in `storage/data/users/<id>/groww_auth.json`, and never leaves it except to Groww. Every attempt — success or failure — is written to the Logs page with Groww's own reply, so a refused key is never a silent failure.

A connection is only saved once it has been proved: TradeBridge reads your balance with the new credential first, and if that read fails, whatever was working before is put back.

### Exchange and product

Set on the Groww page and used for every new order:

| | Options |
|---|---|
| Exchange | NSE or BSE |
| Product | CNC (delivery), MIS (intraday), NRML (carry forward) |
| Segment | CASH only |

### Market hours and holidays

NSE and BSE run **9:15 to 15:30 IST, Monday to Friday**. A signal that arrives outside those hours is recorded and skipped rather than being refused by the exchange.

Exchange holidays change every year, so they are not built in. Put them on the **Tickers** page (or in `NSE_HOLIDAYS` in `.env`) as a comma-separated list of `YYYY-MM-DD` dates. Weekends are handled already.

### Tickers belong to a market

Each ticker in the administrator's list is a US ticker or an Indian one. A signal for a US ticker is traded only in Robinhood accounts, and a signal for an Indian ticker only in Groww accounts, so one TradingView webhook can serve both countries. People only see the tickers of their own market on the Auto trading page.

### Rate limits

Groww allows 10 order calls and 10 live-data calls per second, and 20 for everything else. TradeBridge holds itself to roughly 8 and 16 with a semaphore and a minimum gap between calls, so the limits are never reached and nothing extra is needed.

## United States: Robinhood

Pick **United States** and the **Robinhood** page appears. Press **Connect Robinhood**, sign in on Robinhood's own page and approve; the dashboard continues by itself.

Robinhood's server offers 95 tools. TradeBridge uses `place_equity_order` and `place_option_order` to trade, `review_*` and `cancel_*` on the Trade page, and read-only tools (`get_accounts`, `get_portfolio`, `get_equity_positions`, `get_option_instruments` and others) for lookups and the dashboard.

### Which account trades

Robinhood lets an agent **trade exactly one account**: the Agentic (MCP) account created during the first login. All other accounts are **read-only** to the agent, and Robinhood refuses orders for them. This is Robinhood's rule and cannot be changed in TradeBridge.

- The account switcher on the **Trade** and **Robinhood** pages lets you *view* any account: value, buying power, positions and orders.
- Orders, closes and cancels always use the Agentic account.
- To trade with money that sits in another account, move it into the Agentic account in the Robinhood app (Transfers).
- "Not enough buying power" means the Agentic account does not hold enough cash for the order.

## Current status

| Area | State |
|---|---|
| Bridge, safety checks, order pipeline | Built and tested |
| Groww (India): connect, holdings, balance, quotes, orders, order tracking | Built and tested end to end against a stand-in Groww server. **Not yet run against the real api.groww.in** |
| Groww: all three sign-in flows | Built and tested, including the failure messages Groww returns |
| Groww option (FNO) orders | Not supported; such alerts are refused with a clear message |
| Robinhood login and token refresh | Working against the real Robinhood server |
| Stock orders | Dry runs pass against Robinhood's real schema on the real account |
| Option orders | Dry runs pass. The Agentic account needs options trading turned on at Robinhood before live option orders can work |
| Dashboard | Built and tested in a browser (desktop and phone widths, light and dark) |
| Activity log (file, console and Logs page) | Built and tested for both brokers |
| Webhook over Cloudflare Tunnel | Verified end to end with a quick tunnel |
| First alert from TradingView itself | **To do** (see [Connecting TradingView](#connecting-tradingview)) |
| Manual orders (Trade page) | A real stock order was placed and accepted by Robinhood |
| Fill tracking and live page updates | Built and tested against a simulated broker. The order-status reads run against the real server from the first live order on |
| Accounts (sign up, sign in, connect a broker, separate data per person) | Built and tested with two accounts against simulated brokers, on one PC. Not yet tried with real second users or on a server |
| Automated tests | 5 suites, run by `run_tests.bat`. See [Tests](#tests) |
| Live trading by alerts | **Not started.** Dry run is on. No real order has been sent by an alert |

## Requirements

- Windows PC (also runs on Linux or a VPS).
- **Python 3.10 or newer.** 3.12 and 3.13 are the best-tested. On a Python released very recently some packages may have no prebuilt wheel yet; if `rpds-py` or `pydantic-core` fails to install, install Python 3.13 and run `setup.bat` again.
- **United States:** a US Robinhood account in good standing and a **Robinhood Agentic (MCP) account**. Robinhood creates it during the first login. The bridge can only trade money deposited in that account.
- **India:** a Groww account with the Trade API turned on, and a credential from [groww.in/trade-api/api-keys](https://groww.in/trade-api/api-keys).
- TradingView with webhook alerts (paid plan, two-factor sign-in on).
- `cloudflared` (Cloudflare Tunnel) or another way to give the bridge a public HTTPS address.

## Install

1. Double-click **`setup.bat`**. It creates `.venv`, installs the packages and creates `.env`.
2. Double-click **`start.bat`**. The app opens at `http://127.0.0.1:PORT/` (`PORT` is in `.env`; this install uses **8001**).
3. **Create the first account** on the page that opens. The first account is the administrator.
4. The next page asks **where do you trade**. Pick United States or India.
5. Connect the broker that goes with it, on the **Robinhood** or **Groww** page. The dashboard opens by itself.

Manual install, if you prefer:

```bat
cd D:\projects\tradeBridge
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
```

**Updating from an older copy.** Nothing is lost.

- The first account you create takes over the existing history, settings, webhook secret and Robinhood login, so TradingView alerts that already exist keep working.
- Older installs kept `data/` and `logs/` in the project root. The first start after updating moves them into `storage/data/` and `storage/logs/` and prints how many files it moved. A file that is in use (because another copy of the bridge is still running) is left where it is and moved on the next start, so nothing is ever lost in the middle.

## Daily use

| To do this | Do this |
|---|---|
| Start the bridge | `start.bat` (keep the window open) |
| Run every test | `run_tests.bat` (uses stand-in brokers, never your real account) |
| Open the dashboard | `http://127.0.0.1:8001/` |
| Let TradingView reach the bridge | **Start tunnel** on the Setup guide page (or `cloudflared tunnel --url http://localhost:8001` in a terminal) |
| Groww, access-token flow | Paste a new access token each morning on the **Groww** page |
| Stop acting on alerts quickly | **Pause** in the dashboard's top bar |
| Stop everything | Close the `start.bat` window |

The `start.bat` window must stay open and the PC must stay awake, or alerts are lost. A tunnel started from the dashboard stops when the bridge stops.

## The dashboard

Sign in first. Unless `DASHBOARD_REMOTE=true`, the pages open only on the PC that runs the app.

| Page | What it is for |
|---|---|
| **Dashboard** | Your portfolio, live: account value with a chart (1D, 1W, 1M, 3M, All), profit for the chosen period, open profit, realized profit, trades executed, win rate, holdings and closed trades. Below it the signal path (TradingView → TradeBridge → your broker), today's numbers, a 14-day activity chart, your limits, and the latest alerts and orders |
| **Auto trading** | Subscribe to the administrator's tickers with the amount you want to invest, and see money, profit and trades per subscription |
| **Orders** | Every order attempt with the exact arguments sent to the broker, the broker's answer, and the order's current state there: working, filled (with quantity and average price), cancelled or rejected. Filter by status, asset, live or dry run. Export to CSV |
| **Logs** | Every log line, with live updates, search and download. See [The activity log](#the-activity-log) |
| **Trade** | Place orders by hand, with live buying power, your positions and open orders |
| **Robinhood** *or* **Groww** | Your broker connection and its live read-only data. The page follows your country |
| **Settings** | Your account (name, password, sign out), country and broker, dry run, pause, safety limits, trading account, webhook secret. Administrators also see the server options |
| **Tickers** | Administrators only: the ticker list and every signal and what happened in each account |
| **Users** | Administrators only: the list of accounts, turn accounts off, allow or stop new accounts |
| **Setup guide** | Administrators only: a checklist from fresh install to live trading, tunnel and TradingView instructions, a connection check, and ready-to-copy alert messages |
| **Order tester** | Administrators only: send a stock or option order through the same pipeline as an alert |
| **Robinhood tools** / **Groww tools** | Administrators only: every tool the broker offers, with its arguments |

The top bar always shows the trading mode, the broker connection, the **Pause** button and the theme switch.

Pages update by themselves. The browser asks the bridge every 2 seconds whether anything changed (a new alert, a new order, a fill, a mode switch) and reloads the page data only then. No refresh is needed.

### The Groww page

Five tabs:

| Tab | What is on it |
|---|---|
| **Connection** | Connect or disconnect, which flow is in use, the masked credential, when the token expires, **Renew token** (only for the flows that can renew), and the exchange / product setting |
| **Account** | Your Groww account as Groww reports it |
| **Balance and margin** | Available balance and margin detail |
| **Holdings** | What you hold now |
| **Orders** | Groww's own order history |

Everything but Connection is read-only. Orders are placed on NSE or BSE in the CASH segment.

### The Robinhood page

Connect, log in again, refresh the token, disconnect. Live read-only account data: accounts, portfolio, positions, Robinhood's own order history, pending approvals.

### Portfolio numbers on the dashboard

The portfolio block reads the trading account from the broker every 10 seconds while the dashboard is open and updates in place.

| Number | Where it comes from |
|---|---|
| Portfolio value, cash, buying power | Robinhood `get_portfolio`, or Groww's margin detail |
| Holdings, price, value, profit per position | The broker's positions and quotes. Profit = (price − average cost) × shares |
| Open profit | Sum of the profit on stock positions held now, with the return on their cost |
| Realized profit, closed trades, win rate | Robinhood's own realized profit list (`get_pnl_trade_history`). Groww publishes none, so there the bridge matches its own filled sells against its filled buys, first in first out |
| Win rate | Closed trades with a profit ÷ closed trades with a profit or a loss |
| Trades executed | Real orders placed through TradeBridge that were filled |
| Chart | TradeBridge's own record of the account value: one point a minute while the dashboard is open, one every 5 minutes otherwise. Neither broker offers account-value history to an agent, so the chart starts on the day this feature was installed |
| Profit for the period | Change in open + realized profit between the first point of the period and now, so deposits and withdrawals do not count as profit. Shown as "change in value" when profit is unknown |

Option positions are listed, but they are not included in open profit yet.

**Closing positions from the dashboard.** Every stock in Holdings has a red **Close** button: after you confirm, it sends one real market sell order for all shares that are free to sell. **Close all** at the top of Holdings does the same for every stock position, one order after the other, with a progress bar. Its switch "Cancel all open orders first" cancels pending orders before selling, so shares tied to those orders are sold too. Keep the page open until it finishes. These buttons place real orders even when dry run is on, like the Trade page.

### The Trade page

Place orders by hand. Shows buying power, your positions with **Close** and **Buy more** buttons, and open orders with **Cancel**. On Robinhood, "Review with Robinhood" asks the broker to check an order without placing it.

For the United States the **session is picked from the clock** (New York time, NYSE holidays and half days 2026-2028): regular hours, extended hours (pre-market 7:00-9:30, after-hours 16:00-20:00) or the 24 hour market (20:00-7:00). Outside regular hours the order becomes a **limit order at the current ask (buy) or bid (sell)**, so it fills at once; the price follows the quote every 5 seconds until you type your own. Only whole shares trade outside regular hours.

India has no extended session: outside 9:15–15:30 IST the market is closed and the page says so.

Orders from this page are real, even when dry run is on, and the alert limits do not apply to them.

### Order statuses

| Status | Meaning |
|---|---|
| Dry run | Checked and logged, nothing sent |
| Working | The broker accepted the order and it is not finished yet |
| Partly filled | Some of the quantity is filled, the rest is still working |
| Filled | Done. The row shows the filled quantity and the average price |
| Cancelled | Cancelled at the broker (by you, by the broker, or expired) |
| Rejected by the broker | The request was accepted and then the order was rejected |
| Awaiting approval | Robinhood only: Trade approvals is on. Approve the order in the Robinhood app |
| Approval expired | Robinhood only: not approved within a day |
| Failed | The broker refused the request (for example "Not enough buying power") |
| Login needed / Config error / Error | Nothing was sent. The row says why |
| Sent | Placed, but the broker's answer had no order id to follow (rare) |

After an order is placed the bridge reads its state from the broker: every 2 seconds for the first 2 minutes, every 6 seconds for half an hour, then less often, for up to 7 days. Orders placed before this feature existed are picked up at the next start.

## Signals and auto trading

TradingView sends every alert to **one** admin webhook. The administrator keeps a list of tickers. Every person can **subscribe** to a ticker with the amount they want to invest (at least $500, or ₹5,000), and each buy or sell signal for that ticker is traded in every subscriber's own broker account.

| Who | Does |
|---|---|
| Administrator | **Tickers** page: add or remove tickers and their market, turn a ticker off (no new buys, sells still go out), copy the webhook URL, the signal secret and the alert message, edit the NSE holiday list, send a buy or sell by hand, see every signal and what happened in each account |
| Everyone | **Auto trading** page: see the money available to subscribe, subscribe to a ticker, see money now, profit and trades, pause, change the size, unsubscribe. The **Pause** button in the top bar pauses all auto trading for that person |

**TradingView alert.** Webhook URL from the Tickers page. Message, for a strategy:

```json
{"secret": "SIGNAL_SECRET", "ticker": "{{ticker}}", "side": "{{strategy.order.action}}", "price": "{{close}}", "id": "{{ticker}}-{{strategy.order.id}}-{{timenow}}"}
```

`ticker` must be in the administrator's list. `side` is `buy` or `sell`. A signal for a ticker that is not in the list is refused and shown on the Tickers page. The same ticker and side again within 15 seconds (or the same `id`) is dropped as a duplicate.

**Money per follower, kept separately for every person and ticker:**

| Step | What happens |
|---|---|
| Subscribe | The person chooses the subscription size, e.g. $5,000. That is the subscription's money. Before it is saved TradeBridge checks: the broker is connected; at least the market's minimum and enough for one share; no open position in that ticker at the broker ("Please close the open position to subscribe", with a one-click **Close position** button); the size is not more than the money available (buying power minus cash already set aside for the person's other subscriptions; otherwise "Please add balance or reduce the subscription size"). Changing the size runs the same checks |
| Buy signal | Spend 95 % of the money on whole shares (5 % is kept back so a moving price never needs more than the person has; the administrator can change the 5 %) |
| Sell signal | Sell exactly the shares this subscription bought |
| After the sale | Money = cash left + sale proceeds. Profit makes the next buy bigger, a loss makes it smaller |

Example: $5,000 → buy 118 at $40 ($4,720, $280 left) → sell at $44 ($5,192) → money $5,472 → next buy 95 % of $5,472 = 129 shares.

Only one position at a time per ticker: a buy while holding, or a sell while not holding, is skipped and recorded. Signals are traded live, whatever the person's dry-run setting.

- **United States.** Regular hours use **market** orders. In extended hours and the 24 hour market Robinhood runs only limit orders, so there a limit at the ask (buy) or bid (sell) is used.
- **India.** Market orders inside 9:15–15:30 IST. Outside those hours, at the weekend, or on a holiday in the list, the signal is skipped and recorded.

If the person sold the shares outside TradeBridge, the sell fails with a clear note.

Personal TradingView webhooks are gone: only the signal secret is accepted. On an upgrade the first administrator's old secret becomes the signal secret, so the existing alert keeps reaching TradeBridge; add its ticker on the Tickers page.

## Accounts

TradeBridge is multi-user. Each person creates an account with an email and a password and gets, separately from everyone else:

- an own country and broker connection
- an own webhook secret (the secret inside a TradingView alert decides whose alert it is; the webhook URL is the same for everyone)
- own settings: dry run, pause, limits, trading account
- own alerts, orders, logs and portfolio history, in an own database file
- an own dashboard

| Flow | What happens |
|---|---|
| First visit | **Create the first account**. It becomes the administrator |
| Sign up | Anyone who can open the app can create an account (the administrator can turn this off on the **Users** page) |
| After signing in | **Where do you trade** until a country is chosen, then **connect your broker** until one is connected (or skipped) |
| Connect, India | Paste a Groww credential on the Groww page. Nothing leaves this computer except calls to Groww |
| Connect, United States | Click **Connect Robinhood**, sign in on Robinhood's own page, approve. On the same computer the app continues by itself. From another computer the browser ends on a `127.0.0.1` page that does not load: copy that address and paste it into the box on the Connect page |
| Sign out | The button next to your name at the bottom of the sidebar |

The **administrator** additionally sees the **Users** page (who has an account, broker connected or not, turn an account off, make someone an administrator, allow or stop new accounts) and the server settings (public address, tunnel, port). An administrator cannot see other people's portfolios, orders or secrets.

One Robinhood sign-in runs at a time, because Robinhood sends every sign-in back to the same local port. A second person who clicks Connect during those seconds is asked to try again in a minute. Groww has no such limit, because nothing is redirected.

**Using it from other computers.** By default the pages open only on the PC that runs the app; through the tunnel only `/webhook` is reachable. To let people sign in through your tunnel or server address, set `DASHBOARD_REMOTE=true` in `.env` and restart. Do this only over `https`. Robinhood's sign-in for this kind of app returns to `127.0.0.1`, so remote users finish connecting by pasting the address, as described above. Whether Robinhood accepts many people connecting through one hosted app is Robinhood's decision; read their Agentic Trading terms before you offer this to others.

## Connecting TradingView

1. In the dashboard open **Setup guide** and press **Start tunnel**. The bridge runs `cloudflared` for you, reads the public address (like `https://some-words.trycloudflare.com`) and saves it as **Public address**. Turn on "Start the tunnel together with the bridge" to have `start.bat` do this every time.
2. By hand instead: run `cloudflared tunnel --url http://localhost:8001` in a terminal and save the address it prints in **Settings**.
3. Press **Check connection** in Setup guide.
4. In TradingView create an alert. Under **Notifications** turn on **Webhook URL** and paste `https://some-words.trycloudflare.com/webhook`.
5. Replace the alert's **Message** with one of the messages from **Setup guide** (the copy button includes your secret).
6. When the alert fires it appears on the **Alerts** page.

A quick tunnel gets a **new address every time it starts**. When it changes, update Settings and every TradingView alert. See the [roadmap](#roadmap) for a permanent address.

## Alert message format

The message must be JSON.

Strategy alert:

```json
{
  "secret": "YOUR_WEBHOOK_SECRET",
  "symbol": "{{ticker}}",
  "side": "{{strategy.order.action}}",
  "qty": "{{strategy.order.contracts}}",
  "price": "{{close}}",
  "id": "{{strategy.order.id}}-{{timenow}}"
}
```

Option order (one contract, one leg; United States only):

```json
{
  "secret": "YOUR_WEBHOOK_SECRET",
  "asset": "option",
  "symbol": "SPY",
  "side": "buy",
  "qty": 1,
  "order_type": "limit",
  "limit_price": 1.25,
  "expiration": "2026-12-18",
  "strike": 600,
  "option_type": "call"
}
```

| Field | Needed | Meaning |
|---|---|---|
| `secret` | Yes | Your webhook secret |
| `symbol` | Yes | Ticker. An exchange prefix such as `NASDAQ:` or `NSE:` is removed |
| `side` | Yes | `buy` or `sell` |
| `qty` | Yes | Shares or contracts |
| `order_type` | No | `market` (default), `limit`, `stop_market` (or `stop`), `stop_limit` |
| `limit_price`, `stop_price` | For limit and stop orders | Prices |
| `time_in_force` | No | `gfd` (default) or `gtc` |
| `market_hours` | No | `regular_hours` (default), `extended_hours`, `all_day_hours`. United States only; only limit orders work outside regular hours |
| `price` | No | Current price, used only for the maximum order value check |
| `id` | No | Any unique text. A repeated id is ignored |
| `asset` | For options | `option` |
| `expiration`, `strike`, `option_type` | For options | `YYYY-MM-DD`, strike price, `call` or `put`. Or send the contract's `option_id` instead |
| `position_effect` | No | `open` or `close`. By default buy opens and sell closes |

Each broker's own rules still apply. Robinhood: fractional shares only with market orders in regular hours; limit and stop orders take whole shares; options trade whole contracts. Groww: whole shares only, CASH segment, no options.

## Settings reference

Personal settings are saved with each account and changed on the Settings page. Server settings live in `.env`; an administrator can change most of them in the dashboard. In the table, **P** = personal, **S** = server.

| Setting | Default | Meaning |
|---|---|---|
| `COUNTRY` (P) | US | `US` trades through Robinhood in dollars, `IN` through Groww in rupees |
| `WEBHOOK_SECRET` (P) | random | Every alert must contain it. Change it in Settings with **New secret** |
| `DRY_RUN` (P) | true | true: nothing is traded. Turning it off in the dashboard requires typing `LIVE` |
| `TRADING_PAUSED` (P) | false | true: alerts are recorded but ignored |
| `MAX_QTY` (P) | 1 | Largest quantity in one order |
| `MAX_ORDER_USD` (P) | 0 | Largest order value, in the account's own currency (so rupees for a Groww account, despite the name). 0 turns it off. Needs `price` in the alert |
| `ALLOWED_SYMBOLS` (P) | empty | Comma-separated list. Empty allows any symbol |
| `COOLDOWN_SECONDS` (P) | 5 | The same symbol and side again inside this time is ignored |
| `MAX_ORDERS_PER_DAY` (P) | 20 | Daily cap on real orders. 0 means no cap |
| `ROBINHOOD_ACCOUNT_NUMBER` (P) | empty | Empty: use the one account Robinhood lets the agent trade. Not used by Groww |
| `HOST` (S) | 127.0.0.1 | Where the server listens. Keep as is behind a tunnel |
| `PORT` (S) | 8000 | Port on `127.0.0.1`. Changing it needs a restart |
| `LOG_LEVEL` (S) | INFO | `INFO` is normal. `DEBUG` also records every single call made to Robinhood or Groww |
| `ONLY_TRADINGVIEW_IPS` (S) | false | Accept webhooks only from TradingView's published addresses |
| `BEHIND_PROXY` (S) | true | Read the sender's real address from the tunnel's headers |
| `GROWW_API_BASE` (S) | https://api.groww.in | The Groww Trade API address. Normally left alone |
| `NSE_HOLIDAYS` (S) | empty | NSE / BSE holidays as `YYYY-MM-DD`, comma separated. Also editable on the Tickers page |
| `PUBLIC_URL` (S) | empty | Your tunnel address, used to show the webhook URL |
| `ALLOW_SIGNUP` (S) | true | Anyone can create an account. Also a switch on the Users page |
| `DASHBOARD_REMOTE` (S) | false | Let people sign in through the tunnel or a server address. Use only with `https` |
| `OPEN_DASHBOARD` (S) | true | Open the dashboard in the browser on start |
| `TUNNEL_AUTOSTART` (S) | false | Start the Cloudflare tunnel with the bridge and save its address |
| `ROBINHOOD_MCP_URL`, `OAUTH_*` | | Normally left alone |

Groww credentials are deliberately **not** in `.env`: every person adds their own on the Groww page, so one install can serve several Groww accounts.

## The activity log

Every log line goes to three places at once:

| Where | What is there | Kept |
|---|---|---|
| `storage/logs/bridge.log` | Everything, as text | Rotated at 5 MB, 5 old files kept |
| The `start.bat` window | Everything, as it happens | Until you close it |
| The **Logs** page, per account | Everything TradeBridge itself writes, plus warnings and errors from libraries | In that account's database, never deleted automatically |

TradeBridge writes under four names — `bridge` (the engine), `dashboard` (the web layer), `groww` and `rh_client` (the brokers) — and all four reach the Logs page. Anything else, such as a noisy HTTP library, only reaches it as a warning or an error, so the page cannot be flooded.

**What is logged.** Every webhook request and its outcome; every safety check that refused something and why; every order attempt with its arguments and the broker's exact reply; every token fetch, renewal and failure; every connect attempt, including the status code, the broker's own error code and a snippet of its raw reply; every country switch and settings change; and every fill picked up by the order tracker.

**When something is refused.** Set `LOG_LEVEL=DEBUG` in `.env` and restart. Every single call to Robinhood or Groww is then recorded with its URL, its arguments and the full answer, which is what you want while working out why a key or an order was turned down. Put it back to `INFO` afterwards; `DEBUG` writes a lot.

Secrets are never logged: webhook secrets, API secrets, TOTP secrets and tokens are masked or left out entirely.

The **Logs** page has live updates, free-text search and a download button (`/api/logs/export.txt`).

## Safety and security

**Order safety**

- Dry run is the default. Real trading must be turned on deliberately.
- Every alert passes the limits above before anything is built.
- Order arguments are validated against the broker's own tool schema before sending. A mismatch is refused, never sent.
- An order is **never retried** after it was sent. Each order also carries a unique reference id, so it cannot be placed twice.
- Orders are processed one at a time. TradingView is answered immediately.
- An alert cannot choose the account. The account comes from your settings or from the broker.
- Robinhood's **Trade approvals** setting (in the Agentic account's Agent Settings) adds a manual approval in the Robinhood app for each order. The bridge reports such orders as waiting for approval.
- Groww order calls are rate-limited well inside Groww's own limits, so an order is never lost to a 429.

**Access**

- Every page and every data request needs a signed-in account. Passwords are stored only as salted scrypt hashes. A session is a random token in an `HttpOnly`, `SameSite=Strict` cookie (also `Secure` over https); the server keeps only its hash. Sessions last 30 days and end at sign-out; changing the password signs out all other browsers.
- Each request works only with the signed-in person's database, settings and broker login. They are separate files per account, so one account's data cannot appear in another's.
- Eight wrong passwords for one email or from one address block further tries for 15 minutes. Wrong webhook secrets are limited the same way.
- The bridge listens on `127.0.0.1` only.
- Through the tunnel the internet can reach **only** `/webhook`. Dashboard pages and data return "Not Found" to any request that arrives through a tunnel or proxy.
- Dashboard actions need a same-origin request with a custom header, so another website open in your browser cannot send orders through it.
- The webhook secret is compared in constant time and is never written to logs or the database.
- Each broker login is stored in `storage\data\users\<id>\`. Whoever can read the `storage/data` folder can trade those accounts. Keep the folder private, never share it, and on a server restrict it to the app's own user. The credential files are written with owner-only permissions where the operating system supports it.

## Where data is stored

| File | Content |
|---|---|
| `storage\data\accounts.db` | Accounts, sessions, personal settings, tickers and their market, subscriptions (money, shares, profit per person and ticker), every signal and its result per account |
| `storage\data\users\<id>\bridge.db` | One database per account: `alerts`, `orders`, `logs`, `portfolio_points`. Nothing is deleted automatically |
| `storage\data\users\<id>\robinhood_auth.json` | That account's Robinhood login tokens (private) |
| `storage\data\users\<id>\groww_auth.json` | That account's Groww credential and access token (private) |
| `storage\data\tools.json` | The tool list last read from Robinhood |
| `storage\logs\bridge.log` | Text log, rotated at 5 MB |
| `storage\logs\orders.jsonl` | One JSON line per order attempt |
| `.env` | Server settings (private) |

Back up the `storage` folder to keep your history. `_backup/` holds copies taken before big changes. Deleting `storage` starts the install over from nothing.

## Command line

`manage.bat` is a shortcut for `python artisan.py`. Commands work for the administrator's account, or for the account named with `--user EMAIL` **before** the command, for example `manage.bat --user ali@example.com status`. `manage.bat users` lists the accounts.

| Command | What it does |
|---|---|
| `manage.bat users` | List the accounts |
| `manage.bat country US` / `manage.bat country IN` | Choose Robinhood (United States) or Groww (India) for this account |
| `manage.bat groww --api-key K --api-secret S` | Connect Groww. Use `--totp-secret` instead of `--api-secret` for the TOTP flow, and `--exchange` / `--product` to change NSE / CNC |
| `manage.bat login` | Robinhood login from the terminal (`--manual` to paste the address, `--no-browser` to only print the link). The Connect page in the app does the same |
| `manage.bat status` | Check the login and the connection, and when the token expires |
| `manage.bat accounts` | Show your accounts and which one the agent can trade |
| `manage.bat tools` | Read the tool list from your broker |
| `manage.bat show TOOL` | Show one tool's arguments |
| `manage.bat test --symbol RELIANCE --side buy --qty 1` | Dry-run test order (`--live` for a real one, asks for `YES`) |
| `manage.bat call TOOL "{...}"` | Call one broker tool directly |
| `manage.bat logout` | Delete the saved login |

The Groww **access-token** flow is on the dashboard only, because the token has to be copied from Groww by hand each morning; the command line takes an API key.

## Tests

```bat
run_tests.bat
```

It starts a stand-in Groww server on `127.0.0.1:9123` so **nothing ever touches the real api.groww.in or Robinhood**, wipes `storage/` first and runs each suite on its own port. Your real data and real accounts are never involved.

| Suite | What it proves |
|---|---|
| `tests/test_groww_engine.py` | The token flows, the TOTP code against the RFC 6238 test vectors, Groww → TradeBridge field mapping, orders, fills and Indian market hours |
| `tests/test_dashboard_http.py` | The dashboard API end to end: sign up, pick a country, connect, subscribe, trade, export |
| `tests/test_routes_smoke.py` | Every page and API route the dashboard uses answers without a 404 or a 500, in 80 checks. This is what catches a helper that went missing when a file was split |
| `tests/test_us_regression.py` | Robinhood behaves exactly as it did before Groww existed |
| `tests/test_ui.js` | The real dashboard in a real browser (Playwright): the country picker, the Groww form in all three flows, the sidebar swap, currency formatting |

`tests/mock_groww.py` is the stand-in Groww server; `tests/run_all.py` is what `run_tests.bat` runs. The browser suite is skipped with a note if Node or Playwright is not installed; the four Python suites always run.

## Project structure

The layout follows the same idea as a Laravel project. `STRUCTURE.md` has the full map
and a "I want to change... so open..." table; the short version:

| Folder | What is in it |
|---|---|
| `serve.py`, `artisan.py` | the two entry points: run the bridge, run a command |
| `bootstrap/` | builds the application (`application.py`) and sets up logging (`logging.py`) |
| `config/` | settings (`config/__init__.py`) and the order templates (`config/orders.json`) |
| `app/brokers/` | Robinhood and Groww, plus which country uses which (`__init__.py`) |
| `app/models/` | everything stored: accounts, settings, tickers, orders, logs |
| `app/services/` | the work itself: the order engine, alerts, signals, profit maths, the tunnel |
| `app/http/` | the dashboard: `kernel.py` for the shared parts, one controller per area |
| `public/` | what the browser downloads: `index.html`, `css/`, `js/`, `fonts/` |
| `storage/` | written while running: `data/` (databases and logins), `logs/` |
| `tests/` | every suite, run with `run_tests.bat`. Nothing touches a real broker |

Imports only ever point one way: `bootstrap -> http -> services -> models -> config`,
with `app/brokers/` as a leaf that nothing inside depends on. The order engine does not
know the web layer exists, so a change to a page can never change how an order is placed.

**Adding a third broker** means adding one file in `app/brokers/` that answers the same
tool names the others do, and one entry in `app/brokers/__init__.py`. Nothing in
`app/services/` or `app/http/` has to change — which is how Groww was added.

## How it works inside

1. `POST /webhook` reads the JSON, checks the IP rule and the secret, then the pause switch.
2. `orders.parse_signal` validates symbol, side, quantity, order type and prices, and applies the limits. `Guards` applies cooldown, duplicate ids and the daily cap. Every outcome is saved as an alert.
3. The accepted signal goes into a queue and TradingView gets its answer.
4. A single worker sends the order through that account's broker session. For Robinhood that is one shared MCP session, kept open and reused by the dashboard too, so there is no login handshake per request; it reconnects by itself when the token changes or the connection drops. For Groww it is a signed REST client with the same rate limiter. Read calls are retried once on a fresh connection; order calls are never retried.
5. The worker finds the trading account and, for options, the contract id.
6. `orders.build_tool_call` fills the template from `orders.json`; the result is validated against the tool's JSON schema.
7. In dry run the worker stops here. Otherwise it calls the order tool once.
8. The attempt and the broker's answer are saved as an order.
9. A tracking task follows every placed order until it is filled, cancelled or rejected, and saves the state, filled quantity and average price.

A background task refreshes the broker token before it expires, where the flow allows it.

**Why Groww needed almost no new code outside its own file.** `GrowwSession` answers the
same tool names Robinhood's MCP server does (`place_equity_order`, `get_accounts`,
`get_equity_positions` and so on) and maps Groww's fields onto the shapes the rest of the
app already expects. The order engine, the order tracker, the dashboard and auto trading
therefore work unchanged, whichever broker an account uses.

## Troubleshooting

| You see | What to do |
|---|---|
| `No module named 'dotenv'` | Packages are not installed. Run `setup.bat` again |
| `rpds-py` or `pydantic-core` fails to install | Python is too new for a prebuilt package. Install Python 3.13 and run `setup.bat` again |
| `error while attempting to bind on address` | The port is in use. Change `PORT` in `.env` and restart |
| `{"detail":"Not Found"}` on `/webhook` | Another program answered. Check the port in the URL |
| `Unauthorized` | The secret in the alert does not match Settings |
| The Logs page is empty | Nothing has happened yet, or `LOG_LEVEL` is not `INFO`/`DEBUG`. Every connect attempt is logged, so try connecting and look again |
| Groww: **HTTP 400** with no detail | Update to this version. The Groww page now shows Groww's own status, error code and reply. The usual cause is pasting an **access token** into the **API key** box: pick the matching flow in "How you sign in" |
| Groww: `refused the API key` | With the key + secret flow the key needs approving once a day at groww.in/trade-api/api-keys. Approve it, then press **Renew token**. The TOTP flow has no daily step |
| Groww: `your access token has expired` | The access-token flow ended its day at 6:00 AM IST. Make a new token at groww.in/trade-api/api-keys and paste it again, or move to the TOTP flow so this stops happening |
| Groww: connected, then shows disconnected | Fixed in this version: a pasted access token saves no API key, and five checks were testing only for the key. Update and connect again |
| Groww: `trades whole shares only` | India has no fractional shares. Send a whole number in `qty`, or let auto trading work it out |
| Groww: a signal was skipped as `Market closed` | NSE and BSE run 9:15–15:30 IST, Monday to Friday. Add exchange holidays on the Tickers page |
| Dashboard says the broker is offline | Open the **Robinhood** or **Groww** page and connect |
| Forgot a password | There is no email reset yet. An administrator can turn the account off; a new password currently needs a new account. Do not lose the administrator's password |
| "Unsuccessful HTTP response" on Robinhood's site | Robinhood's page failed. Retry, try a private window, or contact Robinhood |
| `Server disconnected` during login | Network problem reaching the broker. Try again |
| `No active option contract found` | Check expiration, strike and call/put |
| Orders wait for approval | Trade approvals is on in the Robinhood app |
| TradingView alert never arrives | Tunnel not running, address changed, or the message is not valid JSON. Use **Check connection** in Setup guide |
| In PowerShell `curl -X` fails | Use `Invoke-RestMethod`, or run the command in Command Prompt |
| Something broke after a file was moved | Run `run_tests.bat`. The route smoke suite walks every route the dashboard uses and names the one that fails |

## Roadmap

**Next**

1. Connect the real Groww account and place one small live order by hand.
2. Create the first real TradingView alert and confirm it arrives.
3. Run in dry run for several days and review Alerts and Orders.
4. Fund the trading account. Ask Robinhood for options trading on it if options are wanted.
5. Create a new webhook secret before going live.
6. Go live with small size, and Trade approvals on for Robinhood.

**Planned improvements**

- **Permanent address**: a named Cloudflare Tunnel on your own domain, or a VPS, so the webhook URL never changes and the bridge runs around the clock.
- **Run as a service** (Windows service or systemd) so it starts with the machine and restarts after a crash.
- **Notifications** (email, Telegram or Discord) for fills, failures and an expired token — which matters most for the Groww access-token flow.
- **Groww FNO** so Indian accounts can trade options too.
- **Options check**: refuse option alerts up front when the account has no options level.
- **Position-aware rules**: do not sell what is not held, cap position size per symbol, flatten at market close.
- **Dollar-based orders** and bracket orders (take profit and stop loss).
- **Multi-leg option strategies** and crypto orders.
- **Profit per symbol** and option positions in open profit.
- **Database backup** and optional clean-up of old log lines.
- **Password reset by email** and email verification (needs a mail server).
- **Hosting for many users**: an https server, encrypted token storage, and a review of each broker's terms for multi-user apps.

## Known limits

- Groww has only been exercised against a stand-in server, not yet against the real `api.groww.in`. The first live connection is the real test.
- Groww's option (FNO) segment is not wired up, so option alerts from Indian accounts are refused.
- Groww publishes no realized-profit list, so closed trades and win rate for Indian accounts are worked out from TradeBridge's own filled orders. Shares bought outside TradeBridge have no known cost and are left out.
- The Groww access-token flow cannot renew itself: a token has to be pasted each day after 6:00 AM IST. Use the TOTP flow for unattended trading.
- NSE and BSE holidays are not built in; add them on the Tickers page so signals on a closed day are skipped cleanly.
- Robinhood has not published developer documentation for the Agentic Trading server. Tool names and arguments were read from the live server and may change; `manage.bat tools` refreshes them and schema validation catches mismatches.
- The Agentic account is a cash account. Selling shares bought with unsettled funds can cause good-faith violations.
- Cooldown, duplicate ids and the queue are kept in memory and reset on restart. The daily order count survives restarts.
- The bridge executes whatever the alert says. A wrong strategy produces wrong orders.

This software is a tool, not financial advice. Automated trading can lose money quickly. Start with dry runs and small sizes.