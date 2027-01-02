"""Run tiny deterministic examples through the scale runner's real decision path."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import check_scale
from tools import scale_report as scale


def example():
    return dict(
        events=100,
        views={"large_portfolio": scale.view([900], [1]), "activity": scale.view([20], [100, 150])},
        writes=scale.distribution([50]),
        search=scale.distribution([5]),
    )


class ScaleReport(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.folder / "limits.yaml"

    def test_budgets(self):
        self.path.write_text("version: 1\nlimits: {write_ms: 10.5, refresh_ms: 100}")
        self.assertEqual(scale.budgets(self.path), {"write_ms": 10.5, "refresh_ms": 100})
        for bad in [
            "",
            "[]",
            "version: true\nlimits: {}",
            "version: 1\nlimits: []",
            "version: 1\nlimits: {}\nother: 1",
            "x" * 16385,
            *(
                "version: 1\nlimits: {" + v + "}"
                for v in [
                    "oops: 1",
                    "peak_mib: false",
                    "search_ms: -1",
                    "initial_ms: 0",
                    "peak_mib: .inf",
                    "refresh_ms: .nan",
                    "write_ms: 1, write_ms: 2",
                ]
            ),
        ]:
            self.path.write_text(bad)
            with self.subTest(value=bad[:50]), self.assertRaises(ValueError):
                scale.budgets(self.path)

    def test_invalid_scalar_reports_configuration_failure(self):
        for raw in ["!!bool 1", "!!int ''", "!!timestamp abc", "!!float ''"]:
            self.path.write_text("version: 1\nlimits: {write_ms: " + raw + "}")
            with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as result:
                check_scale.main(["--budgets", str(self.path)])
            self.assertEqual(result.exception.code, 2)
            self.assertIn("Invalid scale budgets", err.getvalue())

    def test_rss(self):
        for system, raw, expected in [
            ("darwin", 1048576, 1),
            ("linux", 1024, 1),
            ("linux", 0, None),
            ("win32", 1024, None),
        ]:
            resource = SimpleNamespace(
                RUSAGE_SELF=0, getrusage=lambda _pid, value=raw: SimpleNamespace(ru_maxrss=value)
            )
            with patch.object(sys, "platform", system), patch.dict(sys.modules, resource=resource):
                self.assertEqual(scale.peak_mib(), expected)

    def test_samples(self):
        self.assertEqual(scale.distribution(range(1, 21))["p95_ms"], 19)
        self.assertEqual(scale.distribution(range(1, 51))["p95_ms"], 48)
        for invalid in ([], [-1], [float("nan")], [float("inf")]):
            with self.assertRaises(ValueError):
                scale.distribution(invalid)

    def test_boundaries(self):
        with patch.object(scale, "peak_mib", return_value=10):
            report = scale.evaluate(example(), {})
            self.assertTrue(report["passed"])
            self.assertEqual(report["slowest_view"], "activity")
            self.assertEqual(report["checks"]["write_ms"]["status"], "review")
            self.assertEqual(report["checks"]["search_ms"]["status"], "within target")
            self.assertEqual(report["checks"]["peak_mib"]["status"], "observed")
            limits = dict(write_ms=50, refresh_ms=150, initial_ms=900, search_ms=5, peak_mib=10)
            self.assertTrue(scale.evaluate(example(), limits)["passed"])
            for key, value in limits.items():
                exceeded = scale.evaluate(example(), {key: value - 0.01})
                self.assertFalse(exceeded["passed"])
                self.assertEqual(exceeded["checks"][key]["status"], "exceeded")

    def test_formats(self):
        with (
            patch.object(check_scale, "exercise", return_value=example()),
            patch.object(check_scale, "server_journal"),
            patch.object(scale, "peak_mib", return_value=None),
        ):
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(check_scale.main(["--format", "json"]), 0)
            data = json.loads(out.getvalue())
            self.assertEqual(data["schema"], "dailies.scale.v1")
            self.assertEqual(data["checks"]["peak_mib"]["status"], "unavailable")
            self.path.write_text("version: 1\nlimits: {peak_mib: 1}")
            for fmt in ("text", "markdown"):
                with redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(check_scale.main(["--format", fmt, "--budgets", str(self.path)]), 1)
                if fmt == "markdown":
                    self.assertIn("Cold samples", out.getvalue())
                    self.assertIn("| `activity` | 1 | 20.00 | 2 |", out.getvalue())
                self.assertIn("missing", out.getvalue())
                self.assertIn("Peak process RSS", out.getvalue())
            self.path.unlink()
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as err:
                check_scale.main(["--budgets", str(self.path)])
            self.assertEqual(err.exception.code, 2)

    def test_no_optimized_false_pass(self):
        result = subprocess.run(
            [sys.executable, "-O", "-B", "check_scale.py"], capture_output=True, text=True, timeout=30
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("requires Python assertions", result.stderr)


class TeamServerLimits(unittest.TestCase):
    def setUp(self):
        try:
            from tools import server_scale
        except ModuleNotFoundError as missing:
            self.skipTest(f"needs the server parts: {missing.name}")
        self.judge = server_scale.refused
        self.fine = dict(bytes=800, save_median_ms=3.7, own_p95_ms=2.2, read_p95_ms=4, save_p95_ms=4.3)

    def test_a_slow_disk_is_refused_only_when_strict(self):
        slow = self.fine | dict(save_p95_ms=17.1)
        self.assertEqual(self.judge(slow, strict=False), [])
        self.assertEqual(self.judge(slow, strict=True), ["save_p95_ms is 17.10, limit 5"])

    def test_what_the_code_controls_is_always_refused(self):
        for name, value in (
            ("own_p95_ms", 3.5),
            ("save_median_ms", 5),
            ("bytes", 1024),
            ("read_p95_ms", 50),
        ):
            with self.subTest(name):
                (wrong,) = self.judge(self.fine | {name: value}, strict=False)
                self.assertIn(name, wrong)
