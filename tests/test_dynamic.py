import os
import shutil
import subprocess
import unittest
from datetime import timedelta

from tests import REPO_ROOT  # noqa: F401
from tests.helpers import FIXED_NOW, set_mtime, temp_dir, write_text
from artifact_gate.dynamic import (
    DynamicError,
    date_from_name,
    latest_match,
    parse_placeholder,
    render_dynamic,
    resolve_dynamic,
    validate_templates,
)


class TestLatestMatch(unittest.TestCase):
    def test_latest_by_name_is_natural_sort(self):
        with temp_dir() as root:
            for name in ("card-20261220.png", "card-20261227.png", "card-20261223.png"):
                write_text(root / "cards" / name, "x")
            self.assertEqual(latest_match(root, "cards/card-2026*.png").name, "card-20261227.png")

    def test_latest_natural_sort_prefers_double_digit(self):
        with temp_dir() as root:
            write_text(root / "cards" / "card-9.png", "x")
            write_text(root / "cards" / "card-10.png", "x")
            self.assertEqual(latest_match(root, "cards/card-*.png").name, "card-10.png")

    def test_latest_by_mtime(self):
        with temp_dir() as root:
            a = write_text(root / "cards" / "card-20261227.png", "x")
            b = write_text(root / "cards" / "card-20261220.png", "x")
            set_mtime(a, FIXED_NOW - timedelta(hours=10))
            set_mtime(b, FIXED_NOW - timedelta(hours=1))
            self.assertEqual(latest_match(root, "cards/card-*.png", "mtime").name, "card-20261220.png")

    def test_no_match_returns_none_and_ignores_dirs(self):
        with temp_dir() as root:
            (root / "cards").mkdir()
            write_text(root / "cards" / "note.txt", "x")
            self.assertIsNone(latest_match(root, "cards/*.png"))
            self.assertIsNotNone(latest_match(root, "cards/*.txt"))

    def test_invalid_by_raises(self):
        with temp_dir() as root:
            with self.assertRaises(DynamicError):
                latest_match(root, "*", "created_at")

    @unittest.skipUnless(shutil.which("git"), "git 없음")
    def test_latest_by_git_commit_time(self):
        with temp_dir() as root:
            env = dict(
                os.environ,
                GIT_AUTHOR_NAME="t",
                GIT_AUTHOR_EMAIL="t@e",
                GIT_COMMITTER_NAME="t",
                GIT_COMMITTER_EMAIL="t@e",
            )
            subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True, env=env)
            # 이름은 더 오래된 날짜지만, 나중에 커밋된 파일
            write_text(root / "cards" / "card-20261227.png", "x")
            subprocess.run(["git", "add", "."], cwd=root, check=True, env=env)
            env1 = dict(env, GIT_AUTHOR_DATE="2026-12-26T00:00:00+09:00", GIT_COMMITTER_DATE="2026-12-26T00:00:00+09:00")
            subprocess.run(["git", "commit", "-q", "-m", "old name"], cwd=root, check=True, env=env1)
            write_text(root / "cards" / "card-20261220.png", "x")
            subprocess.run(["git", "add", "."], cwd=root, check=True, env=env)
            env2 = dict(env, GIT_AUTHOR_DATE="2026-12-27T00:00:00+09:00", GIT_COMMITTER_DATE="2026-12-27T00:00:00+09:00")
            subprocess.run(["git", "commit", "-q", "-m", "newer commit"], cwd=root, check=True, env=env2)
            self.assertEqual(latest_match(root, "cards/card-*.png", "name").name, "card-20261227.png")
            self.assertEqual(latest_match(root, "cards/card-*.png", "git_commit_time").name, "card-20261220.png")


class TestPlaceholders(unittest.TestCase):
    def test_parse_placeholder(self):
        self.assertEqual(parse_placeholder("latest:cards/*.png"), ("latest", "cards/*.png", "name"))
        self.assertEqual(parse_placeholder("latest_date:context/records/2026-*.md|mtime"), ("latest_date", "context/records/2026-*.md", "mtime"))
        for bad in ("foo:cards/*.png", "latest:", "latest:cards/*.png|bogus", "latest"):
            with self.subTest(bad=bad), self.assertRaises(DynamicError):
                parse_placeholder(bad)

    def test_render_latest_and_latest_date(self):
        with temp_dir() as root:
            write_text(root / "cards" / "weekly-card-20261220.png", "x")
            write_text(root / "cards" / "weekly-card-20261227.png", "x")
            write_text(root / "records" / "2026-12-27-things.md", "x")
            self.assertEqual(
                render_dynamic("{{latest:cards/weekly-card-*.png}}", root),
                ("cards/weekly-card-20261227.png", {"{{latest:cards/weekly-card-*.png}}": "cards/weekly-card-20261227.png"}),
            )
            text, res = render_dynamic('"date": "{{latest_date:records/2026-*.md}}"', root)
            self.assertEqual(text, '"date": "2026-12-27"')
            self.assertEqual(res, {"{{latest_date:records/2026-*.md}}": "2026-12-27"})

    def test_render_no_match_raises_dynamic_error(self):
        with temp_dir() as root:
            with self.assertRaises(DynamicError) as ctx:
                render_dynamic("{{latest:cards/*.png}}", root)
            self.assertIn("패턴과 일치하는 파일 없음", str(ctx.exception))

    def test_latest_date_without_date_in_name_fails(self):
        with temp_dir() as root:
            write_text(root / "records" / "notes.md", "x")
            with self.assertRaises(DynamicError) as ctx:
                render_dynamic("{{latest_date:records/*.md}}", root)
            self.assertIn("날짜를 찾지 못함", str(ctx.exception))
        self.assertEqual(date_from_name("weekly-card-20261227.png"), "2026-12-27")
        self.assertIsNone(date_from_name("notes.md"))

    def test_resolve_dynamic_walks_nested_objects(self):
        with temp_dir() as root:
            write_text(root / "cards" / "weekly-card-20261227.png", "x")
            cfg = {
                "items": [
                    {"path": "index.html", "must_contain": ["</html>", "{{latest:cards/weekly-card-*.png}}"]},
                    {"path": 3, "flag": True},
                ],
                "top": "plain",
            }
            resolved, resolutions = resolve_dynamic(cfg, root)
            self.assertEqual(resolved["items"][0]["must_contain"], ["</html>", "cards/weekly-card-20261227.png"])
            self.assertEqual(resolved["items"][1], {"path": 3, "flag": True})
            self.assertEqual(resolutions, {"{{latest:cards/weekly-card-*.png}}": "cards/weekly-card-20261227.png"})
            self.assertEqual(cfg["items"][0]["must_contain"][1], "{{latest:cards/weekly-card-*.png}}")  # 원본 불변

    def test_validate_templates(self):
        self.assertEqual(validate_templates({"a": "x {{latest:cards/*.png}}", "b": ["{{latest_date:records/2026-*.md|mtime}}"]}), [])
        self.assertEqual(validate_templates({"a": "{{ user.name }}", "b": "{{ }}"}), [])  # Vue/JS 템플릿은 건드리지 않음
        errs = validate_templates({"a": "{{bogus:cards/*.png}}"})
        self.assertTrue(any("알 수 없는 동적 자리표시자" in e for e in errs), errs)
        errs2 = validate_templates({"a": "{{latest:cards/*.png|nope}}"})
        self.assertTrue(any("최신 기준" in e for e in errs2), errs2)
        errs3 = validate_templates({"a": "{{latest:cards/*.png"})
        self.assertTrue(any("형식" in e for e in errs3), errs3)


if __name__ == "__main__":
    unittest.main()
