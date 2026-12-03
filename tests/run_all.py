"""
Run every test.

    python tests/run_all.py          (or run_tests.bat on Windows)

It starts a stand-in Groww server on port 9123 so nothing touches the real
api.groww.in, runs the four Python suites, and then the browser suite if Node and
Playwright are installed. Each suite uses its own port and wipes storage/ first,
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
]


def mock_server() -> subprocess.Popen:
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "mock_groww:app", "--host", "127.0.0.1",
                             "--port", "9123", "--log-level", "warning"], cwd=TESTS)
    import httpx2

    for _ in range(60):
        try:
            if httpx2.get("http://127.0.0.1:9123/debug/orders", timeout=2).status_code == 200:
                return proc
        except Exception:
            pass
        time.sleep(0.5)
    raise SystemExit("the stand-in Groww server did not start")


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

    if shutil.which("node") and (TESTS / "node_modules").exists() or shutil.which("node"):
        print("\n=========== Browser (Playwright) ===========")
        shutil.rmtree(ROOT / "storage/data", ignore_errors=True)
        (ROOT / "storage/data").mkdir(parents=True, exist_ok=True)
        mock = mock_server()
        env = {**os.environ, "GROWW_API_BASE": "http://127.0.0.1:9123", "OPEN_DASHBOARD": "false"}
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "bootstrap.application:app", "--host",
                                   "127.0.0.1", "--port", "9444", "--log-level", "warning"], env=env)
        time.sleep(7)
        try:
            code = subprocess.call(["node", "test_ui.js"], cwd=TESTS)
            results.append(("Browser", code == 0))
        except FileNotFoundError:
            print("node is not installed, skipping the browser suite")
        finally:
            server.terminate()
            mock.terminate()

    print("\n=========== Summary ===========")
    for title, passed in results:
        print(f"  {'PASS' if passed else 'FAIL'}  {title}")
    failed = [t for t, passed in results if not passed]
    print(f"\n{len(results) - len(failed)} of {len(results)} suites passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
