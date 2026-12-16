# Where everything lives

ProfitBridge is laid out the way a Laravel project is: a thin entry point, a `bootstrap`
that assembles the application, `config` for settings, `app` for the application itself,
`public` for what the browser downloads, and `storage` for everything written at runtime.

```
profitbridge/
├── serve.py                 start the bridge          (start.bat)
├── artisan.py               the command line          (manage.bat)
├── run_tests.bat            run every test
├── setup.bat                one-time install
├── .env                     your settings (private, never committed)
├── .env.example             every setting, explained
│
├── bootstrap/               putting the application together
│   ├── application.py         builds the FastAPI app, start-up and shutdown, wiring
│   └── logging.py             where log lines go: file, console, database
│
├── config/                  settings
│   ├── __init__.py            config.PORT, config.DRY_RUN ... and where the folders are
│   └── orders.json            how an alert becomes a broker order call
│
├── app/
│   ├── brokers/             talking to a broker
│   │   ├── __init__.py        which country uses which broker, currency, minimums
│   │   ├── robinhood.py       Robinhood, first way: OAuth sign-in, token refresh, MCP session
│   │   ├── robinhood_login.py Robinhood, second way: email + password, REST, same tool names
│   │   ├── robinhood_both.py  Robinhood with several connections: one account list, each call to the right one
│   │   ├── groww_multi.py     several Groww accounts side by side, each call to the right one
│   │   └── groww.py           Groww: API key, access token, REST calls, order mapping
│   │
│   ├── models/              everything stored
│   │   ├── accounts.py        users, sessions, settings, tickers, subscriptions, signals
│   │   └── database.py        per-account alerts, orders, logs, portfolio history
│   │
│   ├── services/            the work itself, with no web layer in sight
│   │   ├── engine.py          the order engine and the per-account Bridge
│   │   ├── orders.py          read an alert, check the limits, build the broker call
│   │   ├── signals.py         one signal traded in every subscriber's account
│   │   ├── portfolio.py       profit, win rate, holdings maths
│   │   └── tunnel.py          the Cloudflare tunnel
│   │
│   └── http/                the dashboard and the webhook
│       ├── kernel.py          guards, routers, shared helpers for every controller
│       ├── routes.py          the list of every route the app answers
│       └── controllers/
│           ├── webhook.py       POST /webhook and GET /health  (TradingView)
│           ├── pages.py         index.html and the files under public/
│           ├── auth.py          sign up, sign in, your profile, the user list
│           ├── broker.py        choosing your country
│           ├── groww.py         the Groww connection
│           ├── robinhood.py     the Robinhood connection, accounts and live data
│           ├── portfolio.py     the dashboard home
│           ├── trading.py       the manual trading desk and the order tester
│           ├── auto.py          auto trading and subscriptions
│           ├── tickers.py       the administrator's tickers and signals
│           ├── records.py       alerts, orders, logs and their exports
│           └── system.py        pulse, overview, tunnel, setup, settings
│
├── public/                  what the browser downloads
│   ├── index.html
│   ├── css/style.css
│   ├── js/app.js              the whole dashboard, one file, no build step
│   └── fonts/
│
├── storage/                 written while running, safe to delete to start over
│   ├── data/
│   │   ├── accounts.db          accounts, sessions, tickers, subscriptions, signals
│   │   ├── tools.json           the tool list last read from Robinhood
│   │   └── users/<id>/
│   │       ├── bridge.db           that person's alerts, orders, logs, chart history
│   │       ├── robinhood_auth.json their Robinhood tokens    (private)
│   │       └── groww_auth.json     their Groww API key       (private)
│   └── logs/
│       ├── bridge.log           rotating text log
│       └── orders.jsonl         one line per order attempt
│
├── tests/                   nothing here touches the real brokers
│   ├── run_all.py             runs every suite
│   ├── mock_groww.py          a stand-in for api.groww.in
│   ├── mock_robinhood.py      a stand-in for api.robinhood.com
│   ├── test_robinhood_login.py the email + password connection, engine and dashboard
│   ├── test_webhook.py        the webhook end to end: no signal is lost (restart, bursts, SELL after BUY)
│   ├── test_users.py          what the administrator sees about each account
│   ├── test_countries.py      one person in two countries: nothing of one broker shows in the other
│   ├── audit_ui.js            a walk through every page, both countries, three screen sizes
│   ├── test_multi.py          several Robinhood logins and several Groww accounts side by side
│   ├── test_groww_engine.py   token flow, mapping, orders, fills, market hours
│   ├── test_dashboard_http.py the dashboard API end to end
│   ├── test_routes_smoke.py   every registered route answers
│   ├── test_us_regression.py  Robinhood still behaves exactly as before
│   └── test_ui.js             the browser, with Playwright
│
└── _backup/                 copies taken before big changes
```

## Which way the imports point

```
bootstrap  ->  app.http  ->  app.services  ->  app.models  ->  config
                   |              |                |
                   +--------------+----------------+-->  app.brokers
```

Nothing ever points back up. `app/services/engine.py` does not know the web layer
exists; `bootstrap/application.py` hands the engine's functions to the controllers
through `kernel.attach()`, so there is exactly one place where the two meet.

## I want to change...

| ...this | ...so open |
|---|---|
| a page in the dashboard | `public/js/app.js` (search for `RENDER.<pagename>`) |
| how a page looks | `public/css/style.css` |
| what an API route returns | `app/http/controllers/<area>.py` |
| a rule every route shares (guards, helpers) | `app/http/kernel.py` |
| how an alert is read or checked | `app/services/orders.py` |
| how a buy / sell signal is shared out | `app/services/signals.py` |
| how an order is actually sent | `app/services/engine.py` |
| anything Groww specific | `app/brokers/groww.py` |
| anything Robinhood specific | `app/brokers/robinhood.py` (Agentic) or `app/brokers/robinhood_login.py` (email + password) |
| currency, minimum, market hours per country | `app/brokers/__init__.py` and `app/services/signals.py` |
| a stored field | `app/models/accounts.py` or `app/models/database.py` |
| a setting | `config/__init__.py` and `.env.example` |
| the order template sent to a broker | `config/orders.json` |

## Running it

| | |
|---|---|
| `start.bat` | runs `serve.py` |
| `manage.bat <command>` | runs `artisan.py` |
| `run_tests.bat` | runs `tests/run_all.py` |
