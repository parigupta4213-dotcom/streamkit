"""Tests for the standard-library MediaMTX v3 client and CLI."""

import base64
import http.server
import io
import json
import os
import threading
import time
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from streamkit import cli
from streamkit.mediamtx import MediaMTXClient, MediaMTXError


class _MockMediaMTXHandler(http.server.BaseHTTPRequestHandler):
    routes = {}
    auth_headers = []
    delay_s = 0.0

    def do_GET(self):
        if self.delay_s > 0:
            time.sleep(self.delay_s)
        self.auth_headers.append(self.headers.get("Authorization"))
        parsed = urlsplit(self.path)
        query = parse_qs(parsed.query)
        page = int(query.get("page", ["0"])[0])
        key = (parsed.path, page)
        if key not in self.routes and (parsed.path, None) in self.routes:
            key = (parsed.path, None)
        if key not in self.routes:
            self.send_response(404)
            self.end_headers()
            return
        status, body = self.routes[key]
        raw = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, format, *args):
        pass


class MediaMTXTests(unittest.TestCase):
    def setUp(self):
        class Handler(_MockMediaMTXHandler):
            routes = {}
            auth_headers = []
            delay_s = 0.0

        self.handler = Handler
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_paths_srt_rtmp_pagination_and_unknown_fields(self):
        self.handler.routes = {
            ("/prefix/v3/paths/list", 0): (
                200,
                {
                    "pageCount": 2,
                    "items": [
                        {
                            "name": "main",
                            "ready": True,
                            "bytesReceived": 1000,
                            "bytesSent": 500,
                            "readerCount": 1,
                            "source": {"type": "srtConn"},
                            "futureField": {"nested": True},
                        }
                    ],
                },
            ),
            ("/prefix/v3/paths/list", 1): (
                200,
                {
                    "pageCount": 2,
                    "items": [{"name": "backup", "ready": False, "bytesReceived": 0, "bytesSent": 0}],
                },
            ),
            ("/prefix/v3/srtconns/list", None): (
                200,
                {
                    "pageCount": 1,
                    "items": [
                        {
                            "id": "srt-1",
                            "path": "main",
                            "state": "publish",
                            "remoteAddr": "198.51.100.10:9000",
                            "packetsReceived": 100,
                            "packetsReceivedUnique": 99,
                            "packetsReceivedLoss": 1,
                            "extraUnknown": 123,
                        }
                    ],
                },
            ),
            ("/prefix/v3/rtmpconns/list", None): (
                200,
                {
                    "pageCount": 1,
                    "items": [
                        {
                            "id": "rtmp-1",
                            "path": "backup",
                            "state": "publish",
                            "remoteAddr": "127.0.0.1:51234",
                            "bytesReceived": 4096,
                            "bytesSent": 0,
                        }
                    ],
                },
            ),
        }

        client = MediaMTXClient(f"{self.base_url}/prefix")
        paths = client.list_paths()
        self.assertEqual([p.name for p in paths], ["main", "backup"])
        self.assertEqual(paths[0].source_type, "srtConn")

        single_page = client.list_paths(page=1, items_per_page=1)
        self.assertEqual([p.name for p in single_page], ["backup"])

        srt = client.list_srt_conns()
        self.assertEqual(len(srt), 1)
        self.assertEqual(srt[0].remote_addr, "198.51.100.10:9000")

        rtmp = client.list_rtmp_conns()
        self.assertEqual(len(rtmp), 1)
        self.assertEqual(rtmp[0].bytes_received, 4096)

    def test_auth_from_env_and_never_leaked_in_errors(self):
        self.handler.routes = {("/v3/paths/list", None): (401, {"error": "unauthorized"})}
        secret_user = "ops-user-secret"
        secret_pass = "super-secret-password-999"
        with mock.patch.dict(os.environ, {"MEDIAMTX_API_USER": secret_user, "MEDIAMTX_API_PASSWORD": secret_pass}):
            client = MediaMTXClient(self.base_url)
            self.assertNotIn(secret_pass, repr(client))
            with self.assertRaises(MediaMTXError) as ctx:
                client.list_paths()
            self.assertIn("401", str(ctx.exception))
            self.assertNotIn(secret_user, str(ctx.exception))
            self.assertNotIn(secret_pass, str(ctx.exception))

        expected = "Basic " + base64.b64encode(f"{secret_user}:{secret_pass}".encode("utf-8")).decode("ascii")
        self.assertEqual(self.handler.auth_headers, [expected])

    def test_errors_invalid_json_timeout_unreachable_and_bad_url(self):
        with self.assertRaises(MediaMTXError):
            MediaMTXClient("ftp://127.0.0.1:9997")
        with self.assertRaises(MediaMTXError):
            MediaMTXClient("http://user:pass@127.0.0.1:9997")

        self.handler.routes = {("/v3/paths/list", None): (200, b"{not-json")}
        with self.assertRaises(MediaMTXError):
            MediaMTXClient(self.base_url).list_paths()

        self.handler.delay_s = 0.4
        self.handler.routes = {("/v3/paths/list", None): (200, {"items": []})}
        with self.assertRaises(MediaMTXError):
            MediaMTXClient(self.base_url, timeout=0.05).list_paths()

        self.server.shutdown()
        with self.assertRaises(MediaMTXError):
            MediaMTXClient(self.base_url, timeout=0.5).list_paths()

    def test_cli_json_human_and_error_exit_codes(self):
        self.handler.routes = {
            ("/v3/paths/list", None): (
                200,
                {"pageCount": 1, "items": [{"name": "main", "ready": True, "bytesReceived": 2048, "bytesSent": 512}]},
            )
        }
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            code = cli.main(["mediamtx", "--url", self.base_url, "--json", "paths"])
        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["target"], "paths")
        self.assertEqual(data["items"][0]["name"], "main")

        out_text = io.StringIO()
        with mock.patch("sys.stdout", out_text):
            code = cli.main(["mediamtx", "--url", self.base_url, "paths"])
        self.assertEqual(code, 0)
        self.assertIn("main\tready", out_text.getvalue())

        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            code = cli.main(["mediamtx", "--url", "not-a-url", "paths"])
        self.assertEqual(code, 2)
        self.assertIn("error:", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())


if __name__ == "__main__":
    unittest.main()
