# ProfitBridge

ProfitBridge turns TradingView alerts into real broker orders, automatically, in two countries.

| You trade in | Broker | How it connects | Money |
|---|---|---|---|
| **United States** | Robinhood | Robinhood Agentic Trading (OAuth sign-in, MCP), **or** Robinhood email + password (REST) | USD |
| **India** | Groww Trade API | Access token, or API key + secret / TOTP, REST | INR |

TradingView can only send a simple web message (a webhook) when an alert fires. Neither broker speaks that language. ProfitBridge sits between them: it receives the alert, checks it against your safety limits, translates it into an order for *your* broker, and records everything. No AI model is involved at any point.

Each account picks its country once. Everything after that — the dashboard, the currency, the market hours, the tickers you may follow — follows from it, and two people can use the same install with different brokers.

```
TradingView alert
      │  HTTPS POST (JSON with the signal secret)
      ▼
https://profitbridge.ai/webhook
      │  Nginx (SSL via Let's Encrypt) reverse-proxies to 127.0.0.1:8000
      ▼
ProfitBridge on the server (127.0.0.1:8000)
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

## Deployment status (live)

This is the real, current state of the production deployment — kept accurate so anyone picking this up, including a future chat session, has the full picture without re-asking or re-discovering any of this.

| Item | Value |
|---|---|
| **Live URL** | **https://profitbridge.ai** and **https://www.profitbridge.ai** — both working, serving the real app over HTTPS |
| Domain | `profitbridge.ai`, registered at Njalla (renews yearly, ~€150/yr for `.ai`) |
| DNS | Managed at Njalla (not Cloudflare). A + AAAA records for both `@` and `www` point at the server. Already propagated and confirmed working |
| Project name | **ProfitBridge** everywhere in the code, dashboard and docs (renamed from TradeBridge on 2026-12-03, after getting `profitbridge.ai`). Local folder: still `D:\projects\tradeBridge` for now (rename planned later). Server folder: `/root/apps/profitbridge` |
| Server name | `tradebridge-prod` (historical name from before the ProfitBridge rename; kept as-is, doesn't affect anything) |
| Provider | Njalla |
| Server OS | Ubuntu 24.04.5 LTS |
| Server IPv4 | `45.142.140.74` |
| Server IPv6 | `2a0a:3840:8078:140::2d8e:8c4a:1337` |
| Reverse DNS | `2d8e8c4a.host.njalla.net` |
| Plan | 4.5 TB traffic/month, ~€45/month |
| SSH access | Key-only (`root`), dedicated key `tradebridge_key` (ed25519), fingerprint `SHA256:rkGpVNuF4VfUwt4/W1A2SVdbK2f0t3xM+6hXmQrXO0M` |
| Firewall | `ufw` active: OpenSSH (22), 80/tcp, 443/tcp allowed. Port 8000 (the app itself) is **not** exposed — only reachable via Nginx |
| Python | 3.12 (`python3.12`, `python3.12-venv`, `python3.12-dev` installed) |
| Build tools | `build-essential`, `git`, `curl`, `nano`, `tree` installed |
| Web server | **Nginx** installed, configured as a reverse proxy (see [Server folder layout](#server-folder-layout-multiple-projects) below) |
| SSL | **Let's Encrypt, via Certbot** (`certbot --nginx`). Certificate covers `profitbridge.ai` and `www.profitbridge.ai`, auto-renews via a systemd timer, expires 2027-03-03 (will auto-renew well before then) |
| Tunnel (`cloudflared`) | Installed (`/usr/local/bin/cloudflared`, version 2026.11.2) but **not currently used** — the live domain goes through Nginx + Certbot instead, not a Cloudflare Tunnel. Left installed in case it's wanted later (e.g. to hide the origin IP) |
| Source control | GitHub, private repo: `github.com/naeemijaz/profitbridge` |
| App location on server | `/root/apps/profitbridge/` — see folder layout below |
| Python virtualenv | `/root/apps/profitbridge/.venv/`, dependencies installed from `requirements.txt` |
| `.env` on server | `DASHBOARD_REMOTE=true`, `PUBLIC_URL=https://profitbridge.ai`, `PORT=8000`. Everything else left at defaults from `.env.example` |
| Process manager | **systemd**, unit file `/etc/systemd/system/profitbridge.service`, enabled (starts on boot) and running |
| App status right now | Running, reachable at the live URL, admin account created, logged in. **Country not yet chosen, no broker connected yet** |
| Live trading | **Not started.** No broker connected, no alert sent, nothing beyond login has happened in the app itself |

## Server folder layout (multiple projects)

The server is intended to host more than one project, each in its own folder under `/root/apps/`, each with its own Nginx site config and its own port. This keeps everything cleanly separated so a second project (e.g. a future subdomain) doesn't collide with this one.

```
/root/apps/
└── profitbridge/              ← this project
    ├── .venv/                 (Python virtualenv, not in git)
    ├── .env                   (server settings, not in git — has DASHBOARD_REMOTE=true, PUBLIC_URL, PORT=8000)
    ├── .git/                  (cloned from github.com/naeemijaz/profitbridge)
    ├── .gitignore
    ├── app/                   (brokers, models, services)
    ├── bootstrap/
    ├── config/
    ├── public/                (index.html, css, js, fonts — browser-facing assets)
    ├── storage/               (databases, logs — not in git)
    │   ├── data/
    │   └── logs/
    ├── tests/
    ├── artisan.py
    ├── serve.py               (entry point — this is what the systemd service runs)
    ├── requirements.txt
    ├── README.md              (this file)
    └── STRUCTURE.md
```

**When a second project is added** (for a subdomain like `second.profitbridge.ai` or a separate domain), it goes in a sibling folder:

```
/root/apps/
├── profitbridge/      ← port 8000, profitbridge.ai
└── second-project/    ← its own port (e.g. 8002), its own subdomain
```

Each gets:
- its own `.venv/` and `.env`
- its own systemd unit (`/etc/systemd/system/<name>.service`)
- its own Nginx config in `/etc/nginx/sites-available/<name>`, symlinked into `/etc/nginx/sites-enabled/`
- its own `server_name` in that Nginx config (so Nginx routes by hostname to the right port)

### Relevant system file locations (outside the project folder)

| File | What it is |
|---|---|
| `/etc/systemd/system/profitbridge.service` | The systemd unit that keeps ProfitBridge running, restarts on crash, and starts it on boot |
| `/etc/nginx/sites-available/profitbridge` | The Nginx reverse-proxy config: `profitbridge.ai` / `www.profitbridge.ai` → `127.0.0.1:8000`. Certbot auto-edited this to add the SSL block |
| `/etc/nginx/sites-enabled/profitbridge` | Symlink to the above — this is what actually activates the config |
| `/etc/letsencrypt/live/profitbridge.ai/` | The SSL certificate and key (`fullchain.pem`, `privkey.pem`), managed automatically by Certbot |
| `~/.ssh/tradebridge_key` (on your Windows machine) | The private SSH key used to log into the server |

## Commands used to get here (for reference / repeating on a new box)

These are the exact commands that were run to reach the current state, in order. Useful if this ever needs to be rebuilt from scratch, or replicated for a second project.

```bash
# --- Base system setup ---
apt update && apt upgrade -y
apt install -y python3.12 python3.12-venv python3.12-dev python3-pip git curl ufw build-essential nano tree

# --- Firewall ---
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw enable

# --- cloudflared (installed, currently unused by the live domain) ---
curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared
chmod +x /usr/local/bin/cloudflared

# --- Project folder + clone from GitHub (private repo, prompts for auth) ---
mkdir -p /root/apps
cd /root/apps
git clone https://github.com/naeemijaz/profitbridge.git
cd profitbridge

# --- Python environment ---
python3.12 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
cp .env.example .env

# --- .env edits (done via sed, no editor needed) ---
sed -i 's/^DASHBOARD_REMOTE=.*/DASHBOARD_REMOTE=true/' .env
sed -i 's/^PUBLIC_URL=.*/PUBLIC_URL=https:\/\/profitbridge.ai/' .env
# confirm:
grep -E 'DASHBOARD_REMOTE|PUBLIC_URL|PORT' .env

# --- systemd service (written directly, no editor needed) ---
cat > /etc/systemd/system/profitbridge.service << 'EOF'
[Unit]
Description=ProfitBridge
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/root/apps/profitbridge
ExecStart=/root/apps/profitbridge/.venv/bin/python serve.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable profitbridge
systemctl start profitbridge
systemctl status profitbridge   # should say "active (running)"

# --- Nginx reverse proxy ---
apt install -y nginx certbot python3-certbot-nginx

cat > /etc/nginx/sites-available/profitbridge << 'EOF'
server {
    listen 80;
    server_name profitbridge.ai www.profitbridge.ai;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
EOF

ln -s /etc/nginx/sites-available/profitbridge /etc/nginx/sites-enabled/
rm -f /etc/nginx/sites-enabled/default   # remove Ubuntu's default site — it can intercept requests otherwise
nginx -t
systemctl restart nginx

# --- DNS (done in Njalla's web dashboard, not the command line) ---
# A     profitbridge.ai      -> 45.142.140.74
# AAAA  profitbridge.ai      -> 2a0a:3840:8078:140::2d8e:8c4a:1337
# A     www.profitbridge.ai  -> 45.142.140.74
# AAAA  www.profitbridge.ai  -> 2a0a:3840:8078:140::2d8e:8c4a:1337

# --- SSL certificate (only works once DNS has propagated) ---
certbot --nginx -d profitbridge.ai -d www.profitbridge.ai
# answers: email address, agree to terms (Y), share email with EFF (Y/N, optional)
# this auto-edits the Nginx config to add the HTTPS block + HTTP->HTTPS redirect,
# and sets up a systemd timer (certbot.timer) for automatic renewal

# --- Verify ---
curl -I http://127.0.0.1/          # on the server — tests Nginx -> app directly
curl https://profitbridge.ai/      # from anywhere — tests the full public path
```

