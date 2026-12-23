"""Run local dashboard acceptance in a fresh headless browser and isolated store."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

from fastapi import Request
from fastapi.responses import HTMLResponse, Response
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run(browser, work, portfolio=False):
    os.environ.update(EQUITY_INSIGHTS_DB=str(work / "acceptance.db"), EQUITY_INSIGHTS_REQUIRE_AUTH="0")
    from equity_insights.app import main
    from equity_insights.regulatory.registry import activate_package

    main.BACKUP_DIR = work / "backups"
    base = work / "regulatory_packages"
    base.mkdir()
    for package in main.REGULATORY_BASE_DIR.glob("za-*.json"):
        shutil.copy(package, base)
    activate_package("za-ee-sectoral-targets-2025", base)
    main.REGULATORY_BASE_DIR = base
    app = main.create_app()
    result = {}
    done = threading.Event()

    @app.get("/acceptance")
    async def page(request: Request):
        index = next(route.endpoint for route in app.routes if route.path == "/")
        html = (await index(request)).body.decode()
        return HTMLResponse(html.replace("<head>", '<head><script src="/acceptance.js"></script>'))

    if portfolio:
        from synthetic_reference import browser_cases

        @app.get("/validation-cases")
        async def cases():
            return browser_cases()

    @app.get("/acceptance.js")
    async def driver():
        source = Path(__file__).with_name("browser_acceptance.js").read_text()
        if portfolio:
            source += "\n" + Path(__file__).with_name("portfolio_browser.js").read_text()
        return Response(source, media_type="text/javascript")

    @app.post("/result")
    async def finish(body: dict):
        result.update(body)
        done.set()
        return {"ok": True}

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    while thread.is_alive() and not server.started:
        time.sleep(.05)
    profile = work / "profile"
    profile.mkdir()
    url = f"http://127.0.0.1:{sock.getsockname()[1]}/acceptance"
    if browser == "firefox":
        args = ["-headless", "-no-remote", "-profile", str(profile), "--width=1366", "--height=854"]
    elif browser == "chromium":
        args = ["--headless", "--disable-background-networking", "--no-first-run",
                "--disable-gpu", "--window-size=1366,855", f"--user-data-dir={profile}"]
    else:
        raise ValueError(browser)
    env = {**os.environ, "HOME": str(work), "TMPDIR": str(work), "XDG_CACHE_HOME": str(work)}
    log = work / "browser.log"
    with log.open("w") as output:
        proc = subprocess.Popen([browser, *args, url], env=env, stdout=output, stderr=output)
        try:
            for _ in range(720 if portfolio else 360):
                if done.wait(.5) or proc.poll() is not None:
                    break
            if not done.is_set():
                raise RuntimeError(log.read_text()[-1400:])
            print(browser, json.dumps(result, ensure_ascii=False))
            if result.get("errors"):
                raise SystemExit(1)
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            server.should_exit = True
            thread.join(5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".b") as directory:
        run(sys.argv[1], Path(directory), "--portfolio" in sys.argv)
