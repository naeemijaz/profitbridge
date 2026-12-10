import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import os as _os
_os.chdir(ROOT)

"""The Users page data: who each account is and where it comes from.

Three people sign up and sign in from different addresses and browsers. The administrator
must then see, per person: the sign-up address and browser, every sign-in and wrong password,
the browsers signed in right now, every address used, and other accounts on the same address.
Nobody but an administrator may read any of it, and no password ever appears in it.
"""
import asyncio, os, shutil, time

PORT = 9342
BASE = f"http://127.0.0.1:{PORT}"
os.environ["PORT"] = str(PORT)
os.environ["OPEN_DASHBOARD"] = "false"
os.environ["BEHIND_PROXY"] = "true"                          # so x-real-ip is the visitor's address, as on the server
os.environ["DASHBOARD_REMOTE"] = "true"
os.environ["ROBINHOOD_MCP_URL"] = "http://127.0.0.1:9/mcp"
shutil.rmtree("storage/data", ignore_errors=True)
shutil.rmtree("storage/logs", ignore_errors=True)

import httpx2  # noqa: E402
import uvicorn  # noqa: E402
import bootstrap.application  # noqa: E402,F401

ok, bad = [], []
CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
SECRET_WORD = "hunter2-very-secret"


def check(name, cond, extra=""):
    (ok if cond else bad).append(name)
    print(f"{'PASS' if cond else 'FAIL'}  {name}{(' -> ' + str(extra)[:300]) if extra and not cond else ''}")


def person(ip, agent):
    return httpx2.AsyncClient(base_url=BASE, timeout=30, headers={"Origin": BASE, "x-profitbridge": "1", "x-real-ip": ip, "user-agent": agent,
                                                                  "accept-language": "en-US,en;q=0.9"})