**Gotchas hit along the way, worth knowing if repeating this:**
- Ubuntu's **default Nginx site** (`/etc/nginx/sites-enabled/default`) can intercept Certbot's ACME HTTP challenge and cause a `404` during `certbot --nginx`. Remove it before running Certbot.
- `nano` is not installed on a bare Ubuntu image by default — either `apt install -y nano` first, or write config files with `cat > file << 'EOF' ... EOF` instead (no editor needed, used throughout above).
- `tree` likewise needs `apt install -y tree`.
- Running the app directly in the foreground (`.venv/bin/python serve.py`) only lasts as long as that SSH session/terminal stays open — closing the terminal kills it. This is exactly why it's run as a **systemd service** instead.
- **PowerShell's `curl` is an alias for `Invoke-WebRequest`**, which has different flags (no `-I`). Use `curl.exe` explicitly on Windows to get the real curl behavior, or just test from the server's own SSH session instead.
- `DASHBOARD_REMOTE=true` is required in `.env` for the dashboard to be reachable through Nginx/a proxy at all — by default the app refuses dashboard routes (returns the webhook-only message) to anything that looks like it came through a proxy, as a safety default. This was the fix for the "ProfitBridge is running. POST alerts to /webhook" message appearing instead of the real page.

## Pushing updates to GitHub

