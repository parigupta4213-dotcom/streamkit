"""Local disposable browser fixtures for issue #175.

Run from the repository root: python tests/manual_alerts_fixture.py
Only binds to loopback; never reads or changes your regular dashboard data.
"""
from __future__ import annotations

import argparse
import functools
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from streamkit.alerts import Alert  # noqa: E402
from streamkit.server import DashboardHandler, WEB_DIR, create_server  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args()
    failure = threading.Event()
    delayed = threading.Event()

    class FixtureHandler(DashboardHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/api/state" and delayed.is_set():
                delayed.clear()
                time.sleep(5)
            if path in ("/api/state", "/api/events") and failure.is_set():
                self._send_json(503, {"error": "Synthetic fixture: local server unavailable"})
                return
            super().do_GET()

    with tempfile.TemporaryDirectory(prefix="streamkit-alert-fixtures-") as directory:
        root = Path(directory)
        server = create_server("127.0.0.1", args.port, registry_path=root / "servers.json", alert_path=root / "alerts.json", setup_path=root / "setup.json", state_path=root / "state.json")
        server.RequestHandlerClass = functools.partial(FixtureHandler, directory=str(WEB_DIR))
        store = server.alert_store
        next_id = 0

        def console():
            nonlocal next_id
            print("Fixture controls: a = add synthetic alert, k = acknowledge all, f = fail requests, r = restore, l = delay next state request, q = quit", flush=True)
            while True:
                try:
                    action = input("fixture> ").strip().lower()
                except EOFError:
                    return
                if action == "a":
                    next_id += 1
                    store.add(Alert(id=f"test-{next_id}", type="low_bitrate", severity="warning", message=f"Synthetic test alert {next_id}", timestamp=time.time()))
                    server.state_service.external_update("fixture.alert", "Synthetic alert added.")
                    print("Added synthetic alert. Click Refresh alerts.", flush=True)
                elif action == "k":
                    store.acknowledge_all()
                    server.state_service.external_update("fixture.ack", "Synthetic alerts acknowledged.")
                    print("Acknowledged all synthetic alerts. Click Refresh alerts, then Unread.", flush=True)
                elif action == "f":
                    failure.set()
                    print("Snapshot requests will fail. Click Refresh alerts.", flush=True)
                elif action == "r":
                    failure.clear()
                    print("Requests restored. Click Try again.", flush=True)
                elif action == "l":
                    delayed.set()
                    print("Next snapshot is delayed five seconds. Click Refresh alerts from an empty list.", flush=True)
                elif action == "q":
                    server.shutdown()
                    return
                else:
                    print("Use a, k, f, r, l or q.", flush=True)

        print(f"Open http://127.0.0.1:{args.port}/#alerts (synthetic data only)", flush=True)
        threading.Thread(target=console, daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
