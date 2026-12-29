"""Alerts renderer regression fixtures and packaged asset consistency."""

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DashboardAlertsUiTests(unittest.TestCase):
    def test_dashboard_assets_match_design_kit(self):
        for kind in ("first-use", "no-results", "loading", "recoverable-error"):
            with self.subTest(kind=kind):
                original = ROOT / "assets" / "empty-states" / f"{kind}.svg"
                runtime = ROOT / "streamkit" / "web" / f"alert-state-{kind}.svg"
                self.assertEqual(original.read_text(encoding="utf-8"), runtime.read_text(encoding="utf-8"))

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for the dashboard UI fixture test")
    def test_alerts_renderer_and_retry_fixtures(self):
        result = subprocess.run(
            ["node", str(ROOT / "tests" / "test_alerts_ui.js")],
            cwd=ROOT, capture_output=True, text=True, timeout=20, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