async def main():
    server = uvicorn.Server(uvicorn.Config("bootstrap.application:app", host="127.0.0.1", port=PORT, log_level="warning"))
    serving = asyncio.create_task(server.serve())
    admin, ann, bob, bob2 = person("198.51.100.1", CHROME), person("203.0.113.7", CHROME), person("203.0.113.7", IPHONE), person("192.0.2.44", CHROME)
    try:
        for _ in range(80):
            if server.started:
                break
            await asyncio.sleep(0.25)
        r = await admin.post("/api/signup", json={"email": "boss@example.com", "password": "password123", "name": "Boss"})
        check("the first account is the administrator", r.status_code == 200, r.text[:200])
        await admin.post("/api/settings", json={"values": {"ALLOW_SIGNUP": True}})
        r = await ann.post("/api/signup", json={"email": "ann@example.com", "password": SECRET_WORD, "name": "Ann"})
        check("a member signs up", r.status_code == 200, r.text[:200])
        r = await bob.post("/api/signup", json={"email": "bob@example.com", "password": "password456", "name": "Bob"})
        check("a second member signs up from the same address", r.status_code == 200, r.text[:200])

        # the list
        users = (await admin.get("/api/admin/users")).json()["users"]
        by = {u["email"]: u for u in users}
        check("the list has all three", len(users) == 3)
        check("the list shows the sign-up address", by["ann@example.com"].get("signup_ip") == "203.0.113.7", by["ann@example.com"])
        check("the list shows the last address and last seen", by["ann@example.com"].get("last_ip") == "203.0.113.7" and by["ann@example.com"].get("last_seen_at"))
        ann_id, bob_id = by["ann@example.com"]["id"], by["bob@example.com"]["id"]

        # only an administrator
        r = await ann.get(f"/api/admin/users/{bob_id}")
        check("a member cannot read another person's details", r.status_code == 403, r.status_code)
        r = await ann.get(f"/api/admin/users/{ann_id}")
        check("a member cannot read even their own admin details", r.status_code == 403, r.status_code)
        r = await httpx2.AsyncClient(base_url=BASE).get(f"/api/admin/users/{ann_id}")
        check("a visitor who is not signed in gets nothing", r.status_code in (401, 403), r.status_code)
        r = await admin.get("/api/admin/users/9999")
        check("an unknown account is a clear 404", r.status_code == 404, r.status_code)

        # Bob: signs out, a wrong password from another address, then signs in there
        await bob.post("/api/logout")
        r = await bob2.post("/api/login", json={"email": "bob@example.com", "password": "not-the-password"})
        check("a wrong password is refused", r.status_code in (400, 401, 403), r.status_code)
        r = await bob2.post("/api/login", json={"email": "bob@example.com", "password": "password456"})
        check("the right password signs in", r.status_code == 200, r.text[:200])
        await bob2.get("/api/me")

        d = (await admin.get(f"/api/admin/users/{bob_id}")).json()
        kinds = [e["kind"] for e in d["events"]]
        check("history: sign-up, sign-out, wrong password, sign-in", sorted(kinds) == sorted(["signup", "logout", "login_failed", "login"]), kinds)
        check("history is newest first", kinds[0] == "login" and kinds[-1] == "signup", kinds)
        check("sign-up address and browser are kept", d["user"]["signup_ip"] == "203.0.113.7" and "iPhone" in (d["user"]["signup_agent"] or ""), d["user"])
        failed = next(e for e in d["events"] if e["kind"] == "login_failed")
        check("the wrong password shows where it came from", failed["ip"] == "192.0.2.44" and "Chrome" in failed["agent"], failed)
        ips = {a["ip"]: a for a in d["addresses"]}
        check("both addresses are listed", set(ips) == {"203.0.113.7", "192.0.2.44"}, list(ips))
        check("an address says what it was used for", "wrong password" in ips["192.0.2.44"]["used_for"] and "sign-up" in ips["203.0.113.7"]["used_for"], ips)
        check("one browser is signed in now, with address and browser", len(d["sessions"]) == 1 and d["sessions"][0]["ip"] == "192.0.2.44"
              and "Chrome" in (d["sessions"][0]["agent"] or ""), d["sessions"])
        check("last seen is now", d["last_seen_at"] and abs(time.time() - d["last_seen_at"]) < 60, d["last_seen_at"])
        check("the other account on the same address is found", [s["email"] for s in d["same_address"]] == ["ann@example.com"], d["same_address"])
        check("sign-in counts", d["event_counts"].get("login") == 1 and d["event_counts"].get("login_failed") == 1, d["event_counts"])
        check("broker: nothing chosen, nothing connected", d["broker"]["country_chosen"] is False and d["broker"]["connected"] is False
              and d["broker"]["robinhood"] == [], d["broker"])
        check("no orders, no subscriptions", d["orders"] == {} and d["subscriptions"] == [] and d["last_orders"] == [])

        d = (await admin.get(f"/api/admin/users/{ann_id}")).json()
        check("Ann also shows Bob on the same address", [s["email"] for s in d["same_address"]] == ["bob@example.com"], d["same_address"])
        text = (await admin.get(f"/api/admin/users/{ann_id}")).text + (await admin.get("/api/admin/users")).text
        check("no password or password hash is in the answer", SECRET_WORD not in text and "password_hash" not in text and "pbkdf2" not in text.lower()
              and "scrypt" not in text.lower() and "token" not in text.lower())

        # a wrong password for an address nobody has: nothing is recorded, nothing is revealed
        r = await bob2.post("/api/login", json={"email": "nobody@example.com", "password": "x"})
        check("an unknown email is refused the same way", r.status_code in (400, 401, 403), r.status_code)

        # the administrator turns an account off: it is in that account's history
        await admin.post(f"/api/admin/users/{ann_id}", json={"disabled": True})
        d = (await admin.get(f"/api/admin/users/{ann_id}")).json()
        check("turning an account off is in its history", d["events"][0]["kind"] == "admin" and "boss@example.com" in d["events"][0]["detail"], d["events"][:1])
        check("a turned-off account is signed out everywhere", d["sessions"] == [], d["sessions"])
        await admin.post(f"/api/admin/users/{ann_id}", json={"disabled": False})

        # a password change is recorded, without the password
        r = await bob2.post("/api/password", json={"current": "password456", "new": "password789-new"})
        if r.status_code == 200:
            d = (await admin.get(f"/api/admin/users/{bob_id}")).json()
            check("a password change is in the history, without the password", d["events"][0]["kind"] == "password" and "password789" not in str(d["events"]), d["events"][:1])
    finally:
        for c in (admin, ann, bob, bob2):
            await c.aclose()
        server.should_exit = True
        try:
            await asyncio.wait_for(serving, 40)
        except Exception:
            pass


asyncio.run(main())
print(f"\n{len(ok)} passed, {len(bad)} failed")
if bad:
    print("FAILED:", *bad, sep="\n  ")
sys.exit(1 if bad else 0)
