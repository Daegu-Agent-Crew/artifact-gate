import json
import os
import subprocess
import sys
import unittest

from tests import REPO_ROOT
from tests import schema_lite
from tests.helpers import (
    FIXED_NOW,
    MockServer,
    make_full_config,
    prepare_passing_root,
    temp_dir,
    write_config_json,
    write_text,
)

RECEIPT_SCHEMA = schema_lite.load_schema(REPO_ROOT / "schemas" / "receipt.schema.json")


def _env():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["ARTIFACT_GATE_NO_GH_CLI"] = "1"
    return env


def _run_cli(args, cwd=None):
    return subprocess.run(
        [sys.executable, "-m", "artifact_gate", *args],
        cwd=cwd,
        env=_env(),
        capture_output=True,
        text=True,
        timeout=60,
    )


class TestCli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.routes = {"/ok": (200, {"Content-Type": "text/html"}, "<html><body>hello</body></html>")}
        cls.server = MockServer(cls.routes).__enter__()
        cls.base = cls.server.base_url

    @classmethod
    def tearDownClass(cls):
        cls.server.__exit__(None, None, None)

    def _make_case(self, d):
        root = d / "root"
        root.mkdir()
        prepare_passing_root(root)
        art = write_config_json(d, make_full_config(self.base))
        return root, art

    def test_pass_exit_0_and_outputs(self):
        with temp_dir() as d:
            root, art = self._make_case(d)
            out = d / "out" / "receipt.json"
            md = d / "out" / "summary.md"
            proc = _run_cli(
                ["check", str(art), "--root", str(root), "--out", str(out), "--summary-md", str(md), "--now", "2026-12-27T22:00:00+09:00"]
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("[PASS]", proc.stdout)
            self.assertIn("판정: PASS", proc.stdout)
            self.assertTrue(out.exists())
            self.assertTrue(md.exists())
            receipt = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(receipt["status"], "PASS")
            self.assertEqual(schema_lite.validate(receipt, RECEIPT_SCHEMA), [])
            self.assertIn("receipt.json", proc.stdout)
            self.assertIn("영수증", proc.stdout)

    def test_fail_exit_1(self):
        with temp_dir() as d:
            root, art = self._make_case(d)
            (root / "hello.txt").unlink()
            out = d / "receipt.json"
            proc = _run_cli(["check", str(art), "--root", str(root), "--out", str(out), "--now", "2026-12-27T22:00:00+09:00"])
            self.assertEqual(proc.returncode, 1)
            receipt = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(receipt["status"], "FAIL")
            self.assertEqual(receipt["checks"]["files"]["status"], "FAIL")
            self.assertIn("[FAIL]", proc.stdout)
            self.assertEqual(schema_lite.validate(receipt, RECEIPT_SCHEMA), [])

    def test_warn_exit_0(self):
        with temp_dir() as d:
            root = d / "root"
            root.mkdir()
            prepare_passing_root(root)
            art = write_config_json(d, make_full_config(self.base, delivery_on_missing="WARN"))
            (root / "delivered.log").unlink()
            out = d / "receipt.json"
            proc = _run_cli(["check", str(art), "--root", str(root), "--out", str(out), "--now", "2026-12-27T22:00:00+09:00"])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            receipt = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(receipt["status"], "WARN")
            self.assertEqual(receipt["checks"]["delivery"]["status"], "WARN")
            self.assertIn("[WARN]", proc.stdout)
            self.assertEqual(schema_lite.validate(receipt, RECEIPT_SCHEMA), [])

    def test_default_out_is_receipt_json_in_cwd(self):
        with temp_dir() as d:
            root, art = self._make_case(d)
            proc = _run_cli(["check", str(art), "--root", str(root), "--quiet", "--now", "2026-12-27T22:00:00+09:00"], cwd=d)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, "")
            self.assertTrue((d / "receipt.json").exists())

    def test_input_errors_exit_2(self):
        with temp_dir() as d:
            root, art = self._make_case(d)
            base_args = ["check", str(art), "--root", str(root), "--out", str(d / "r.json"), "--now", "2026-12-27T22:00:00+09:00"]

            p = _run_cli(["check", str(d / "missing.yaml"), "--out", str(d / "r.json")])
            self.assertEqual(p.returncode, 2)
            self.assertIn("입력 오류", p.stderr)

            bad_yaml = write_text(d / "bad.yaml", "name: [broken\n")
            p2 = _run_cli(["check", str(bad_yaml), "--out", str(d / "r.json")])
            self.assertEqual(p2.returncode, 2)

            bad_cfg = make_full_config(self.base)
            del bad_cfg["checks"]["delivery"]
            bad_art = write_config_json(d, bad_cfg, "bad.json")
            p3 = _run_cli(["check", str(bad_art), "--root", str(root), "--out", str(d / "r.json")])
            self.assertEqual(p3.returncode, 2)
            self.assertIn("delivery", p3.stderr)

            p4 = _run_cli(["check", str(art), "--root", str(d / "no-such-dir"), "--out", str(d / "r.json")])
            self.assertEqual(p4.returncode, 2)

            p5 = _run_cli(["check", str(art), "--root", str(root), "--out", str(d / "r.json"), "--now", "not-a-date"])
            self.assertEqual(p5.returncode, 2)

            p6 = _run_cli(["check"])
            self.assertEqual(p6.returncode, 2)

            p7 = _run_cli(["check", str(art), "--root", str(root), "--out", str(d / "r.json"), "--plugin-module", str(d / "nope.py")])
            self.assertEqual(p7.returncode, 2)

            # 정상 인자로는 성공(위 오류들이 전역 상태를 오염시키지 않음)
            p8 = _run_cli(base_args)
            self.assertEqual(p8.returncode, 0, p8.stderr)

    def test_version_flag(self):
        proc = _run_cli(["--version"])
        self.assertEqual(proc.returncode, 0)
        self.assertIn("artifact-gate 1.1.0", proc.stdout)

    def test_receipt_generated_at_uses_now_flag_and_fixed_fields(self):
        with temp_dir() as d:
            root, art = self._make_case(d)
            out = d / "receipt.json"
            proc = _run_cli(["check", str(art), "--root", str(root), "--out", str(out), "--now", "2026-12-27T22:00:00+09:00", "--quiet"])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            receipt = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(receipt["generated_at"], "2026-12-27T22:00:00+09:00")
            self.assertEqual(receipt["schema_version"], "1.0")
            self.assertEqual(receipt["summary"]["total"], 4)
            self.assertEqual(sum(receipt["summary"][k] for k in ("passed", "warned", "failed")), 4)
            self.assertEqual(receipt["extensions"], {})


if __name__ == "__main__":
    unittest.main()
