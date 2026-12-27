import os
import unittest
from pathlib import Path
from unittest import mock

from tests import REPO_ROOT
from tests.helpers import (
    FIXED_NOW,
    MockServer,
    make_full_config,
    prepare_passing_root,
    temp_dir,
    write_config_json,
    write_text,
)
from artifact_gate.cli import main as cli_main
from artifact_gate.extensions import EXTENSION_STATUSES, normalize_plugin_result, run_extensions
from artifact_gate.runner import run_gate


class TestExtensions(unittest.TestCase):
    def test_unimplemented_plugin_is_skipped_and_does_not_affect_status(self):
        with temp_dir() as root:
            prepare_passing_root(root)
            with MockServer({"/ok": (200, {"Content-Type": "text/html"}, "<html><body>hello</body></html>")}) as srv:
                cfg = make_full_config(srv.base_url, extensions={"rubric_score": {"enabled": True, "params": {"track": "B"}}})
                receipt = run_gate(cfg, root, ".", FIXED_NOW)
            self.assertEqual(receipt["status"], "PASS")
            ext = receipt["extensions"]["rubric_score"]
            self.assertEqual(ext["status"], "SKIPPED")
            self.assertEqual(ext["details"]["reason"], "not_implemented")
            self.assertIsNone(ext["plugin_version"])

    def test_disabled_plugin_is_skipped(self):
        ext = run_extensions({"extensions": {"screenshot_diff": {"enabled": False}}}, Path("."), FIXED_NOW, registry={})
        self.assertEqual(ext["screenshot_diff"]["status"], "SKIPPED")
        self.assertEqual(ext["screenshot_diff"]["details"]["reason"], "disabled")

    def test_registered_plugin_runs_and_records_result(self):
        seen = {}

        def my_plugin(ctx):
            seen["name"] = ctx.name
            seen["params"] = ctx.params
            seen["root"] = ctx.root
            return {"status": "PASS", "message": "플러그인 통과", "details": {"score": 88}, "plugin_version": "0.1.0"}

        ext = run_extensions(
            {"extensions": {"rubric_score": {"enabled": True, "params": {"track": "B"}}}},
            Path("/tmp"),
            FIXED_NOW,
            registry={"rubric_score": my_plugin},
        )
        self.assertEqual(ext["rubric_score"]["status"], "PASS")
        self.assertEqual(ext["rubric_score"]["plugin_version"], "0.1.0")
        self.assertEqual(ext["rubric_score"]["details"], {"score": 88})
        self.assertEqual(seen, {"name": "rubric_score", "params": {"track": "B"}, "root": Path("/tmp")})

    def test_failing_or_crashing_plugin_never_breaks_v1_status(self):
        def failing(ctx):
            return {"status": "FAIL", "message": "플러그인 실패", "details": {}}

        def crashing(ctx):
            raise RuntimeError("boom")

        def invalid(ctx):
            return {"status": "OK", "message": "잘못된 상태"}

        with temp_dir() as root:
            prepare_passing_root(root)
            with MockServer({"/ok": (200, {"Content-Type": "text/html"}, "<html><body>hello</body></html>")}) as srv:
                cfg = make_full_config(
                    srv.base_url,
                    extensions={
                        "failing": {"enabled": True},
                        "crashing": {"enabled": True},
                        "invalid": {"enabled": True},
                    },
                )
                receipt = run_gate(
                    cfg, root, ".", FIXED_NOW, registry={"failing": failing, "crashing": crashing, "invalid": invalid}
                )
        self.assertEqual(receipt["status"], "PASS")
        self.assertEqual(receipt["extensions"]["failing"]["status"], "FAIL")
        self.assertEqual(receipt["extensions"]["crashing"]["status"], "FAIL")
        self.assertIn("boom", receipt["extensions"]["crashing"]["message"])
        self.assertEqual(receipt["extensions"]["invalid"]["status"], "FAIL")
        self.assertIn("실행 오류", receipt["extensions"]["invalid"]["message"])

    def test_normalize_plugin_result_validation(self):
        self.assertEqual(
            normalize_plugin_result({"status": "SKIPPED", "message": "x"})["details"],
            {},
        )
        for bad in ["not-dict", {"status": "DONE"}, {"status": "PASS", "message": 1}, {"status": "PASS", "details": []}]:
            with self.assertRaises(ValueError):
                normalize_plugin_result(bad)
        self.assertEqual(EXTENSION_STATUSES, ("PASS", "FAIL", "WARN", "SKIPPED"))

    def test_cli_plugin_module_loading(self):
        with temp_dir() as d:
            root = d / "root"
            root.mkdir()
            prepare_passing_root(root)
            plugin = write_text(
                d / "my_plugin.py",
                "def register(registry):\n"
                "    registry['screenshot_diff'] = lambda ctx: {\n"
                "        'status': 'PASS', 'message': '비교 완료', 'plugin_version': '9.9',\n"
                "        'details': {'changed': 3}, 'params_seen': ctx.params}\n",
            )
            with MockServer({"/ok": (200, {"Content-Type": "text/html"}, "<html><body>hello</body></html>")}) as srv:
                cfg = make_full_config(srv.base_url, extensions={"screenshot_diff": {"enabled": True, "params": {"a": 1}}})
                art = write_config_json(d, cfg)
                out = d / "receipt.json"
                rc = cli_main(
                    ["check", str(art), "--root", str(root), "--out", str(out), "--now", "2026-12-27T22:00:00+09:00",
                     "--plugin-module", str(plugin), "--quiet"]
                )
            self.assertEqual(rc, 0)
            import json

            receipt = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(receipt["extensions"]["screenshot_diff"]["status"], "PASS")
            self.assertEqual(receipt["extensions"]["screenshot_diff"]["plugin_version"], "9.9")

    def test_cli_plugin_module_errors_are_input_errors(self):
        with temp_dir() as d:
            root = d / "root"
            root.mkdir()
            prepare_passing_root(root)
            with MockServer({"/ok": (200, {"Content-Type": "text/html"}, "<html><body>hello</body></html>")}) as srv:
                art = write_config_json(d, make_full_config(srv.base_url))
                rc = cli_main(["check", str(art), "--root", str(root), "--out", str(d / "r.json"), "--plugin-module", str(d / "nope.py")])
                self.assertEqual(rc, 2)
                bad_plugin = write_text(d / "bad_plugin.py", "x = 1\n")
                rc2 = cli_main(["check", str(art), "--root", str(root), "--out", str(d / "r.json"), "--plugin-module", str(bad_plugin)])
                self.assertEqual(rc2, 2)


if __name__ == "__main__":
    unittest.main()
