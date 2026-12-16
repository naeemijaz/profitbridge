"""
Run every test.

    python tests/run_all.py          (or run_tests.bat on Windows)

It starts a stand-in Groww server on port 9123 and a stand-in Robinhood server on
port 9124, so nothing touches the real api.groww.in or api.robinhood.com, runs the
nine Python suites, and then the two browser suites if Node and Playwright are installed. Each suite uses its own port and wipes storage/ first,
so your real data is never involved.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"

SUITES = [
    ("Groww engine", "test_groww_engine.py"),
    ("Dashboard API", "test_dashboard_http.py"),
    ("Every route answers", "test_routes_smoke.py"),
    ("Robinhood (US) unchanged", "test_us_regression.py"),
    ("Robinhood email + password", "test_robinhood_login.py"),
    ("Webhook: no signal is lost", "test_webhook.py"),
    ("Users: who each account is", "test_users.py"),
    ("Two countries, one person", "test_countries.py"),
    ("Several logins of one broker", "test_multi.py"),
]

MOCKS = (("mock_groww:app", 9123, "/debug/orders", "Groww"), ("mock_robinhood:app", 9124, "/debug/state", "Robinhood"))


class Mocks:
    """Both stand-in brokers, started fresh for every suite."""

    def __init__(self, procs: list[subprocess.Popen]):
        self.procs = procs

    def terminate(self) -> None:
        for proc in self.procs:
            proc.terminate()

    def wait(self, timeout: float = 10) -> None:
        for proc in self.procs:
            proc.wait(timeout=timeout)

    def kill(self) -> None:
        for proc in self.procs:
            proc.kill()


def mock_server() -> Mocks:
    import httpx2

    procs = []
    for target, port, probe, label in MOCKS:
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", target, "--host", "127.0.0.1",
                                 "--port", str(port), "--log-level", "warning"], cwd=TESTS)
        procs.append(proc)
        for _ in range(60):
            try:
                if httpx2.get(f"http://127.0.0.1:{port}{probe}", timeout=2).status_code == 200:
                    break
            except Exception:
                pass
            time.sleep(0.5)
        else:
            for started in procs:
                started.terminate()
            raise SystemExit(f"the stand-in {label} server did not start")
    return Mocks(procs)


def main() -> int:
    os.chdir(ROOT)
    results: list[tuple[str, bool]] = []
    for title, script in SUITES:
        print(f"\n=========== {title} ===========")
        mock = mock_server()
        try:
            code = subprocess.call([sys.executable, str(TESTS / script)])
        finally:
            mock.terminate()
            try:
                mock.wait(timeout=10)
            except Exception:
                mock.kill()
        results.append((title, code == 0))

    # The two browser suites: the scripted walk-through, then a look at every page in both
    # countries on three screen sizes (script errors, failed requests, sideways scrolling, wrong broker).
    for title, script in (("Browser", "test_ui.js"), ("Whole site, every page", "audit_ui.js")):
        if not shutil.which("node"):
            print("node is not installed, skipping the browser suites")
            break
        print(f"\n=========== {title} (Playwright) ===========")
        shutil.rmtree(ROOT / "storage/data", ignore_errors=True)
        shutil.rmtree(ROOT / "storage/logs", ignore_errors=True)
        (ROOT / "storage/data").mkdir(parents=True, exist_ok=True)
        mock = mock_server()
        env = {**os.environ, "GROWW_API_BASE": "http://127.0.0.1:9123", "ROBINHOOD_API_BASE": "http://127.0.0.1:9124",
               "ROBINHOOD_MCP_URL": "http://127.0.0.1:9/mcp", "OPEN_DASHBOARD": "false"}
        if script == "test_ui.js":
            env.pop("ROBINHOOD_MCP_URL")
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "bootstrap.application:app", "--host",
                                   "127.0.0.1", "--port", "9444", "--log-level", "warning"], env=env)
        time.sleep(7)
        try:
            code = subprocess.call(["node", script], cwd=TESTS)
            results.append((title, code == 0))
        except FileNotFoundError:
            print("node is not installed, skipping the browser suites")
        finally:
            server.terminate()
            mock.terminate()
            try:
                server.wait(timeout=40)
                mock.wait(timeout=10)
            except Exception:
                server.kill()
                mock.kill()

    print("\n=========== Summary ===========")
    for title, passed in results:
        print(f"  {'PASS' if passed else 'FAIL'}  {title}")
    failed = [t for t, passed in results if not passed]
    print(f"\n{len(results) - len(failed)} of {len(results)} suites passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
