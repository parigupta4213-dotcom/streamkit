import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from streamkit.analytics import create_session, end_session
from streamkit.server import create_server


class HistoryEndpointTests(unittest.TestCase):
    def fetch(self, server, path):
        host, port = server.server_address[:2]
        try:
            with urllib.request.urlopen(f"http://{host}:{port}{path}", timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def serve(self, analytics_path):
        server = create_server("127.0.0.1", 0, analytics_path=analytics_path)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def test_missing_database_returns_empty_history_without_creating_it(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "analytics.db"
            status, payload = self.fetch(self.serve(path), "/api/history")
            self.assertEqual(status, 200)
            self.assertEqual(payload["sessions"], [])
            self.assertEqual(payload["summary"]["session_count"], 0)
            self.assertFalse(path.exists())

    def test_stored_sessions_are_returned_with_summary_and_limit(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "analytics.db"
            first = create_session(path, title="Synthetic first", started_at="2026-01-01T10:00:00+00:00")
            end_session(path, first, ended_at="2026-01-01T11:00:00+00:00", duration_seconds=3600)
            second = create_session(path, title="Synthetic second", started_at="2026-01-02T10:00:00+00:00")
            end_session(path, second, ended_at="2026-01-02T10:30:00+00:00", duration_seconds=1800)
            status, payload = self.fetch(self.serve(path), "/api/history?limit=1")
            self.assertEqual(status, 200)
            self.assertEqual([item["title"] for item in payload["sessions"]], ["Synthetic second"])
            self.assertEqual(payload["summary"]["session_count"], 1)

    def test_invalid_limit_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            server = self.serve(Path(td) / "analytics.db")
            for path in ("/api/history?limit=0", "/api/history?limit=201", "/api/history?limit=no"):
                status, payload = self.fetch(server, path)
                self.assertEqual(status, 400)
                self.assertIn("limit", payload["error"])


if __name__ == "__main__":
    unittest.main()