Two separate flows: the **original initial push** (already done, kept here for history/reference) and **pushing future changes** (what you'll actually use going forward whenever you edit the code).

### The original initial push (already done)

This is how the project got from "only on the Windows machine" into `github.com/naeemijaz/profitbridge` in the first place:

```powershell
cd D:\projects\tradeBridge
git init
git add .
git status          # check nothing sensitive (.env, storage/, .venv/) is about to be committed
git commit -m "Initial commit"
git remote add origin https://github.com/naeemijaz/profitbridge.git
git branch -M main
git push -u origin main
```

This prompted for GitHub authentication (the repo is private — GitHub no longer accepts a plain account password over HTTPS, so this needs either a Personal Access Token pasted in as the password, or SSH key-based auth set up instead).

### Pushing a future code change (the flow you'll actually use)

Whenever you edit the project locally on Windows and want the change to reach GitHub:

```powershell
cd D:\projects\tradeBridge
git add .
git commit -m "describe what changed"
git push
```

(No need to repeat `git init`, `remote add`, or `branch -M` — those were one-time setup steps already done above.)

### Deploying a pushed change to the live server

Pushing to GitHub does **not** automatically update the running app on the server — that's a separate manual step (no CI/CD is set up yet, see Known limits). After pushing from Windows, SSH into the server and pull the change down:

```bash
cd /root/apps/profitbridge
git pull
.venv/bin/pip install -r requirements.txt   # only needed if requirements.txt changed
systemctl restart profitbridge
```

Then verify it's back up:
```bash
systemctl status profitbridge
curl -I https://profitbridge.ai/
```

**If the server has local changes that would conflict** (e.g. if `.env` or something inside `storage/` were ever accidentally tracked — it shouldn't be, per `.gitignore`), `git pull` will refuse and tell you so rather than silently overwriting anything. In that case check `git status` on the server first.

### Checking what's pushed vs. what's live

To see if the server is running the latest code:
```bash
cd /root/apps/profitbridge
git log -1 --oneline     # what commit the server is on
git fetch
git log -1 --oneline origin/main    # what the latest commit on GitHub is
```
If they match, the server is up to date. If not, run `git pull` and restart as above.

## Contents

1. [Deployment status (live)](#deployment-status-live)
2. [Server folder layout](#server-folder-layout-multiple-projects)
3. [Commands used to get here](#commands-used-to-get-here-for-reference--repeating-on-a-new-box)
4. [Pushing updates to GitHub](#pushing-updates-to-github)
5. [What it does](#what-it-does)
6. [Choosing your country](#choosing-your-country)
7. [India: Groww](#india-groww)
8. [United States: Robinhood](#united-states-robinhood)
9. [Current status](#current-status)
10. [Requirements](#requirements)
11. [Install (Linux / VPS)](#install-linux--vps)
12. [Install (Windows, local/dev)](#install-windows-localdev)
13. [Running as a systemd service](#running-as-a-systemd-service)
14. [Daily use](#daily-use)
15. [The dashboard](#the-dashboard)
16. [Signals and auto trading](#signals-and-auto-trading)
17. [Accounts](#accounts)
18. [Connecting TradingView](#connecting-tradingview)
19. [Alert message format](#alert-message-format)
20. [Settings reference](#settings-reference)
21. [The activity log](#the-activity-log)
22. [Safety and security](#safety-and-security)
23. [Where data is stored](#where-data-is-stored)
24. [Command line](#command-line)
25. [Tests](#tests)
26. [Project structure](#project-structure)
27. [How it works inside](#how-it-works-inside)
28. [Troubleshooting](#troubleshooting)
29. [Roadmap](#roadmap)
30. [Known limits](#known-limits)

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

The sidebar has a country menu at the top: **United States (Robinhood)** and **India (Groww)**. Click one and the whole dashboard switches to that broker: India opens the Groww page, United States opens the Robinhood accounts. Both logins stay saved, so switching never asks you to connect again. While you are on one country, signals for the other country's tickers are skipped for your account (your subscriptions stay saved, positions are not sold). The same choice is also on the Settings page.

Each country shows only its own things: orders, counts, subscriptions and money of the other country are hidden (not deleted) until you switch back. India has no options trading, so the option fields are hidden there. On a phone, tables turn into lists and tabs wrap, so no page needs sideways scrolling.

The first thing a new account is asked is **where do you trade**. The answer sets the broker and everything that follows from it, and it can be changed later in **Settings → Country and broker**.

| | United States | India |
|---|---|---|
| Broker | Robinhood Agentic Trading | Groww Trade API |
| Money | USD, `$` | INR, `₹` |
| Smallest subscription | $500 | ₹5,000 |
| Fractional shares | Yes | No — every quantity is rounded down to whole shares |
| Sessions | Regular, extended, 24 hour market | Regular only, 9:15–15:30 IST, Monday to Friday |
| Options | Single-leg option orders | Not supported yet (FNO) |
| Closed trades and realized profit | Read from Robinhood | Worked out by ProfitBridge from your own filled orders |
| Accounts | Several, one of them tradable | One Groww account per login |
| Dashboard page | **Robinhood** | **Groww** |

Switching country rebuilds the sidebar, swaps the broker page, re-reads the currency and drops the cached broker session, so nothing from the old broker is left behind. Your alerts, orders and logs are kept.

**On the live deployment right now, this choice has not been made yet** — the admin account exists and is logged in, but no country has been picked and no broker connected.

## India: Groww

Pick **India** and the **Groww** page replaces the Robinhood page in the sidebar.

### Connecting

Open [groww.in/trade-api/api-keys](https://groww.in/trade-api/api-keys) in your Groww profile. Groww offers two kinds of credential there, which gives ProfitBridge three ways to sign in:

| Flow | What you paste | Daily step | Renews itself |
|---|---|---|---|
| **Access token** (the default) | The long token Groww shows under **Access token** | Paste a new one each morning | No |
| **API key + secret** | The key and its secret | Approve the key once a day on the Groww Cloud API keys page | Yes, until the daily approval lapses |
| **API key + TOTP secret** | The key and the base32 TOTP secret | None | Yes, always |

**Which to use.** The access token is the quickest way to see ProfitBridge working, because there is nothing to approve — but Groww retires every access token at **6:00 AM India time**, so you paste a new one each day. For anything unattended (which this VPS deployment is) use **API key + TOTP secret**: ProfitBridge works out the 6-digit code itself from the base32 secret, so the token is renewed without you and nothing ever expires.

The Groww page tells you which flow is in use, when the current token dies, and shows a **Renew token** button only for the flows that can actually renew. Whatever you paste is stored only on the server, in `storage/data/users/<id>/groww_auth.json`, and never leaves it except to Groww. Every attempt — success or failure — is written to the Logs page with Groww's own reply, so a refused key is never a silent failure.

A connection is only saved once it has been proved: ProfitBridge reads your balance with the new credential first, and if that read fails, whatever was working before is put back.

### Several Groww accounts

You can connect up to five Groww accounts (your own and a family member's, say). On the Groww page, **Connect another Groww account** adds one next to the ones you have; give each a name so you can tell them apart. Each account keeps its own key file (`groww_auth.json`, `groww2_auth.json`, ...) and has its own buttons: renew the token, paste a new key, rename, disconnect. Disconnecting one leaves the others connected.

One of them is the **trading account**: orders you place by hand go there and the dashboard shows it. **Use for trading** on another account changes it. Every subscription says which account it buys and sells in (the account menu on the Auto trading page), and keeps that account when the trading account changes. An account that a subscription uses cannot be disconnected until the subscription is moved or ended.

### Exchange and product: nothing to choose

There is no exchange or product setting.

| | What ProfitBridge does |
|---|---|
| Exchange | NSE when the share is listed there, otherwise BSE. Found from Groww's price feed per share and remembered. If Groww gives no prices, NSE is used |
| Product | CNC (delivery): shares are bought to hold, which is what a signal that sells on a later day needs |
| Segment | CASH only |

### Several Robinhood logins

The email + password way can be used more than once: on the Robinhood page, **Connect another Robinhood login** signs in a second or third Robinhood login (up to five) next to the first. Their accounts all appear in the account menus, each order goes through the login its account belongs to, and each login has its own Refresh, Log in again and Disconnect. Signing in with a login that is already connected renews it instead of adding it twice. Robinhood Agentic stays one connection.

### Market hours and holidays

NSE and BSE run **9:15 to 15:30 IST, Monday to Friday**. A signal that arrives outside those hours is recorded and skipped rather than being refused by the exchange.

Exchange holidays change every year, so they are not built in. Put them on the **Tickers** page (or in `NSE_HOLIDAYS` in `.env`) as a comma-separated list of `YYYY-MM-DD` dates. Weekends are handled already.

### Tickers belong to a market

Each ticker in the administrator's list is a US ticker or an Indian one. A signal for a US ticker is traded only in Robinhood accounts, and a signal for an Indian ticker only in Groww accounts, so one TradingView webhook can serve both countries. People only see the tickers of their own market on the Auto trading page.

### Rate limits

Groww allows 10 order calls and 10 live-data calls per second, and 20 for everything else. ProfitBridge holds itself to roughly 8 and 16 with a semaphore and a minimum gap between calls, so the limits are never reached and nothing extra is needed.

## United States: Robinhood

Pick **United States** and the **Robinhood** page appears. Press **Connect Robinhood**, sign in on Robinhood's own page and approve; the dashboard continues by itself.

Robinhood's server offers 95 tools. ProfitBridge uses `place_equity_order` and `place_option_order` to trade, `review_*` and `cancel_*` on the Trade page, and read-only tools (`get_accounts`, `get_portfolio`, `get_equity_positions`, `get_option_instruments` and others) for lookups and the dashboard.

### Two ways to connect Robinhood

A person can connect Robinhood in two ways, and can have **one or both at the same time**. Both are on the **Robinhood** page (one panel each, with its own Connect, Refresh token, Log in again and Disconnect) and on the first-run connect screen. Connecting or disconnecting one never touches the other.

**Both at once.** Some accounts are only reachable one way: the Agentic ("bot") account through Robinhood Agentic, your ordinary accounts (individual, IRA…) for trading through email and password. With both connected, ProfitBridge merges the two account lists into one. Every account menu (the Accounts tab, the account picker on the data tabs and the Trade page, and **Account for this subscription** on Auto trading) shows all of them, and every read and every order goes through the connection its account belongs to. An ordinary account that both connections list is handled by email and password (which can trade it); the Agentic account by Robinhood Agentic. Quotes and lookups, which belong to no account, are answered by whichever connection can. If one connection needs attention, the other keeps working and the panel of the first says what is wrong. A connection cannot be disconnected while a subscription trades in one of its accounts.

| | **Robinhood Agentic** (the first way) | **Email and password** (the second way) |
|---|---|---|
| Button | **Connect Robinhood** | **Use email and password** / **Sign in with Robinhood email and password** |
| How | OAuth on Robinhood's own page, then Robinhood's MCP server | Robinhood's private REST API, the one its website and the `robin_stocks` library use |
| Steps on the hosted site | Approve, copy the `127.0.0.1` address, come back | One step on the page. Robinhood may ask you to approve on your phone, or for a code (text message, email, authenticator app) |
| Password | Never seen by ProfitBridge | Sent to Robinhood for that one sign-in. **Not stored, not logged.** Only Robinhood's tokens are kept |
| Trades | Only the Agentic account | Your ordinary account. With several accounts the individual one is used; put another account number in **Settings → Trading account** |
| Order check ("Review") | Robinhood's own preview | ProfitBridge's own: price, buying power, free shares |
| Realized profit, closed trades | Robinhood's list | Worked out from your own filled orders (as for Groww) |
| Trade approvals | Supported | Not part of this connection (tabs hidden) |
| Options | Market / limit / stop | Single-leg **limit** and stop-limit orders |
| Status | Robinhood's supported agent product | **Not an official API.** Robinhood can change or block it without notice |
| Code | `app/brokers/robinhood.py` | `app/brokers/robinhood_login.py` |

**How the second way stays connected.** It began as a `robin_stocks` test script and was rebuilt for a site with many people:

- **One login per person.** `robin_stocks` keeps a single login for the whole process and saves it in `~/.tokens`, so on a shared site the last person to sign in would trade for everyone. Here every person has an own HTTP client, token file and device id.
- **Renewed long before it runs out.** The access token lasts a day. The keep-alive renews it with the refresh token about 6 hours before the end and retries every 5 minutes if Robinhood cannot be reached. Robinhood issues a new refresh token each time; the new pair is written to disk before it is used.
- **A failed renewal does not end the session.** A network error keeps the current token. Only Robinhood refusing the refresh token (password changed, device removed) asks the person to log in again, and the page says until when the current token still works.
- **401 heals itself.** A request answered 401 renews once and carries on; twelve requests at once share a single renewal.
- **Dropped connections reopen.** Reads are retried once on a new connection, and once after a "slow down" (429).
- **Orders are sent once.** If the session has been idle, one cheap read goes first, so an expired token or a dead connection is repaired *before* the order. An order is repeated only when Robinhood provably did not process it (the connection never opened, or the token was refused). Every order carries a UUID, so a repeat cannot become a second order.
- **The same device every time**, so Robinhood asks for verification less often. Five sign-in attempts per person per 15 minutes, so a wrong password cannot lock the Robinhood account.
- **Survives a restart.** The login is read from `robinhood_auth.json` at start-up.

Set `ROBINHOOD_LOGIN_ENABLED=false` in `.env` to remove this way of connecting for everyone.

**Not carried over from the test script:** its trailing-stop sell form. ProfitBridge's order types are market, limit, stop and stop-limit.

### Which account trades

*This applies to the Agentic connection. With email and password see the table above.*

Robinhood lets an agent **trade exactly one account**: the Agentic (MCP) account created during the first login. All other accounts are **read-only** to the agent, and Robinhood refuses orders for them. This is Robinhood's rule and cannot be changed in ProfitBridge.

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
| Dashboard | Built and tested in a browser (desktop and phone widths, light and dark). **Confirmed working live at https://profitbridge.ai** |
| Activity log (file, console and Logs page) | Built and tested for both brokers |
| Webhook reachability | `https://profitbridge.ai/webhook` is live and reachable (Nginx + SSL in front of the app). **Not yet tested with a real TradingView alert** |
| First alert from TradingView itself | **To do** (see [Connecting TradingView](#connecting-tradingview)) |
| Manual orders (Trade page) | A real stock order was placed and accepted by Robinhood (in earlier local testing, pre-dating this server deployment) |
| Fill tracking and live page updates | Built and tested against a simulated broker. The order-status reads run against the real server from the first live order on |
| Accounts (sign up, sign in, connect a broker, separate data per person) | Admin account created and working on the live server. Broker not yet connected. Second-user testing not yet done on this server |
| Robinhood email + password (second way to connect) | Built and tested end to end against a stand-in Robinhood server (122 checks) and in the browser. **Not yet run against the real api.robinhood.com from this code** — the first real sign-in is the real test |
| Automated tests | 6 suites, run by `run_tests.sh` (Linux) / `run_tests.bat` (Windows). See [Tests](#tests). **Not yet run on the production server** |
| Live trading by alerts | **Not started.** Dry run is on by default. No broker connected yet, no real order has been sent by an alert |
| Production server | **Fully provisioned and live**: hardened (`ufw`, key-only SSH), Nginx + SSL (Let's Encrypt) in front, systemd service running, domain resolving correctly |
| Git / deployment flow | Repo pushed to GitHub, cloned on server. **No CI/CD** — deploying a change means pushing from Windows, then manually `git pull` + restart on the server (see [Pushing updates to GitHub](#pushing-updates-to-github)) |

## Requirements

- Linux server/VPS (production) — Windows PC also supported for local development, see below.
- **Python 3.10 or newer.** 3.12 and 3.13 are the best-tested. On a Python released very recently some packages may have no prebuilt wheel yet; if `rpds-py` or `pydantic-core` fails to install, use Python 3.13 and try again.
- **United States:** a US Robinhood account in good standing and a **Robinhood Agentic (MCP) account**. Robinhood creates it during the first login. The bridge can only trade money deposited in that account.
- **India:** a Groww account with the Trade API turned on, and a credential from [groww.in/trade-api/api-keys](https://groww.in/trade-api/api-keys).
- TradingView with webhook alerts (paid plan, two-factor sign-in on).
- A public HTTPS address for the webhook — on the live deployment this is **Nginx + Let's Encrypt**, not a Cloudflare Tunnel (see [Deployment status](#deployment-status-live)).

## Install (Linux / VPS)

This is the path actually used for the production server described in [Deployment status](#deployment-status-live) — see [Commands used to get here](#commands-used-to-get-here-for-reference--repeating-on-a-new-box) for the exact, complete command sequence including Nginx and SSL. Short version:

```bash
# System packages
apt update && apt upgrade -y
apt install -y python3.12 python3.12-venv python3.12-dev python3-pip git curl ufw build-essential nano tree

# Firewall
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw enable

# Project folder + clone (private repo — prompts for GitHub auth)
mkdir -p /root/apps
cd /root/apps
git clone https://github.com/naeemijaz/profitbridge.git
cd profitbridge

# Python environment
python3.12 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
cp .env.example .env
```

Then either:
- **Run it in the foreground first**, to confirm it boots (`.venv/bin/python serve.py`), reach it via an SSH tunnel (`ssh -L 8000:127.0.0.1:8000 -i ~/.ssh/tradebridge_key root@<server-ip>`) and visit `http://127.0.0.1:8000/` locally to create the first account — then `Ctrl+C` and move to the systemd service below;
- **Or go straight to Nginx + SSL + systemd** (all of [Commands used to get here](#commands-used-to-get-here-for-reference--repeating-on-a-new-box)) and use the live domain from the start, which is what was actually done here.

## Install (Windows, local/dev)

For local development or testing on a Windows PC:

1. Double-click **`setup.bat`**. It creates `.venv`, installs the packages and creates `.env`.
2. Double-click **`start.bat`**. The app opens at `http://127.0.0.1:PORT/` (`PORT` is in `.env`; your local `.env` sets **8001**; the built-in default and the production server use **8000**).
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

## Running as a systemd service

**This is already done on the production server** — included here for reference / repeating elsewhere. The live unit file is at `/etc/systemd/system/profitbridge.service`:

```ini
[Unit]
Description=ProfitBridge
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/root/apps/profitbridge
ExecStart=/root/apps/profitbridge/.venv/bin/python serve.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
systemctl daemon-reload
systemctl enable profitbridge
systemctl start profitbridge
systemctl status profitbridge    # confirmed: active (running)
```

Logs from the service:
```bash
journalctl -u profitbridge -f
```

(This complements, not replaces, the app's own `storage/logs/bridge.log` and the Logs page — see [The activity log](#the-activity-log).)

## Daily use

| To do this | Linux (production server) | Windows (local) |
|---|---|---|
| Start the bridge | `systemctl start profitbridge` | `start.bat` (keep the window open) |
| Stop the bridge | `systemctl stop profitbridge` | Close the `start.bat` window |
| Restart the bridge | `systemctl restart profitbridge` | Close and reopen `start.bat` |
| Check it's running | `systemctl status profitbridge` | Look at the `start.bat` window |
| Run every test | `./run_tests.sh` (stand-in brokers, never your real account) | `run_tests.bat` |
| Open the dashboard | **https://profitbridge.ai** directly — no tunnel needed anymore | `http://127.0.0.1:8001/` |
| Let TradingView reach the bridge | Already live: `https://profitbridge.ai/webhook` | `cloudflared tunnel --url http://localhost:8001` |
| Groww, access-token flow | Paste a new access token each morning on the **Groww** page | same |
| Stop acting on alerts quickly | **Pause** in the dashboard's top bar | same |
| Push a code change | `git add . && git commit -m "..." && git push` (Windows), then `git pull && systemctl restart profitbridge` (server) | — |

On the production server, systemd keeps the app running — no terminal needs to stay open, and it survives reboots and crashes automatically.

## The dashboard

Sign in at **https://profitbridge.ai**. `DASHBOARD_REMOTE=true` is set on the production server specifically so the dashboard works through Nginx's reverse proxy — without it, only `/webhook` would be reachable from outside and every dashboard page would return the plain "ProfitBridge is running" message instead of the real UI.

| Page | What it is for |
|---|---|
| **Dashboard** | Your portfolio, live: account value with a chart (1D, 1W, 1M, 3M, All), profit for the chosen period, open profit, realized profit, trades executed, win rate, holdings and closed trades. Below it the signal path (TradingView → ProfitBridge → your broker), today's numbers, a 14-day activity chart, your limits, and the latest alerts and orders |
| **Auto trading** | Subscribe to the administrator's tickers with the amount you want to invest, and see money, profit and trades per subscription |
| **Orders** | Every order attempt with the exact arguments sent to the broker, the broker's answer, and the order's current state there: working, filled (with quantity and average price), cancelled or rejected. Filter by status, asset, live or dry run. Export to CSV |
| **Logs** (administrators) / **Activity** (members) | Members see a plain list of what happened in their own account. Administrators see every technical line of their account plus the **Server log (all accounts)**. See [The activity log](#the-activity-log) |
| **Trade** | Place orders by hand, with live buying power, your positions and open orders |
| **Robinhood** *or* **Groww** | Your broker connection and its live read-only data. The page follows your country |
| **Settings** | Your account (name, password, sign out), country and broker, dry run, pause, safety limits, trading account, webhook secret. Administrators also see the server options |
| **Tickers** | Administrators only: the ticker list and every signal and what happened in each account |
| **Users** | Administrators only: the list of accounts (broker, last seen, last address), turn accounts off, allow or stop new accounts. Click a person for everything known about them, see [Who is this account?](#who-is-this-account) |
| **Setup guide** | Administrators only: a checklist from fresh install to live trading, the webhook address and ready-to-copy alert messages (the same signal-secret messages as the Tickers page). On a PC it also has the tunnel controls and a connection check; on a hosted install (a real domain behind a proxy) the tunnel is hidden and refused, and the webhook address shown is always the site's own, `https://profitbridge.ai/webhook` |
| **Order tester** | Administrators only: send a stock or option order through the same pipeline as an alert |
| **Robinhood tools** / **Groww tools** | Administrators only: every tool the broker offers, with its arguments |

The top bar always shows the trading mode, the broker connection, the **Pause** button and the theme switch.

Pages update by themselves. The browser asks the bridge every 2 seconds whether anything changed (a new alert, a new order, a fill, a mode switch) and reloads the page data only then. No refresh is needed.

### Who is this account?

On **Users**, click a person (or **Details**). The page shows:

- **Who this is**: email and email provider, the name they gave, when they joined, the address (IP) and browser they signed up with, last sign-in, last seen, how many browsers are signed in now, how many sign-ins succeeded and failed.
- **What they set up**: country, broker connection (which Robinhood connection), trading account (last four characters), subscriptions, how many signals were placed / skipped / failed for them, orders.
- **Addresses**: every address the account was seen from, what it was used for (sign-up, sign-in, wrong password, browsing), how often, first and last time. "Where is this?" opens ipinfo.io for that address (country, city, provider).
- **Other accounts from the same address**: the same person twice, or people on one network.
- **Signed in right now**, **Account history** (sign-up, every sign-in, every wrong password, sign-outs, password changes, changes by an administrator), **Subscriptions**, **Latest orders**, **Activity**.

Addresses, browsers and the history are recorded from the version that added this page. An account created before it shows "Not recorded" for the sign-up address until that person signs in again. No password is ever stored or shown, and only administrators can open these pages. An administrator still cannot see another person's portfolio.

### What happens to a signal

Every alert TradingView sends is written down first (status **received**) and answered immediately; the trading happens after the answer. A signal always ends in one of: **done**, **ignored** (duplicate, market closed, nobody follows the ticker), **rejected** (wrong secret, unknown ticker), **error**, or **missed**.

- A SELL that arrives while that person's BUY is still filling waits for the buy (up to 90 seconds) and then sells; it is not skipped.
- If Robinhood or Groww does not answer a price or position request, it is asked again (3 tries) before the signal fails for that person.
- If the app restarts in the middle of a signal, a signal younger than 3 minutes is finished after the restart, only for the people who were not served yet. An older one is marked **missed** with the reason; it is not traded late at a different price.
- The same alert twice within 15 seconds is traded once. An alert `id`, if TradingView sends one, only blocks the same ticker and side.
- A stop of the service waits up to 25 seconds for signals that are being traded.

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

**Choosing which accounts to show.** The **Accounts** tab lists every account of the Robinhood login with a switch each. An account that is switched off stays connected at Robinhood, but ProfitBridge leaves it out: it is not in any account menu, on the Trade page or in the data tabs, and it cannot be opened by its number. The trading account is always shown. With the email and password connection the same tab has **Trade with this account**, which moves all orders and the dashboard to that account (the same as putting its number in Settings → Trading account). The choice is saved per person (`HIDDEN_ACCOUNTS` in that person's settings).

**Log in again is safe.** The new sign-in runs on a copy of the login file (`robinhood_auth.signin.json`, deleted afterwards). The current login keeps placing orders until the new one has really succeeded; an abandoned, timed-out (10 minutes) or failed sign-in leaves it exactly as it was.

### Portfolio numbers on the dashboard

The portfolio block reads the trading account from the broker every 10 seconds while the dashboard is open and updates in place.

| Number | Where it comes from |
|---|---|
| Portfolio value, cash, buying power | Robinhood `get_portfolio`, or Groww's margin detail |
| Holdings, price, value, profit per position | The broker's positions and quotes. Profit = (price − average cost) × shares |
| Open profit | Sum of the profit on stock positions held now, with the return on their cost |
| Realized profit, closed trades, win rate | Robinhood's own realized profit list (`get_pnl_trade_history`). Groww publishes none, so there the bridge matches its own filled sells against its filled buys, first in first out |
| Win rate | Closed trades with a profit ÷ closed trades with a profit or a loss |
| Trades executed | Real orders placed through ProfitBridge that were filled |
| Chart | ProfitBridge's own record of the account value: one point a minute while the dashboard is open, one every 5 minutes otherwise. Neither broker offers account-value history to an agent, so the chart starts on the day this feature was installed |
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

**TradingView alert.** Webhook URL from the Tickers page — on the live deployment this is **`https://profitbridge.ai/webhook`**. Message, for a strategy:

```json
{"secret": "SIGNAL_SECRET", "ticker": "{{ticker}}", "side": "{{strategy.order.action}}", "price": "{{close}}", "id": "{{ticker}}-{{strategy.order.id}}-{{timenow}}"}
```

`ticker` must be in the administrator's list. `side` is `buy` or `sell`. A signal for a ticker that is not in the list is refused and shown on the Tickers page. The same ticker and side again within 15 seconds (or the same `id`) is dropped as a duplicate.

**Money per follower, kept separately for every person and ticker:**

| Step | What happens |
|---|---|
| Subscribe | The person chooses the subscription size, e.g. $5,000. That is the subscription's money. Before it is saved ProfitBridge checks: the broker is connected; at least the market's minimum and enough for one share; no open position in that ticker at the broker ("Please close the open position to subscribe", with a one-click **Close position** button); the size is not more than the money available (buying power minus cash already set aside for the person's other subscriptions; otherwise "Please add balance or reduce the subscription size"). Changing the size runs the same checks |
| Buy signal | Spend 95 % of the money on whole shares (5 % is kept back so a moving price never needs more than the person has; the administrator can change the 5 %) |
| Sell signal | Sell exactly the shares this subscription bought |
| After the sale | Money = cash left + sale proceeds. Profit makes the next buy bigger, a loss makes it smaller |

Example: $5,000 → buy 118 at $40 ($4,720, $280 left) → sell at $44 ($5,192) → money $5,472 → next buy 95 % of $5,472 = 129 shares.

**Each subscription has its own account.** With Robinhood connected by email and password, the subscribe card has an **Account for this subscription** menu listing every account shown on the Robinhood page with the money available in it. Every buy and sell for that ticker goes to that account only; the balance check, the "open position" check and the money set aside are all per account. The subscription card shows where it trades, and **Change account** moves it while it holds no shares. An account a subscription trades in cannot be hidden, and changing the trading account (manual orders, the dashboard) does not move any subscription. A subscription made before this choice existed keeps trading in the account it used. Robinhood Agentic and Groww trade one account, so there is nothing to choose there. The account is stored in the `account` column of `subscriptions`.

Only one position at a time per ticker: a buy while holding, or a sell while not holding, is skipped and recorded. Signals are traded live, whatever the person's dry-run setting.

- **United States.** Regular hours use **market** orders. In extended hours and the 24 hour market Robinhood runs only limit orders, so there a limit at the ask (buy) or bid (sell) is used.
- **India.** Market orders inside 9:15–15:30 IST. Outside those hours, at the weekend, or on a holiday in the list, the signal is skipped and recorded.

If the person sold the shares outside ProfitBridge, the sell fails with a clear note.

Personal TradingView webhooks are gone: only the signal secret is accepted. On an upgrade the first administrator's old secret becomes the signal secret, so the existing alert keeps reaching ProfitBridge; add its ticker on the Tickers page.

## Accounts

ProfitBridge is multi-user. Each person creates an account with an email and a password and gets, separately from everyone else:

- an own country and broker connection
- own settings: dry run, pause, limits, trading account
- own ticker subscriptions (TradingView alerts all go to the one admin webhook with the shared **signal secret**; each signal is traded in every account subscribed to that ticker)
- own alerts, orders, logs and portfolio history, in an own database file
- an own dashboard

| Flow | What happens |
|---|---|
| First visit | **Create the first account**. It becomes the administrator — **done on the live server** |
| Sign up | Anyone who can open the app can create an account (the administrator can turn this off on the **Users** page) |
| After signing in | **Where do you trade** until a country is chosen, then **connect your broker** until one is connected (or skipped) — **this is the next step on the live server** |
| Connect, India | Paste a Groww credential on the Groww page. Nothing leaves this server except calls to Groww |
| Connect, United States (second way) | Click **Use email and password**, type your Robinhood email and password, then approve on your phone or type the code Robinhood sends. Nothing to copy. See [Two ways to connect Robinhood](#two-ways-to-connect-robinhood) |
| Connect, United States | Click **Connect Robinhood**, sign in on Robinhood's own page, approve. Robinhood then sends the browser to `http://127.0.0.1:8765/callback?code=...` (the only return address it accepts). On the same machine the app catches it by itself. From the live site that page says "This site can't be reached": copy its address and come back to the ProfitBridge tab, and paste it into the box (**Finish connecting**). Coming back to the tab with the address copied, or pressing Ctrl+V anywhere on the page, connects too. The same address with `https://profitbridge.ai` in place of `http://127.0.0.1:8765` (so `https://profitbridge.ai/callback?code=...`) also finishes the sign-in when opened in the browser. Be quick: the code expires within about a minute |
| Sign out | The button next to your name at the bottom of the sidebar |

The **administrator** additionally sees the **Users** page (who has an account, broker connected or not, turn an account off, make someone an administrator, allow or stop new accounts) and the server settings (public address, tunnel, port). An administrator cannot see other people's portfolios, orders or secrets.

One Robinhood sign-in runs at a time, because Robinhood sends every sign-in back to the same local port. A second person who clicks Connect during those seconds is asked to try again in a minute. Groww has no such limit, because nothing is redirected.

**Using it from other computers.** This is already configured: `DASHBOARD_REMOTE=true` is set in the live `.env`, and everything is served over `https://profitbridge.ai`. Robinhood only returns this kind of app to `127.0.0.1`: sending it to `https://profitbridge.ai/oauth/robinhood/callback` was tried on 2026-12-03 and Robinhood answered with its own `robinhood.com/oauth/error` page. That is Robinhood's rule, not something ProfitBridge can change, so the copy step stays. A code that took 43 seconds to come back worked; one that took longer was refused as `invalid_grant`. The `/oauth/robinhood/callback` route is still in the app, switched off; setting `OAUTH_REDIRECT_URI=https://profitbridge.ai/oauth/robinhood/callback` turns it on if Robinhood ever allows it (worth asking Robinhood to allow-list the domain). Whether Robinhood accepts many people connecting through one hosted app is Robinhood's decision; read their Agentic Trading terms before offering this to others.

## Connecting TradingView

**On the live deployment, the webhook address is already fixed and permanent**: `https://profitbridge.ai/webhook`. No tunnel is needed and the address will never change (unlike a quick Cloudflare Tunnel), because it's served directly through Nginx with a real domain and SSL certificate.

1. In the dashboard open **Tickers** (admin) or **Setup guide**, and copy the **webhook URL** and **signal secret**.
2. In TradingView create an alert. Under **Notifications** turn on **Webhook URL** and paste `https://profitbridge.ai/webhook`.
3. Replace the alert's **Message** with one of the messages from **Setup guide** (the copy button includes your secret).
4. When the alert fires it appears on the **Tickers** page under the signal list, with what happened in each subscribed account.

(The `cloudflared` binary is installed on the server but not currently used for this — it was an earlier option, superseded by the Nginx + Let's Encrypt setup, which is simpler to maintain and doesn't depend on a third-party tunnel service.)

## Alert message format

The message must be JSON and is sent to the one admin webhook, `https://profitbridge.ai/webhook`. The **Tickers** page and the **Setup guide** have a copy button that fills in the real secret.

```json
{"secret": "SIGNAL_SECRET", "ticker": "{{ticker}}", "side": "{{strategy.order.action}}", "price": "{{close}}", "id": "{{ticker}}-{{strategy.order.id}}-{{timenow}}"}
```

| Field | Needed | Meaning |
|---|---|---|
| `secret` | Yes | The administrator's **signal secret** (Tickers page). A personal webhook secret is not accepted |
| `ticker` | Yes | Must be in the administrator's ticker list. `symbol` is accepted as another name for it. An exchange prefix such as `NASDAQ:` or `NSE:` is removed |
| `side` | Yes | `buy` or `sell`. Also understood: `long`, `enter`, `entry`, `open` (buy) and `exit`, `close`, `flat`, `short` (sell). `action` is accepted as another name for the field |
| `price` | No | Current price, recorded with the signal |
| `id` | No | Any unique text. A repeated id, or the same ticker and side within 15 seconds, is dropped as a duplicate |

**The alert does not decide the size, order type or account.** How much to buy comes from each person's subscription (95 % of that subscription's money, in whole shares); a sell sells exactly the shares that subscription bought. The order type follows the market and the clock (see [Signals and auto trading](#signals-and-auto-trading)). Fields such as `qty`, `order_type` or `limit_price` in an alert are ignored.

**Options are not traded from alerts.** Single-leg option orders (United States only) are placed by hand on the **Trade** page or through the **Order tester**, which takes `asset: "option"`, `expiration` (`YYYY-MM-DD`), `strike` and `option_type` (`call` / `put`), or a contract's `option_id`.

Each broker's own rules still apply. Robinhood: fractional shares only with market orders in regular hours; limit and stop orders take whole shares; options trade whole contracts. Groww: whole shares only, CASH segment, no options.

## Settings reference

Personal settings are saved with each account and changed on the Settings page. Server settings live in `.env`; an administrator can change most of them in the dashboard. In the table, **P** = personal, **S** = server.

| Setting | Default | Live server value | Meaning |
|---|---|---|---|
| `COUNTRY` (P) | US | not yet set | `US` trades through Robinhood in dollars, `IN` through Groww in rupees |
| `WEBHOOK_SECRET` (P) | random | auto-generated, private | Personal secret from the older one-account design. TradingView alerts no longer use it: they carry the shared **signal secret**, shown and renewed with **New secret** on the **Tickers** page |
| `DRY_RUN` (P) | true | true | true: nothing is traded. Turning it off in the dashboard requires typing `LIVE` |
| `TRADING_PAUSED` (P) | false | false | true: alerts are recorded but ignored |
| `MAX_QTY` (P) | 1 | default | Largest quantity in one order |
| `MAX_ORDER_USD` (P) | 0 | default | Largest order value, in the account's own currency. 0 turns it off. Needs `price` in the alert |
| `ALLOWED_SYMBOLS` (P) | empty | default | Comma-separated list. Empty allows any symbol |
| `COOLDOWN_SECONDS` (P) | 5 | default | The same symbol and side again inside this time is ignored |
| `MAX_ORDERS_PER_DAY` (P) | 20 | default | Daily cap on real orders. 0 means no cap |
| `ROBINHOOD_ACCOUNT_NUMBER` (P) | empty | default | Empty: use the one account Robinhood lets the agent trade. Not used by Groww |
| `HOST` (S) | 127.0.0.1 | 127.0.0.1 | Where the server listens. Kept as-is; Nginx proxies to it |
| `PORT` (S) | 8000 | **8000** | Port on `127.0.0.1`. The built-in default is 8000; the local Windows copy sets 8001 in its own `.env`. Changing it needs a restart and, on the server, a matching Nginx config update |
| `LOG_LEVEL` (S) | INFO | INFO | `DEBUG` also records every single call made to Robinhood or Groww |
| `ONLY_TRADINGVIEW_IPS` (S) | false | false | Accept webhooks only from TradingView's published addresses |
| `BEHIND_PROXY` (S) | true | true | Read the sender's real address from Nginx's headers |
| `GROWW_API_BASE` (S) | https://api.groww.in | default | Normally left alone |
| `NSE_HOLIDAYS` (S) | empty | default | NSE / BSE holidays as `YYYY-MM-DD`, comma separated. Also editable on the Tickers page |
| `PUBLIC_URL` (S) | empty | **https://profitbridge.ai** | Set explicitly so the dashboard shows the correct webhook URL |
| `ALLOW_SIGNUP` (S) | true | true | Anyone can create an account. Also a switch on the Users page |
| `DASHBOARD_REMOTE` (S) | false | **true** | Required for the dashboard to work through Nginx. Set deliberately — see [Commands used to get here](#commands-used-to-get-here-for-reference--repeating-on-a-new-box) |
| `OPEN_DASHBOARD` (S) | true | irrelevant | Windows-only, no effect on a headless Linux server |
| `TUNNEL_AUTOSTART` (S) | false | false | Not used — Nginx handles the public address instead of `cloudflared`. Starting the tunnel from the dashboard is refused on the live site, because a quick tunnel saves its temporary address as `PUBLIC_URL` |
| `OAUTH_REDIRECT_URI` (S) | empty | empty | Where Robinhood sends the browser after approval. Empty = `http://127.0.0.1:8765/callback`, the only address Robinhood accepts for this app (the domain was refused) |
| `OAUTH_CLIENT_NAME` (S) | ProfitBridge | **ProfitBridge** | The app name Robinhood shows on its approval page |
| `ROBINHOOD_MCP_URL`, other `OAUTH_*` | | default | Normally left alone |
| `ROBINHOOD_LOGIN_ENABLED` (S) | true | default | false removes the email + password way of connecting Robinhood for everyone |
| `ROBINHOOD_LOGIN_TOKEN_SECONDS` (S) | 86400 | default | How long a new access token of that connection lives. It is renewed about 6 hours before the end |
| `ROBINHOOD_API_BASE`, `ROBINHOOD_LOGIN_CLIENT_ID`, `ROBINHOOD_API_VERSION` (S) | | default | Normally left alone (the tests point the first at a stand-in server) |

Groww credentials are deliberately **not** in `.env`: every person adds their own on the Groww page, so one install can serve several Groww accounts.

## The activity log

Every log line goes to three places at once:

| Where | What is there | Kept |
|---|---|---|
| `storage/logs/bridge.log` | Everything, as text | Rotated at 5 MB, 5 old files kept |
| `journalctl -u profitbridge -f` | Everything, as it happens, from the systemd service | Standard systemd journal retention |
| The **Logs** page (administrators) / **Activity** page (members), per account | Administrators: everything ProfitBridge writes plus library warnings and errors. Members: their own account's activity in plain words | In that account's database, never deleted automatically |

ProfitBridge writes under five names — `bridge` (the engine), `dashboard` (the web layer), `groww`, `rh_client` and `rh_login` (the brokers) — and all five reach the Logs page. Anything else, such as a noisy HTTP library, only reaches it as a warning or an error, so the page cannot be flooded.

**What is logged.** Every webhook request and its outcome; every safety check that refused something and why; every order attempt with its arguments and the broker's exact reply; every token fetch, renewal and failure; every connect attempt, including the status code, the broker's own error code and a snippet of its raw reply; every country switch and settings change; and every fill picked up by the order tracker.

**When something is refused.** Set `LOG_LEVEL=DEBUG` in `.env` and restart (`systemctl restart profitbridge`). Every single call to Robinhood or Groww is then recorded with its URL, its arguments and the full answer, which is what you want while working out why a key or an order was turned down. Put it back to `INFO` afterwards; `DEBUG` writes a lot.

Secrets are never logged: webhook secrets, API secrets, TOTP secrets and tokens are masked or left out entirely.

**Who sees what.** Members see an **Activity** page: only ProfitBridge's own lines about their account, first line only, with friendly level names (Info, Warning, Problem). Library errors, tracebacks, logger names and sign-in plumbing are left out. Administrators see the full **Logs** page for their own account, and a **Server log (all accounts)** view that reads `storage/logs/bridge.log` (every account, plus start-up and webhook lines) with search and download (`/api/admin/server-log.txt`). Members get `403` on the server log. Both pages have live updates, search and a download button (`/api/logs/export.txt`, which gives members their activity only).

## Safety and security

**Order safety**

- Dry run is the default (and currently on). Real trading must be turned on deliberately.
- Every alert passes the limits above before anything is built.
- Order arguments are validated against the broker's own tool schema before sending. A mismatch is refused, never sent.
- An order is **never retried** after it was sent. Each order also carries a unique reference id, so it cannot be placed twice.
- Orders are processed one at a time. TradingView is answered immediately.
- An alert cannot choose the account. The account comes from your settings or from the broker.
- Robinhood's **Trade approvals** setting (in the Agentic account's Agent Settings) adds a manual approval in the Robinhood app for each order. The bridge reports such orders as waiting for approval.
- Groww order calls are rate-limited well inside Groww's own limits, so an order is never lost to a 429.

**Access**

- Every page and every data request needs a signed-in account. Passwords are stored only as salted scrypt hashes. A session is a random token in an `HttpOnly`, `SameSite=Strict` cookie (`Secure` over https, which the live deployment always uses); the server keeps only its hash. Sessions last 30 days and end at sign-out; changing the password signs out all other browsers.
- Each request works only with the signed-in person's database, settings and broker login. They are separate files per account, so one account's data cannot appear in another's.
- Eight wrong passwords for one email or from one address block further tries for 15 minutes. Wrong webhook secrets are limited the same way.
- The bridge itself listens on `127.0.0.1:8000` only — **not exposed directly to the internet**. Nginx is the only thing allowed to reach it, and Nginx itself is the only thing the firewall lets through on 80/443.
- **Note on `DASHBOARD_REMOTE=true`**: by default the app would return "Not Found" for dashboard pages reached through a proxy, serving only `/webhook` publicly. On this deployment that restriction was deliberately lifted so the dashboard works at `https://profitbridge.ai`. This is safe because the dashboard still requires sign-in (see above) — but it does mean the *login page itself* is reachable by anyone who visits the domain, not just from one trusted PC. Worth knowing if a stricter setup is ever wanted (e.g. an additional HTTP Basic Auth layer in Nginx in front of everything, or restricting access by IP).
- Dashboard actions need a same-origin request with a custom header, so another website open in your browser cannot send orders through it.
- The webhook secret is compared in constant time and is never written to logs or the database.
- Each broker login is stored in `storage/data/users/<id>/`. Whoever can read the `storage/data` folder can trade those accounts. Keep the folder private — it's root-only on this server and excluded from git.
- SSH access is key-only, no password login, firewalled to allow only SSH/HTTP/HTTPS.
- SSL/TLS is handled by Let's Encrypt via Certbot, auto-renewing before expiry.

## Where data is stored

| File | Content |
|---|---|
| `storage/data/accounts.db` | Accounts, sessions, personal settings, tickers and their market, subscriptions (money, shares, profit per person and ticker), every signal and its result per account |
| `storage/data/users/<id>/bridge.db` | One database per account: `alerts`, `orders`, `logs`, `portfolio_points`. Nothing is deleted automatically |
| `storage/data/users/<id>/robinhood_auth.json` | That account's Robinhood **Agentic** login tokens (private) |
| `storage/data/users/<id>/robinhood_login_auth.json` | That account's Robinhood **email + password** login (private): tokens, the device id and the masked email, never the password. A login an earlier version saved inside `robinhood_auth.json` is moved here by itself |
| `storage/data/users/<id>/groww_auth.json` | That account's Groww credential and access token (private) |
| `storage/data/tools.json` | The tool list last read from Robinhood |
| `storage/logs/bridge.log` | Text log, rotated at 5 MB |
| `storage/logs/orders.jsonl` | One JSON line per order attempt |
| `.env` | Server settings (private) |

All under `/root/apps/profitbridge/storage/` on the live server. Back up the `storage` folder to keep your history. `_backup/` holds copies taken before big changes. Deleting `storage` starts the install over from nothing. None of `storage/`, `.env`, or `_backup/` are committed to git (see `.gitignore`).

## Command line

On Linux: `./manage.sh` is a shortcut for `.venv/bin/python artisan.py` (create this wrapper if it doesn't exist yet — see note in Known limits). On Windows: `manage.bat` does the same for `python artisan.py`. Commands work for the administrator's account, or for the account named with `--user EMAIL` **before** the command, for example `manage.sh --user ali@example.com status`. `manage.sh users` lists the accounts.

| Command | What it does |
|---|---|
| `manage.sh users` | List the accounts |
| `manage.sh country US` / `manage.sh country IN` | Choose Robinhood (United States) or Groww (India) for this account |
| `manage.sh groww --api-key K --api-secret S` | Connect Groww. Use `--totp-secret` instead of `--api-secret` for the TOTP flow, and `--exchange` / `--product` to change NSE / CNC |
| `manage.sh login` | Robinhood login from the terminal (`--manual` to paste the address, `--no-browser` to only print the link). The Connect page in the app does the same |
| `manage.sh signin` | Robinhood with email and password from the terminal (asks for the password without showing it, and for any code). Restart the bridge afterwards |
| `manage.sh status` | Check the login and the connection, and when the token expires |
| `manage.sh accounts` | Show your accounts and which one the agent can trade |
| `manage.sh tools` | Read the tool list from your broker |
| `manage.sh show TOOL` | Show one tool's arguments |
| `manage.sh test --symbol RELIANCE --side buy --qty 1` | Dry-run test order (`--live` for a real one, asks for `YES`) |
| `manage.sh call TOOL "{...}"` | Call one broker tool directly |
| `manage.sh logout` | Delete the saved login |

The Groww **access-token** flow is on the dashboard only, because the token has to be copied from Groww by hand each morning; the command line takes an API key.

On the live server, until a `manage.sh` wrapper exists, run commands directly:
```bash
cd /root/apps/profitbridge
.venv/bin/python artisan.py status
```

## Tests

```bash
./run_tests.sh   # Linux (create this wrapper if missing — see Known limits)
run_tests.bat    # Windows
```

Or directly, until the wrapper exists:
```bash
cd /root/apps/profitbridge
.venv/bin/python tests/run_all.py
```

It starts a stand-in Groww server on `127.0.0.1:9123` so **nothing ever touches the real api.groww.in or Robinhood**, wipes `storage/` first and runs each suite on its own port. Your real data and real accounts are never involved. **Not yet run on the production server** — worth doing before connecting a real broker.

| Suite | What it proves |
|---|---|
| `tests/test_groww_engine.py` | The token flows, the TOTP code against the RFC 6238 test vectors, Groww → ProfitBridge field mapping, orders, fills and Indian market hours |
| `tests/test_dashboard_http.py` | The dashboard API end to end: sign up, pick a country, connect, subscribe, trade, export |
| `tests/test_routes_smoke.py` | Every page and API route the dashboard uses answers without a 404 or a 500, in 80 checks. This is what catches a helper that went missing when a file was split |
| `tests/test_us_regression.py` | Robinhood behaves exactly as it did before Groww existed |
| `tests/test_robinhood_login.py` | The email + password connection against a stand-in Robinhood (`tests/mock_robinhood.py`, port 9124): every verification flow, two people at once, orders sent once, expiry, renewal, outage, restart, disconnect, and that the password reaches no file and no log |
| `tests/test_ui.js` | The real dashboard in a real browser (Playwright): the country picker, the Groww form in all three flows, the sidebar swap, currency formatting |

`tests/mock_groww.py` is the stand-in Groww server; `tests/run_all.py` is what the test runner scripts run. The browser suite is skipped with a note if Node or Playwright is not installed; the four Python suites always run.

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
| `tests/` | every suite, run with the test runner script. Nothing touches a real broker |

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
| `No module named 'dotenv'` | Packages are not installed. Re-run the venv/pip install steps |
| `rpds-py` or `pydantic-core` fails to install | Python is too new for a prebuilt package. Use Python 3.13 and try again |
| `error while attempting to bind on address` | The port is in use. Change `PORT` in `.env`, update the Nginx `proxy_pass` to match, and restart both |
| `{"detail":"Not Found"}` on `/webhook` or on the dashboard | If through Nginx/a proxy: check `DASHBOARD_REMOTE=true` is set in `.env` and the app was restarted after. If directly on `127.0.0.1`, check nothing else is bound to the port |
| `Unauthorized` | The secret in the alert does not match Settings |
| The Logs page is empty | Nothing has happened yet, or `LOG_LEVEL` is not `INFO`/`DEBUG`. Every connect attempt is logged, so try connecting and look again |
| Groww: **HTTP 400** with no detail | Update to this version. The Groww page now shows Groww's own status, error code and reply. The usual cause is pasting an **access token** into the **API key** box: pick the matching flow in "How you sign in" |
| Groww: `refused the API key` | With the key + secret flow the key needs approving once a day at groww.in/trade-api/api-keys. Approve it, then press **Renew token**. The TOTP flow has no daily step |
| Groww: `your access token has expired` | The access-token flow ended its day at 6:00 AM IST. Make a new token at groww.in/trade-api/api-keys and paste it again, or move to the TOTP flow so this stops happening |
| Groww: connected, then shows disconnected | Fixed in this version: a pasted access token saves no API key, and five checks were testing only for the key. Update and connect again |
| Groww: `trades whole shares only` | India has no fractional shares. Send a whole number in `qty`, or let auto trading work it out |
| Groww: a signal was skipped as `Market closed` | NSE and BSE run 9:15–15:30 IST, Monday to Friday. Add exchange holidays on the Tickers page |
| Dashboard says the broker is offline | Open the **Robinhood** or **Groww** page and connect |
| After approving Robinhood, the browser lands on `http://127.0.0.1:8765/callback?code=...` and it does not load | Expected on the live site. Copy that address and go back to the ProfitBridge tab: it connects by itself (allow clipboard access when Chrome asks). Or press Ctrl+V on the page. The code is single-use and expires within about a minute |
| Robinhood shows "Uh oh! Something's gone wrong" (`robinhood.com/oauth/error`) | Robinhood refused the return address. Make sure `OAUTH_REDIRECT_URI` in `.env` is empty (or `http://127.0.0.1:8765/callback`), restart, and press **Connect Robinhood** again |
| Forgot a password | There is no email reset yet. An administrator can turn the account off; a new password currently needs a new account. Do not lose the administrator's password |
| "Unsuccessful HTTP response" on Robinhood's site | Robinhood's page failed. Retry, try a private window, or contact Robinhood |
| `Server disconnected` during login | Network problem reaching the broker. Try again |
| `No active option contract found` | Check expiration, strike and call/put |
| Orders wait for approval | Trade approvals is on in the Robinhood app |
| TradingView alert never arrives | Check `https://profitbridge.ai/webhook` is reachable (`curl -I` it), the message is valid JSON, and the secret matches |
| `ssh: Permission denied (publickey)` | Wrong key used. Use `ssh -i ~/.ssh/tradebridge_key root@45.142.140.74` |
| `systemctl` says the service failed | Check `journalctl -u profitbridge -f` for the actual Python traceback |
| Certbot/SSL errors on renewal | Check `certbot certificates` and `systemctl status certbot.timer`. Renewal should be automatic |
| Nginx `404` during `certbot --nginx` | Ubuntu's default site (`/etc/nginx/sites-enabled/default`) may be intercepting the ACME challenge. Remove it (`rm /etc/nginx/sites-enabled/default`) and retry |
| `git pull` refuses, says local changes would be overwritten | Something in `storage/` or `.env` may have gotten tracked by mistake. Check `git status` and `.gitignore` before forcing anything |
| Server running old code after a push | Pushing to GitHub doesn't auto-deploy. SSH in, `git pull`, `systemctl restart profitbridge` — see [Pushing updates to GitHub](#pushing-updates-to-github) |
| In PowerShell `curl -X` or `curl -I` fails oddly | PowerShell's `curl` is aliased to `Invoke-WebRequest`. Use `curl.exe` explicitly for real curl behavior |
| Something broke after a file was moved | Run the test suite. The route smoke suite walks every route the dashboard uses and names the one that fails |

## Roadmap

**Next** (updated to reflect what's actually done)

1. ~~Push the project to `github.com/naeemijaz/profitbridge`~~ — **done**
2. ~~Clone it onto the production server~~ — **done**, at `/root/apps/profitbridge`
3. ~~Point DNS for `profitbridge.ai` at the server~~ — **done**, A/AAAA records at Njalla, propagated
4. ~~Set up HTTPS~~ — **done**, Nginx + Let's Encrypt (Certbot), auto-renewing
5. ~~Set up the systemd service so the bridge survives reboots~~ — **done**, `profitbridge.service`, enabled and running
6. ~~Create the first (admin) account~~ — **done**, logged in successfully
7. **Choose a country (US/Robinhood or India/Groww) — next immediate step**
8. Connect the real broker and place one small live order by hand
9. Create the first real TradingView alert and confirm it arrives at `https://profitbridge.ai/webhook`
10. Run in dry run for several days and review Alerts and Orders
11. Fund the trading account. Ask Robinhood for options trading on it if options are wanted
12. Create a new signal secret (Tickers page → **New secret**) before going live, and paste it into the TradingView alert
13. Go live with small size, and Trade approvals on for Robinhood

**Planned improvements**

- Add `run_tests.sh` and `manage.sh` wrapper scripts for Linux, matching the existing `.bat` files (currently you have to call `.venv/bin/python ...` directly — see Known limits)
- Set up a simple deploy flow (even a one-line script on the server that does `git pull && systemctl restart profitbridge`), since right now deploying a change is a fully manual two-machine process
- **Notifications** (email, Telegram or Discord) for fills, failures and an expired token — which matters most for the Groww access-token flow
- **Groww FNO** so Indian accounts can trade options too
- **Options check**: refuse option alerts up front when the account has no options level
- **Position-aware rules**: do not sell what is not held, cap position size per symbol, flatten at market close
- **Dollar-based orders** and bracket orders (take profit and stop loss)
- **Multi-leg option strategies** and crypto orders
- **Profit per symbol** and option positions in open profit
- **Database backup** and optional clean-up of old log lines
- **Password reset by email** and email verification (needs a mail server)
- **Hosting for many users**: encrypted token storage, and a review of each broker's terms for multi-user apps
- Consider adding HTTP Basic Auth or IP allowlisting in front of the dashboard login, since `DASHBOARD_REMOTE=true` makes the login page itself publicly reachable (still password-protected beyond that point)

## Known limits

- The Robinhood **email + password** connection uses Robinhood's private API, which is not documented or supported by Robinhood and may break without notice; using it, and offering it to other people, is subject to Robinhood's terms. It has only been exercised against a stand-in server so far. It also means people type their Robinhood password into this site: keep HTTPS on and the server private.
- Groww has only been exercised against a stand-in server, not yet against the real `api.groww.in`. The first live connection is the real test.
- Groww's option (FNO) segment is not wired up, so option alerts from Indian accounts are refused.
- Groww publishes no realized-profit list, so closed trades and win rate for Indian accounts are worked out from ProfitBridge's own filled orders. Shares bought outside ProfitBridge have no known cost and are left out.
- The Groww access-token flow cannot renew itself: a token has to be pasted each day after 6:00 AM IST. Use the TOTP flow for unattended trading (important for this 24/7 server deployment).
- NSE and BSE holidays are not built in; add them on the Tickers page so signals on a closed day are skipped cleanly.
- Robinhood has not published developer documentation for the Agentic Trading server. Tool names and arguments were read from the live server and may change; `manage.sh tools` (or `.venv/bin/python artisan.py tools`) refreshes them and schema validation catches mismatches.
- The Agentic account is a cash account. Selling shares bought with unsettled funds can cause good-faith violations.
- Cooldown, duplicate ids and the queue are kept in memory and reset on restart. The daily order count survives restarts.
- The bridge executes whatever the alert says. A wrong strategy produces wrong orders.
- `run_tests.sh` and `manage.sh` don't exist yet as actual files on Linux — only the Windows `.bat` versions do. Use `.venv/bin/python tests/run_all.py` and `.venv/bin/python artisan.py ...` directly until these wrapper scripts are added.
- There is no CI/CD and no automatic deploy. Every code change requires a manual `git pull` + `systemctl restart profitbridge` on the server after pushing from Windows.

This software is a tool, not financial advice. Automated trading can lose money quickly. Start with dry runs and small sizes.