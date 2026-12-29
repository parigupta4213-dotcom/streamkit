"""HTTP edge-case tests for the dashboard server (issue #67).

These tests cover the static-file surface of ``streamkit/server.py`` and the
shutdown endpoint's action-header guard. They bind only to 127.0.0.1 on an
ephemeral port, use the standard library only, and change no production
behaviour.
"""

from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Dict, Optional, Tuple

from streamkit.server import create_server


class ServerHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.server = create_server(
            "127.0.0.1",
            0,
            registry_path=root / "servers.json",
            alert_path=root / "alerts.json",
            setup_path=root / "setup.json",
            state_path=root / "dashboard-state.json",
        )
        self.host, self.port = self.server.server_address[:2]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)

    def _stop_server(self) -> None:
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()

    def request(
        self,
        method: str,
        path: str,
        headers: Optional[Dict[str, str]] = None,
    ) -> Tuple[int, Dict[str, str], bytes]:
        conn = http.client.HTTPConnection(self.host, self.port, timeout=5)
        try:
            conn.request(method, path, headers=headers or {})
            response = conn.getresponse()
            body = response.read()
            response_headers = {name.lower(): value for name, value in response.getheaders()}
            return response.status, response_headers, body
        finally:
            conn.close()

    def test_index_is_served_as_html(self) -> None:
        status, headers, body = self.request("GET", "/")

        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("content-type", ""))
        self.assertIn(b"StreamKit", body)
        self.assertEqual(headers.get("cache-control"), "no-cache")

    def test_static_assets_have_sensible_content_types(self) -> None:
        cases = [
            ("/styles.css", "text/css"),
            ("/app.js", "javascript"),
            ("/favicon.svg", "image/svg+xml"),
            ("/alert-state-first-use.svg", "image/svg+xml"),
            ("/alert-state-no-results.svg", "image/svg+xml"),
            ("/alert-state-loading.svg", "image/svg+xml"),
            ("/alert-state-recoverable-error.svg", "image/svg+xml"),
        ]
        for path, expected_type in cases:
            with self.subTest(path=path):
                status, headers, body = self.request("GET", path)
                self.assertEqual(status, 200)
                self.assertIn(expected_type, headers.get("content-type", ""))
                self.assertTrue(body)

    def test_missing_path_returns_404(self) -> None:
        status, _headers, _body = self.request("GET", "/no-such-file.html")

        self.assertEqual(status, 404)

    def test_encoded_parent_segments_do_not_escape_web_directory(self) -> None:
        # server.py lives one directory above streamkit/web/; none of these
        # spellings of ".." may reach it.
        for path in (
            "/%2e%2e/server.py",
            "/%2e%2e%2fserver.py",
            "/..%2fserver.py",
            "/%2e%2e/%2e%2e/pyproject.toml",
        ):
            with self.subTest(path=path):
                status, _headers, body = self.request("GET", path)
                self.assertEqual(status, 404)
                self.assertNotIn(b"DashboardHandler", body)
                self.assertNotIn(b"[project]", body)

    def test_head_request_returns_headers_without_body(self) -> None:
        status, headers, body = self.request("HEAD", "/")

        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("content-type", ""))
        self.assertEqual(body, b"")

    def test_unsupported_method_returns_501(self) -> None:
        status, _headers, _body = self.request("PATCH", "/")

        self.assertEqual(status, 501)

    def test_shutdown_without_action_header_is_rejected(self) -> None:
        status, headers, body = self.request("POST", "/api/shutdown")

        self.assertEqual(status, 403)
        self.assertIn("application/json", headers.get("content-type", ""))
        payload = json.loads(body.decode("utf-8"))
        self.assertIn("X-Streamkit-Action", payload["error"])

        # The rejected request must not have stopped the server.
        status, _headers, _body = self.request("GET", "/")
        self.assertEqual(status, 200)

    def test_shutdown_with_wrong_action_header_is_rejected(self) -> None:
        status, _headers, _body = self.request(
            "POST",
            "/api/shutdown",
            headers={"X-Streamkit-Action": "not-shutdown"},
        )

        self.assertEqual(status, 403)

        status, _headers, _body = self.request("GET", "/")
        self.assertEqual(status, 200)


if __name__ == "__main__":
    unittest.main()
