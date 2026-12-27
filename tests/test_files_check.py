import hashlib
import unittest

from tests import REPO_ROOT  # noqa: F401
from tests.helpers import temp_dir, write_text
from artifact_gate.checks.files import run_files_check


class TestFilesCheck(unittest.TestCase):
    def test_pass_single_glob_contains_and_sha256(self):
        with temp_dir() as root:
            write_text(root / "index.html", "<html><body>hello</body></html>")
            for i in range(3):
                write_text(root / "cards" / f"card-2026120{i}.png", "x" * 50)
            digest = hashlib.sha256((root / "index.html").read_bytes()).hexdigest()
            cfg = {
                "items": [
                    {"path": "index.html", "min_bytes": 10, "must_contain": "</html>", "sha256": digest},
                    {"path": "cards/card-*.png", "glob": True, "min_count": 3, "min_bytes": 20},
                ]
            }
            res = run_files_check(cfg, root, ".")
            self.assertEqual(res.status, "PASS")
            self.assertEqual(res.details["passed"], 2)
            self.assertEqual(res.details["total"], 2)
            self.assertEqual(res.details["file_count"], 4)
            self.assertEqual(res.details["items"][1]["matched_count"], 3)
            self.assertIn("2/2 항목 통과", res.message)

    def test_zero_byte_file_fails(self):
        with temp_dir() as root:
            (root / "empty.txt").write_text("", encoding="utf-8")
            res = run_files_check({"items": [{"path": "empty.txt"}]}, root, ".")
            self.assertEqual(res.status, "FAIL")
            self.assertIn("0바이트 파일", res.details["items"][0]["problems"][0])

    def test_missing_file_and_directory_fail(self):
        with temp_dir() as root:
            (root / "subdir").mkdir()
            res = run_files_check({"items": [{"path": "nope.txt"}, {"path": "subdir"}]}, root, ".")
            self.assertEqual(res.status, "FAIL")
            self.assertEqual(res.details["items"][0]["problems"], ["파일 없음"])
            self.assertEqual(res.details["items"][1]["problems"], ["파일이 아님(디렉터리)"])

    def test_min_and_max_bytes(self):
        with temp_dir() as root:
            write_text(root / "small.txt", "abc")
            write_text(root / "big.txt", "a" * 1000)
            res = run_files_check(
                {"items": [{"path": "small.txt", "min_bytes": 10}, {"path": "big.txt", "max_bytes": 100}]},
                root,
                ".",
            )
            self.assertEqual(res.status, "FAIL")
            self.assertIn("< 최소 10B", res.details["items"][0]["problems"][0])
            self.assertIn("> 최대 100B", res.details["items"][1]["problems"][0])

    def test_must_contain_missing_and_sha_mismatch(self):
        with temp_dir() as root:
            write_text(root / "page.html", "<html>no closing tag")
            res = run_files_check(
                {
                    "items": [
                        {"path": "page.html", "must_contain": "</html>"},
                        {"path": "page.html", "sha256": "0" * 64},
                    ]
                },
                root,
                ".",
            )
            self.assertEqual(res.status, "FAIL")
            self.assertTrue(any("필수 문구 없음" in p for p in res.details["items"][0]["problems"]))
            self.assertTrue(any("sha256 불일치" in p for p in res.details["items"][1]["problems"]))

    def test_glob_no_match_and_min_count(self):
        with temp_dir() as root:
            write_text(root / "cards/a-1.png", "x" * 30)
            res = run_files_check({"items": [{"path": "cards/*.png", "glob": True, "min_count": 3}]}, root, ".")
            self.assertEqual(res.status, "FAIL")
            self.assertTrue(any("최소 3개" in p for p in res.details["items"][0]["problems"]))
            res2 = run_files_check({"items": [{"path": "none/*.png", "glob": True}]}, root, ".")
            self.assertEqual(res2.status, "FAIL")
            self.assertIn("패턴과 일치하는 파일 없음", res2.details["items"][0]["problems"][0])

    def test_glob_member_zero_byte_fails_parent_item(self):
        with temp_dir() as root:
            write_text(root / "cards/a-1.png", "x" * 30)
            (root / "cards" / "a-2.png").write_text("", encoding="utf-8")
            res = run_files_check({"items": [{"path": "cards/*.png", "glob": True}]}, root, ".")
            self.assertEqual(res.status, "FAIL")
            self.assertTrue(any("cards/a-2.png: 0바이트 파일" in p for p in res.details["items"][0]["problems"]))

    def test_message_on_failure_names_item(self):
        with temp_dir() as root:
            res = run_files_check({"items": [{"path": "missing.png"}]}, root, ".")
            self.assertIn("0/1 항목 통과 · 실패: missing.png", res.message)

    def test_glob_pick_latest_checks_only_latest_and_records_path(self):
        with temp_dir() as root:
            write_text(root / "cards" / "weekly-card-20261220.png", "x" * 5)  # 오래된 작은 파일
            write_text(root / "cards" / "weekly-card-20261227.png", "x" * 60)
            cfg = {"items": [{"path": "cards/weekly-card-*.png", "glob": True, "pick": "latest", "min_bytes": 50}]}
            res = run_files_check(cfg, root, ".")
            self.assertEqual(res.status, "PASS", res.details["items"])
            item = res.details["items"][0]
            self.assertEqual(item["resolved_path"], "cards/weekly-card-20261227.png")
            self.assertEqual(item["pick"], "latest")
            self.assertEqual(item["by"], "name")
            self.assertEqual(item["matched_count"], 2)
            self.assertEqual(item["matched"], ["cards/weekly-card-20261227.png"])
            resolved = res.details["resolved"][0]
            self.assertEqual(resolved["source"], "files.items[0]")
            self.assertEqual(resolved["resolved_path"], "cards/weekly-card-20261227.png")
            self.assertEqual(resolved["pattern"], "cards/weekly-card-*.png")

            # 최신 파일이 너무 작으면 오래된 파일은 봐주지 않고 FAIL.
            write_text(root / "cards" / "weekly-card-20261228.png", "x" * 10)
            res2 = run_files_check(cfg, root, ".")
            self.assertEqual(res2.status, "FAIL")
            self.assertEqual(res2.details["items"][0]["resolved_path"], "cards/weekly-card-20261228.png")
            self.assertTrue(any("최소 50B" in p for p in res2.details["items"][0]["problems"]))

    def test_must_contain_template_value_from_runner(self):
        # run_gate가 자리표시자를 먼저 해석해 must_contain에 실제 최신 파일명을 넣는다.
        from artifact_gate.dynamic import resolve_dynamic

        with temp_dir() as root:
            write_text(root / "cards" / "weekly-card-20261227.png", "x" * 60)
            write_text(root / "index.html", "<html>cards/weekly-card-20261227.png</html>")
            cfg = {"items": [{"path": "index.html", "must_contain": ["</html>", "{{latest:cards/weekly-card-*.png}}"]}]}
            resolved, res_map = resolve_dynamic(cfg, root)
            res = run_files_check(resolved, root, ".")
            self.assertEqual(res.status, "PASS")
            self.assertEqual(res_map, {"{{latest:cards/weekly-card-*.png}}": "cards/weekly-card-20261227.png"})


if __name__ == "__main__":
    unittest.main()
