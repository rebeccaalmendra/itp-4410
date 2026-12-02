"""Desktop app: the agent runs while the app window is open.

    python3 -m inventory_agent.app             # what the Mac app runs
    python3 -m inventory_agent.app --browser   # same, but in a browser tab

- Opens the dashboard in its own window (pywebview).
- Checks inventory on start-up, then every CHECK_INTERVAL_MINUTES, for as long
  as the window is open. Closing the window stops the agent.
- When a check finds something that needs approval, it brings the window to the
  front and shows a Mac notification. The dashboard then pops up an approval
  window for each recommendation.
- Only one copy runs at a time. Opening the app again brings the window forward.
- The dashboard is served on 127.0.0.1, so only this Mac can reach it.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import config
from .engine import InventoryAgent

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = Path(__file__).resolve().parent / "web"
HEADER = "X-Inventory-Agent"  # browsers can't send this cross-site without permission


class AgentApp:
    def __init__(self, agent: InventoryAgent, interval_minutes: float, url: str, notify: bool = True):
        self.agent = agent
        self.interval = timedelta(minutes=interval_minutes)
        self.url = url
        self.notify_enabled = notify
        self.wake = threading.Event()
        self.stopping = threading.Event()
        self.next_check_at: datetime | None = None
        self.page_last_seen = 0.0  # when the dashboard last asked for data
        self.window = None  # the app window, in desktop mode

    # ---- background checks ---------------------------------------------------

    def scheduler(self) -> None:
        while not self.stopping.is_set():
            self.check_now()
            self.next_check_at = datetime.now().replace(microsecond=0) + self.interval
            self.wake.wait(self.interval.total_seconds())
            self.wake.clear()

    def check_now(self) -> list[dict]:
        new = self.agent.run_check()
        if new:
            self.announce(len(new))
        return new

    def announce(self, count: int) -> None:
        """Get the person's attention: notification, plus the dashboard if it isn't open."""
        if self.notify_enabled:
            noun = "recommendation needs" if count == 1 else "recommendations need"
            mac_notification("Inventory Agent", f"{count} {noun} your approval")
        if self.window is not None:
            self.bring_to_front()
        elif self.notify_enabled and time.time() - self.page_last_seen > 10:
            webbrowser.open(self.url)

    def bring_to_front(self) -> None:
        if self.window is None:
            return
        try:
            self.window.restore()
            self.window.show()
            self.window.on_top = True
            threading.Timer(1.5, lambda: setattr(self.window, "on_top", False)).start()
            activate_mac_app()
        except Exception:  # the window may be closing
            pass

    def quit(self) -> None:
        self.stopping.set()
        self.wake.set()
        if self.window is not None:
            self.window.destroy()

    # ---- data for the dashboard ----------------------------------------------

    def snapshot(self) -> dict:
        self.page_last_seen = time.time()
        return {
            **self.agent.snapshot(),
            "next_check_at": self.next_check_at.isoformat() if self.next_check_at else None,
            "interval_minutes": self.interval.total_seconds() / 60,
        }


def activate_mac_app() -> None:
    """Make this app the frontmost one on macOS."""
    try:
        from AppKit import NSApplication
        from PyObjCTools import AppHelper
        AppHelper.callAfter(lambda: NSApplication.sharedApplication().activateIgnoringOtherApps_(True))
    except Exception:
        pass


def name_mac_app(name: str, icon: Path) -> None:
    """Show the app's own name and icon in the Dock and menu bar instead of Python's."""
    try:
        from AppKit import NSApplication, NSImage
        from Foundation import NSBundle
        info = NSBundle.mainBundle().localizedInfoDictionary() or NSBundle.mainBundle().infoDictionary()
        if info is not None:
            info["CFBundleName"] = name
        if icon.exists():
            NSApplication.sharedApplication().setApplicationIconImage_(NSImage.alloc().initWithContentsOfFile_(str(icon)))
    except Exception:
        pass


def mac_notification(title: str, message: str) -> None:
    if sys.platform != "darwin":
        return
    script = f'display notification {json.dumps(message)} with title {json.dumps(title)} sound name "Glass"'
    subprocess.run(["osascript", "-e", script], check=False, capture_output=True)


def make_handler(app: AgentApp, server_ref: dict):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep the log quiet
            pass

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, data) -> None:
            self._send(status, json.dumps(data, default=str).encode(), "application/json")

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self._send(200, (WEB_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/state":
                self._json(200, app.snapshot())
            elif self.path == "/api/ping":
                self._json(200, {"app": "inventory-agent"})
            else:
                self._json(404, {"error": "Not found"})

        def do_POST(self):
            host = (self.headers.get("Host") or "").split(":")[0]
            if self.headers.get(HEADER) != "1" or host not in ("127.0.0.1", "localhost"):
                return self._json(403, {"error": "Forbidden"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                if self.path == "/api/decide":
                    q = body.get("new_quantity")
                    outcome = app.agent.decide(
                        body.get("rec_id", ""), body.get("decision", ""), body.get("reason", ""),
                        int(q) if q not in (None, "") else None,
                    )
                    return self._json(200, outcome)
                if self.path == "/api/check-now":
                    new = app.check_now()
                    return self._json(200, {"new_recommendations": len(new)})
                if self.path == "/api/resolve-escalation":
                    app.agent.resolve_escalation(body.get("rec_id", ""), body.get("note", ""))
                    return self._json(200, {"ok": True})
                if self.path == "/api/reset-demo":
                    app.agent.reset_demo()
                    app.check_now()
                    return self._json(200, {"ok": True})
                if self.path == "/api/focus":
                    app.bring_to_front()
                    return self._json(200, {"ok": True})
                if self.path == "/api/quit":
                    self._json(200, {"ok": True})
                    app.quit()
                    threading.Thread(target=server_ref["server"].shutdown, daemon=True).start()
                    return
                return self._json(404, {"error": "Not found"})
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": str(e)})

    return Handler


def already_running(url: str) -> bool:
    try:
        with urllib.request.urlopen(url + "api/ping", timeout=1) as r:
            return json.loads(r.read()).get("app") == "inventory-agent"
    except OSError:
        return False


def focus_running_app(url: str) -> None:
    req = urllib.request.Request(url + "api/focus", data=b"{}", method="POST",
                                 headers={HEADER: "1", "Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=2).close()
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m inventory_agent.app", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", default=str(ROOT / "data" / "sample"))
    parser.add_argument("--state", default=str(ROOT / "state"), help="folder where the agent keeps its memory")
    parser.add_argument("--as-of", type=date.fromisoformat, default=config.SAMPLE_AS_OF)
    parser.add_argument("--interval-minutes", type=float, default=config.CHECK_INTERVAL_MINUTES)
    parser.add_argument("--port", type=int, default=config.APP_PORT)
    parser.add_argument("--browser", action="store_true", help="use a browser tab instead of an app window")
    parser.add_argument("--no-notify", action="store_true", help="no Mac notifications or auto-open")
    parser.add_argument("--headless", action="store_true",
                        help="no window, browser or notifications: just the agent and dashboard server (for testing)")
    args = parser.parse_args(argv)
    if args.headless:
        args.browser, args.no_notify = True, True

    url = f"http://{config.APP_HOST}:{args.port}/"
    if already_running(url):
        if args.browser:
            webbrowser.open(url)
        else:
            focus_running_app(url)
        return 0

    agent = InventoryAgent(Path(args.data), Path(args.state), args.as_of)
    app = AgentApp(agent, args.interval_minutes, url, notify=not args.no_notify)
    server_ref: dict = {}
    server = ThreadingHTTPServer((config.APP_HOST, args.port), make_handler(app, server_ref))
    server_ref["server"] = server
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"Inventory Agent running at {url}", flush=True)

    if args.browser:
        app.page_last_seen = time.time()  # we're opening it now, so don't open a second tab
        if not args.headless:
            webbrowser.open(url)
        threading.Thread(target=app.scheduler, daemon=True).start()
        try:
            while not app.stopping.is_set():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
    else:
        import webview  # pywebview: a native window that shows the dashboard

        name_mac_app("Inventory Agent", Path(__file__).resolve().parent / "web" / "icon.png")
        app.window = webview.create_window(
            "Inventory Agent", url, width=1320, height=900, min_size=(960, 640),
        )
        # Start checking only once the window is showing, so the first popup has somewhere to go.
        app.window.events.shown += lambda: threading.Thread(target=app.scheduler, daemon=True).start()
        webview.start()  # returns when the window is closed
        app.stopping.set()
        app.wake.set()

    agent.log.record("app", "app_closed")
    server.shutdown()
    server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
