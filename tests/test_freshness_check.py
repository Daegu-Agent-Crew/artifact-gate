import json
import shutil
import subprocess
import unittest
from datetime import datetime, timedelta

from tests import REPO_ROOT  # noqa: F401
from tests.helpers import FIXED_NOW, KST, MockServer, set_mtime, temp_dir, write_text
from artifact_gate.checks.freshness import run_freshness_check


class TestFreshnessCheck(unittest.TestCase):
    def test_filename_date_pass_and_fail(self):
        with temp_dir() as root:
            write_text(root / "card-20261227.png", "x")
            write_text(root / "card-20261220.png", "x")
            cfg = {
                "max_age_hours": 26,
                "sources": [{"type": "filename_date", "path": "card-20261227.png", "timezone": "+09:00"}],
            }
            res = run_freshness_check(cfg, root, ".", FIXED_NOW)
            self.assertEqual(res.status, "PASS")
            self.assertEqual(res.details["sources"][0]["timestamp"], "2026-12-27T00:00:00+09:00")
            self.assertAlmostEqual(res.details["sources"][0]["age_hours"], 22.0, places=2)

            stale = {
                "max_age_hours": 26,
                "sources": [{"type": "filename_date", "path": "card-20261220.png", "timezone": "+09:00"}],
            }
            res2 = run_freshness_check(stale, root, ".", FIXED_NOW)
            self.assertEqual(res2.status, "FAIL")
            self.assertIn("신선도 초과", res2.details["sources"][0]["problems"][0])

            missing = {"max_age_hours": 26, "sources": [{"type": "filename_date", "path": "nope-20261227.png"}]}
            res3 = run_freshness_check(missing, root, ".", FIXED_NOW)
            self.assertEqual(res3.status, "FAIL")
            self.assertEqual(res3.details["sources"][0]["problems"], ["파일 없음"])

    def test_filename_date_without_date_fails(self):
        with temp_dir() as root:
            write_text(root / "nodate.png", "x")
            cfg = {"max_age_hours": 26, "sources": [{"type": "filename_date", "path": "nodate.png"}]}
            res = run_freshness_check(cfg, root, ".", FIXED_NOW)
            self.assertEqual(res.status, "FAIL")
            self.assertIn("찾지 못함", res.details["sources"][0]["problems"][0])

    def test_file_mtime_pass_and_fail(self):
        with temp_dir() as root:
            fresh = write_text(root / "fresh.json", "{}")
            stale = write_text(root / "stale.json", "{}")
            set_mtime(fresh, FIXED_NOW - timedelta(hours=2))
            set_mtime(stale, FIXED_NOW - timedelta(hours=30))
            cfg = {"max_age_hours": 24, "sources": [{"type": "file_mtime", "path": "fresh.json"}]}
            self.assertEqual(run_freshness_check(cfg, root, ".", FIXED_NOW).status, "PASS")
            cfg_stale = {"max_age_hours": 24, "sources": [{"type": "file_mtime", "path": "stale.json"}]}
            res = run_freshness_check(cfg_stale, root, ".", FIXED_NOW)
            self.assertEqual(res.status, "FAIL")
            self.assertIn("30.0h > 24h", res.details["sources"][0]["problems"][0])

    def test_json_timestamp_local_and_pointer_errors(self):
        with temp_dir() as root:
            write_text(root / "archive-data.json", json.dumps({"updatedAt": "2026-12-27T12:50:18+00:00"}))
            cfg = {
                "max_age_hours": 2,
                "sources": [{"type": "json_timestamp", "path": "archive-data.json", "pointer": "/updatedAt"}],
            }
            res = run_freshness_check(cfg, root, ".", FIXED_NOW)
            self.assertEqual(res.status, "PASS")
            self.assertAlmostEqual(res.details["sources"][0]["age_hours"], 0.16, places=1)
            bad_pointer = {
                "max_age_hours": 2,
                "sources": [{"type": "json_timestamp", "path": "archive-data.json", "pointer": "/missing"}],
            }
            res2 = run_freshness_check(bad_pointer, root, ".", FIXED_NOW)
            self.assertEqual(res2.status, "FAIL")
            self.assertIn("포인터", res2.details["sources"][0]["problems"][0])

    def test_json_timestamp_url(self):
        body = json.dumps({"updatedAt": "2026-12-27T12:50:18.629710+00:00", "days": []})
        with MockServer({"/archive-data.json": (200, {"Content-Type": "application/json"}, body)}) as srv, temp_dir() as root:
            cfg = {
                "max_age_hours": 26,
                "sources": [{"type": "json_timestamp", "url": f"{srv.base_url}/archive-data.json", "pointer": "/updatedAt"}],
            }
            res = run_freshness_check(cfg, root, ".", FIXED_NOW)
            self.assertEqual(res.status, "PASS")
            self.assertIn("#/updatedAt", res.details["sources"][0]["target"])

    def test_text_date_and_no_match(self):
        with temp_dir() as root:
            write_text(root / "brief.md", "# 브리핑\n발행시각: 2026-12-27T21:49+09:00\n본문")
            cfg = {
                "max_age_hours": 26,
                "sources": [{"type": "text_date", "path": "brief.md", "regex": "^발행시각:\\s*(\\S+)$"}],
            }
            res = run_freshness_check(cfg, root, ".", FIXED_NOW)
            self.assertEqual(res.status, "PASS")
            self.assertEqual(res.details["sources"][0]["timestamp"], "2026-12-27T21:49:00+09:00")
            nomatch = {
                "max_age_hours": 26,
                "sources": [{"type": "text_date", "path": "brief.md", "regex": "^없는필드:\\s*(\\S+)$"}],
            }
            res2 = run_freshness_check(nomatch, root, ".", FIXED_NOW)
            self.assertEqual(res2.status, "FAIL")
            self.assertIn("일치하는 날짜 없음", res2.details["sources"][0]["problems"][0])

    def test_future_timestamp_fails(self):
        with temp_dir() as root:
            write_text(root / "future-20261228.md", "x")
            cfg = {
                "max_age_hours": 26,
                "sources": [{"type": "filename_date", "path": "future-20261228.md", "timezone": "+09:00"}],
            }
            res = run_freshness_check(cfg, root, ".", FIXED_NOW)
            self.assertEqual(res.status, "FAIL")
            self.assertIn("미래 시각", res.details["sources"][0]["problems"][0])

    def test_mode_all_vs_newest(self):
        with temp_dir() as root:
            write_text(root / "fresh-20261227.txt", "x")
            write_text(root / "stale-20261220.txt", "x")
            sources = [
                {"type": "filename_date", "path": "fresh-20261227.txt", "timezone": "+09:00"},
                {"type": "filename_date", "path": "stale-20261220.txt", "timezone": "+09:00"},
            ]
            res_all = run_freshness_check({"max_age_hours": 26, "mode": "all", "sources": sources}, root, ".", FIXED_NOW)
            self.assertEqual(res_all.status, "FAIL")
            self.assertEqual(res_all.details["failed"], 1)
            res_newest = run_freshness_check({"max_age_hours": 26, "mode": "newest", "sources": sources}, root, ".", FIXED_NOW)
            self.assertEqual(res_newest.status, "PASS")

    @unittest.skipUnless(shutil.which("git"), "git 없음")
    def test_git_commit_time(self):
        with temp_dir() as root:
            env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e"}
            import os

            run_env = dict(os.environ, **env)
            subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True, env=run_env)
            write_text(root / "card-20261227.png", "x")
            subprocess.run(["git", "add", "."], cwd=root, check=True, env=run_env)
            run_env["GIT_AUTHOR_DATE"] = "2026-12-27T05:36:26+09:00"
            run_env["GIT_COMMITTER_DATE"] = "2026-12-27T05:36:26+09:00"
            subprocess.run(["git", "commit", "-q", "-m", "card"], cwd=root, check=True, env=run_env)

            cfg = {"max_age_hours": 24, "sources": [{"type": "git_commit_time", "path": "card-20261227.png"}]}
            res = run_freshness_check(cfg, root, ".", FIXED_NOW)
            self.assertEqual(res.status, "PASS")
            self.assertEqual(res.details["sources"][0]["timestamp"], "2026-12-27T05:36:26+09:00")
            self.assertAlmostEqual(res.details["sources"][0]["age_hours"], 16.39, places=1)

            cfg_strict = {"max_age_hours": 1, "sources": [{"type": "git_commit_time", "path": "card-20261227.png"}]}
            self.assertEqual(run_freshness_check(cfg_strict, root, ".", FIXED_NOW).status, "FAIL")

    def test_not_a_git_repo_reports_failure_without_crash(self):
        with temp_dir() as root:
            cfg = {"max_age_hours": 24, "sources": [{"type": "git_commit_time", "path": "x"}]}
            res = run_freshness_check(cfg, root, ".", FIXED_NOW)
            self.assertEqual(res.status, "FAIL")
            self.assertTrue(res.details["sources"][0]["problems"])

    def test_glob_latest_filename_date_and_text_date(self):
        with temp_dir() as root:
            write_text(root / "cards" / "weekly-card-20261220.png", "x")
            write_text(root / "cards" / "weekly-card-20261227.png", "x")
            write_text(root / "briefings" / "2026-12-20.md", "발행시각: 2026-12-20T21:49+09:00\n")
            write_text(root / "briefings" / "2026-12-27.md", "발행시각: 2026-12-27T21:49+09:00\n")
            write_text(root / "briefings" / "2026-12-27-audit.md", "발행시각: 2026-12-27T09:00+09:00\n")
            cfg = {
                "max_age_hours": 48,
                "sources": [
                    {"type": "filename_date", "path": "cards/weekly-card-*.png", "glob": True, "pick": "latest", "timezone": "+09:00"},
                    {"type": "text_date", "path": "briefings/????-??-??.md", "glob": True, "pick": "latest", "regex": "^발행시각:\\s*(\\S+)$"},
                ],
            }
            res = run_freshness_check(cfg, root, ".", FIXED_NOW)
            self.assertEqual(res.status, "PASS", res.details["sources"])
            src0 = res.details["sources"][0]
            self.assertEqual(src0["resolved_path"], "cards/weekly-card-20261227.png")
            self.assertEqual(src0["pattern"], "cards/weekly-card-*.png")
            self.assertEqual(src0["timestamp"], "2026-12-27T00:00:00+09:00")
            # briefings의 2026-12-27-audit.md가 아니라 날짜 파일(2026-12-27.md)이 선택돼야 한다.
            src1 = res.details["sources"][1]
            self.assertEqual(src1["resolved_path"], "briefings/2026-12-27.md")
            self.assertEqual(src1["timestamp"], "2026-12-27T21:49:00+09:00")
            self.assertTrue(res.details["resolved"])
            self.assertEqual(res.details["resolved"][0]["resolved_path"], "cards/weekly-card-20261227.png")

    def test_glob_latest_stale_fails_and_no_match_fails(self):
        with temp_dir() as root:
            write_text(root / "cards" / "weekly-card-20261201.png", "x")
            write_text(root / "cards" / "weekly-card-20261202.png", "x")
            cfg = {
                "max_age_hours": 24,
                "sources": [{"type": "filename_date", "path": "cards/weekly-card-*.png", "glob": True, "timezone": "+09:00"}],
            }
            res = run_freshness_check(cfg, root, ".", FIXED_NOW)
            self.assertEqual(res.status, "FAIL")
            self.assertEqual(res.details["sources"][0]["resolved_path"], "cards/weekly-card-20261202.png")
            self.assertIn("신선도 초과", res.details["sources"][0]["problems"][0])
            none_cfg = {"max_age_hours": 24, "sources": [{"type": "filename_date", "path": "cards/none-*.png", "glob": True}]}
            res2 = run_freshness_check(none_cfg, root, ".", FIXED_NOW)
            self.assertEqual(res2.status, "FAIL")
            self.assertIn("패턴과 일치하는 파일 없음", res2.details["sources"][0]["problems"][0])

    def test_glob_latest_by_mtime(self):
        with temp_dir() as root:
            old = write_text(root / "notes" / "2026-12-27.md", "x")
            new = write_text(root / "notes" / "2026-12-20.md", "x")
            set_mtime(old, FIXED_NOW - timedelta(hours=30))
            set_mtime(new, FIXED_NOW - timedelta(hours=1))
            cfg = {
                "max_age_hours": 24,
                "sources": [{"type": "file_mtime", "path": "notes/*.md", "glob": True, "by": "mtime"}],
            }
            res = run_freshness_check(cfg, root, ".", FIXED_NOW)
            self.assertEqual(res.status, "PASS")
            self.assertEqual(res.details["sources"][0]["resolved_path"], "notes/2026-12-20.md")

    @unittest.skipUnless(shutil.which("git"), "git 없음")
    def test_git_commit_time_glob_latest_records_resolved_commit(self):
        import os

        with temp_dir() as root:
            env = dict(
                os.environ,
                GIT_AUTHOR_NAME="t",
                GIT_AUTHOR_EMAIL="t@e",
                GIT_COMMITTER_NAME="t",
                GIT_COMMITTER_EMAIL="t@e",
                GIT_AUTHOR_DATE="2026-12-27T05:36:26+09:00",
                GIT_COMMITTER_DATE="2026-12-27T05:36:26+09:00",
            )
            subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True, env=env)
            write_text(root / "cards" / "weekly-card-20261220.png", "x")
            write_text(root / "cards" / "weekly-card-20261227.png", "x")
            subprocess.run(["git", "add", "."], cwd=root, check=True, env=env)
            subprocess.run(["git", "commit", "-q", "-m", "card"], cwd=root, check=True, env=env)
            cfg = {
                "max_age_hours": 24,
                "sources": [{"type": "git_commit_time", "path": "cards/weekly-card-*.png", "glob": True}],
            }
            res = run_freshness_check(cfg, root, ".", FIXED_NOW)
            self.assertEqual(res.status, "PASS", res.details["sources"])
            src = res.details["sources"][0]
            self.assertEqual(src["resolved_path"], "cards/weekly-card-20261227.png")
            self.assertEqual(len(src["resolved_commit"]), 40)
            self.assertEqual(res.details["resolved"][0]["resolved_commit"], src["resolved_commit"])

    def test_github_commit_time_uses_api_and_records_sha(self):
        import os
        from unittest import mock

        commit = {
            "sha": "b02f2071234567890abcdef1234567890abcdef1",
            "commit": {"committer": {"date": "2026-12-26T23:13:39Z"}, "author": {"date": "2026-12-26T23:13:39Z"}},
        }
        routes = {
            "/repos/o/r/commits": (200, {"Content-Type": "application/json"}, json.dumps([commit])),
        }
        with MockServer(routes) as srv, temp_dir() as root:
            env = mock.patch.dict(
                os.environ,
                {
                    "ARTIFACT_GATE_GITHUB_API_BASE": srv.base_url,
                    "ARTIFACT_GATE_NO_GH_CLI": "1",
                    "ARTIFACT_GATE_GITHUB_TOKEN": "",
                    "GITHUB_TOKEN": "",
                },
                clear=False,
            )
            with env:
                write_text(root / "context" / "records" / "2026-12-26-old.md", "x")
                write_text(root / "context" / "records" / "2026-12-27-new.md", "x")
                cfg = {
                    "max_age_hours": 26,
                    "sources": [
                        {
                            "type": "github_commit_time",
                            "repo": "o/r",
                            "branch": "main",
                            "path": "context/records/2026-*.md",
                            "glob": True,
                            "pick": "latest",
                        }
                    ],
                }
                res = run_freshness_check(cfg, root, ".", FIXED_NOW)
                self.assertEqual(res.status, "PASS", res.details["sources"])
                src = res.details["sources"][0]
                self.assertEqual(src["resolved_path"], "context/records/2026-12-27-new.md")
                self.assertEqual(src["resolved_commit"], commit["sha"])
                self.assertAlmostEqual(src["age_hours"], 13.77, places=1)
                self.assertEqual(srv.requests[0], "/repos/o/r/commits?per_page=1&sha=main&path=context/records/2026-12-27-new.md")
                self.assertEqual(res.details["resolved"][0]["resolved_commit"], commit["sha"])

                # 오래된 커밋이면 26h 신선도 초과로 FAIL한다.
                old = dict(commit, commit={"committer": {"date": "2026-12-24T00:00:00Z"}})
                srv.routes["/repos/o/r/commits"] = (200, {"Content-Type": "application/json"}, json.dumps([old]))
                res_old = run_freshness_check(cfg, root, ".", FIXED_NOW)
                self.assertEqual(res_old.status, "FAIL")
                self.assertIn("신선도 초과", res_old.details["sources"][0]["problems"][0])

    def test_github_commit_time_api_error_is_failure(self):
        import os
        from unittest import mock

        routes = {
            "/repos/o/r/commits": (404, {"Content-Type": "application/json"}, json.dumps({"message": "Not Found"})),
        }
        with MockServer(routes) as srv, temp_dir() as root:
            env = mock.patch.dict(
                os.environ,
                {
                    "ARTIFACT_GATE_GITHUB_API_BASE": srv.base_url,
                    "ARTIFACT_GATE_NO_GH_CLI": "1",
                    "ARTIFACT_GATE_GITHUB_TOKEN": "",
                    "GITHUB_TOKEN": "",
                },
                clear=False,
            )
            with env:
                cfg = {"max_age_hours": 26, "sources": [{"type": "github_commit_time", "repo": "o/r", "path": "x.md"}]}
                res = run_freshness_check(cfg, root, ".", FIXED_NOW)
                self.assertEqual(res.status, "FAIL")
                self.assertIn("커밋 조회 HTTP 404", res.details["sources"][0]["problems"][0])


if __name__ == "__main__":
    unittest.main()
