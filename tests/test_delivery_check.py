import json
import os
import unittest
from unittest import mock

from tests import REPO_ROOT  # noqa: F401
from tests.helpers import FIXED_NOW, MockServer, temp_dir, write_text
from artifact_gate.checks.delivery import run_delivery_check

COMMIT_SHA = "bc62307131014adbc6b3790bb6756c0d8f851591"
OTHER_SHA = "c" * 40
REPO = "o/r"


def _github_routes():
    commit_ok = {
        "sha": COMMIT_SHA,
        "commit": {
            "message": "주간 카드 2026-12-27 발행\n\n본문",
            "committer": {"date": "2026-12-26T20:36:26Z"},
            "author": {"date": "2026-12-26T20:36:26Z"},
        },
        "files": [{"filename": "cards/weekly-card-20261227.png"}, {"filename": "index.html"}],
    }
    commit_other = {
        "sha": OTHER_SHA,
        "commit": {
            "message": "docs: README 정리",
            "committer": {"date": "2026-12-27T10:00:00Z"},
            "author": {"date": "2026-12-27T10:00:00Z"},
        },
        "files": [{"filename": "README.md"}],
    }
    commit_list = [commit_other, commit_ok]
    runs_ok = {
        "total_count": 2,
        "workflow_runs": [
            {"id": 99, "name": "pages build and deployment", "status": "completed", "conclusion": "success", "head_sha": COMMIT_SHA,
             "html_url": "https://github.com/o/r/actions/runs/99", "created_at": "2026-12-26T20:36:29Z"},
            {"id": 100, "name": "ci", "status": "completed", "conclusion": "success", "head_sha": COMMIT_SHA},
        ],
    }
    runs_ok_other = {
        "workflow_runs": [
            {"id": 102, "name": "pages build and deployment", "status": "completed", "conclusion": "success", "head_sha": OTHER_SHA,
             "html_url": "https://github.com/o/r/actions/runs/102", "created_at": "2026-12-27T10:00:03Z"}
        ]
    }
    runs_failed = {
        "workflow_runs": [
            {"id": 101, "name": "pages build and deployment", "status": "completed", "conclusion": "failure", "head_sha": COMMIT_SHA}
        ]
    }
    return {
        f"/repos/{REPO}/commits": (200, {"Content-Type": "application/json"}, json.dumps(commit_list)),
        f"/repos/{REPO}/commits?per_page=1&sha=main&path=index.html": (
            200, {"Content-Type": "application/json"}, json.dumps([commit_ok])
        ),
        f"/repos/{REPO}/commits?per_page=1&sha=main&path=cards/weekly-card-20261227.png": (
            200, {"Content-Type": "application/json"}, json.dumps([commit_ok])
        ),
        f"/repos/{REPO}/commits?per_page=1&sha=main": (
            200, {"Content-Type": "application/json"}, json.dumps([commit_other])
        ),
        f"/repos/{REPO}/commits?per_page=100&sha=main": (
            200, {"Content-Type": "application/json"}, json.dumps(commit_list)
        ),
        f"/repos/{REPO}/commits/{OTHER_SHA}": (
            200, {"Content-Type": "application/json"}, json.dumps(commit_other)
        ),
        f"/repos/{REPO}/commits/{COMMIT_SHA}": (200, {"Content-Type": "application/json"}, json.dumps(commit_ok)),
        f"/repos/{REPO}/commits/{'a' * 40}": (
            200,
            {"Content-Type": "application/json"},
            json.dumps(dict(commit_ok, sha="a" * 40)),
        ),
        f"/repos/denied/repo/commits/{COMMIT_SHA}": (
            403,
            {"Content-Type": "application/json"},
            json.dumps({"message": "Resource not accessible"}),
        ),
        f"/repos/{REPO}/commits/deadbeefdeadbeef": (
            404,
            {"Content-Type": "application/json"},
            json.dumps({"message": "No commit found for SHA"}),
        ),
        f"/repos/{REPO}/compare/main...{COMMIT_SHA}": (200, {"Content-Type": "application/json"}, json.dumps({"status": "identical"})),
        f"/repos/{REPO}/compare/main...{OTHER_SHA}": (200, {"Content-Type": "application/json"}, json.dumps({"status": "identical"})),
        f"/repos/{REPO}/compare/main...{'a' * 40}": (200, {"Content-Type": "application/json"}, json.dumps({"status": "ahead"})),
        f"/repos/{REPO}/pulls/7": (
            200,
            {"Content-Type": "application/json"},
            json.dumps({"number": 7, "state": "closed", "merged": True, "merged_at": "2026-12-27T01:00:00Z", "title": "카드 발행"}),
        ),
        f"/repos/{REPO}/pulls/8": (
            200,
            {"Content-Type": "application/json"},
            json.dumps({"number": 8, "state": "open", "merged": False, "merged_at": None, "title": "미머지 PR"}),
        ),
        f"/repos/{REPO}/pulls/7/files": (
            200,
            {"Content-Type": "application/json"},
            json.dumps([{"filename": "cards/weekly-card-20261227.png"}]),
        ),
        f"/repos/{REPO}/actions/runs": (200, {"Content-Type": "application/json"}, json.dumps(runs_ok)),
        f"/repos/{REPO}/actions/runs?per_page=100&branch=main": (200, {"Content-Type": "application/json"}, json.dumps(runs_ok)),
        f"/repos/{REPO}/actions/runs?per_page=100&head_sha={OTHER_SHA}&branch=main": (200, {"Content-Type": "application/json"}, json.dumps(runs_ok_other)),
        f"/repos/{REPO}/actions/runs-failed": (200, {"Content-Type": "application/json"}, json.dumps(runs_failed)),
        "/forbidden": (403, {"Content-Type": "application/json"}, json.dumps({"message": "Resource not accessible"})),
    }


class TestDeliveryCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.routes = _github_routes()
        cls.routes.update(
            {
                "/delivered.json": (
                    200,
                    {"Content-Type": "application/json"},
                    json.dumps({"delivered": True, "date": "2026-12-27", "count": 2}),
                ),
                "/not-found": (404, {"Content-Type": "text/html"}, "<html><title>404 Not Found</title></html>"),
                "/empty": (200, {"Content-Type": "text/plain"}, ""),
                "/text": (200, {"Content-Type": "text/plain"}, "2026-12-27 발행 완료 hello"),
            }
        )
        cls.server = MockServer(cls.routes).__enter__()
        cls.base = cls.server.base_url
        cls.env = mock.patch.dict(
            os.environ,
            {
                "ARTIFACT_GATE_GITHUB_API_BASE": cls.base,
                "ARTIFACT_GATE_NO_GH_CLI": "1",
                "ARTIFACT_GATE_GITHUB_TOKEN": "",
                "GITHUB_TOKEN": "",
            },
            clear=False,
        )
        cls.env.start()

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        cls.server.__exit__(None, None, None)

    def _run(self, evidence, **kw):
        cfg = {"mode": kw.get("mode", "all"), "on_missing": kw.get("on_missing", "FAIL"), "evidence": evidence}
        with temp_dir() as root:
            for name, text in kw.get("files", {}).items():
                write_text(root / name, text)
            return run_delivery_check(cfg, root, ".", FIXED_NOW)

    def test_remote_url_pass_and_fail(self):
        res = self._run(
            [
                {"type": "remote_url", "url": f"{self.base}/text", "min_bytes": 5, "must_contain": "발행 완료"},
            ]
        )
        self.assertEqual(res.status, "PASS")
        for evidence, needle in [
            ({"type": "remote_url", "url": f"{self.base}/not-found"}, "HTTP 404"),
            ({"type": "remote_url", "url": f"{self.base}/empty"}, "최소 1B"),
            ({"type": "remote_url", "url": f"{self.base}/text", "must_contain": "없는문구"}, "필수 문구 없음"),
        ]:
            with self.subTest(evidence=evidence):
                r = self._run([evidence])
                self.assertEqual(r.status, "FAIL")
                problems = r.details["evidence"][0]["problems"]
                self.assertTrue(any(needle in p for p in problems), problems)

    def test_log_file_pass_and_fail(self):
        files = {"run.log": "2026-12-27 21:30 delivered to pages (ok)"}
        res = self._run(
            [{"type": "log_file", "path": "run.log", "must_contain": "delivered", "regex": r"2026-12-27 \d\d:\d\d"}],
            files=files,
        )
        self.assertEqual(res.status, "PASS")
        for ev, files_extra, needle in [
            ({"type": "log_file", "path": "missing.log"}, {}, "로그 파일 없음"),
            ({"type": "log_file", "path": "empty.log"}, {"empty.log": ""}, "0바이트"),
            ({"type": "log_file", "path": "run.log", "must_contain": "nope"}, files, "필수 문구 없음"),
            ({"type": "log_file", "path": "run.log", "regex": "^Zzz$"}, files, "regex와 일치"),
        ]:
            r = self._run([ev], files=files_extra)
            self.assertEqual(r.status, "FAIL")
            self.assertTrue(any(needle in p for p in r.details["evidence"][0]["problems"]), r.details["evidence"][0]["problems"])

    def test_manifest_pass_and_fail(self):
        files = {"manifest.json": json.dumps({"delivery": {"done": True, "count": 2}})}
        res = self._run(
            [{"type": "manifest", "path": "manifest.json", "pointer": "/delivery/done", "equals": True}],
            files=files,
        )
        self.assertEqual(res.status, "PASS")
        for ev, needle in [
            ({"type": "manifest", "path": "manifest.json", "pointer": "/delivery/count", "equals": 3}, "값 불일치"),
            ({"type": "manifest", "path": "manifest.json", "pointer": "/missing"}, "포인터"),
            ({"type": "manifest", "path": "nope.json"}, "매니페스트 파일 없음"),
            ({"type": "manifest", "path": "manifest.json", "pointer": "/delivery/count", "equals": True}, "값 불일치"),
        ]:
            r = self._run([ev], files=files)
            self.assertEqual(r.status, "FAIL")
            self.assertTrue(any(needle in p for p in r.details["evidence"][0]["problems"]), r.details["evidence"][0]["problems"])

    def test_commit_evidence_pass_and_fail(self):
        good = {"type": "commit", "repo": REPO, "sha": COMMIT_SHA, "branch": "main", "path": "index.html", "message_contains": "주간 카드"}
        res = self._run([good])
        self.assertEqual(res.status, "PASS")
        ev = res.details["evidence"][0]
        self.assertEqual(ev["detail"]["compare_status"], "identical")
        self.assertIn("주간 카드", ev["summary"])
        for bad, needle in [
            ({"type": "commit", "repo": REPO, "sha": COMMIT_SHA, "path": "not-in-commit.txt"}, "커밋에 파일 없음"),
            ({"type": "commit", "repo": REPO, "sha": COMMIT_SHA, "message_contains": "없는 메시지"}, "커밋 메시지에"),
            ({"type": "commit", "repo": REPO, "sha": "a" * 40, "branch": "main"}, "포함되지 않음"),
            ({"type": "commit", "repo": REPO, "sha": "deadbeefdeadbeef"}, "HTTP 404"),
        ]:
            r = self._run([bad])
            self.assertEqual(r.status, "FAIL", needle)
            self.assertTrue(any(needle in p for p in r.details["evidence"][0]["problems"]), r.details["evidence"][0]["problems"])

    def test_pr_evidence(self):
        merged = {"type": "pr", "repo": REPO, "number": 7, "path": "cards/weekly-card-20261227.png"}
        self.assertEqual(self._run([merged]).status, "PASS")
        unmerged = {"type": "pr", "repo": REPO, "number": 8}
        r = self._run([unmerged])
        self.assertEqual(r.status, "FAIL")
        self.assertTrue(any("미머지" in p for p in r.details["evidence"][0]["problems"]))
        r2 = self._run([dict(unmerged, require_merged=False)])
        self.assertEqual(r2.status, "PASS")
        missing_path = {"type": "pr", "repo": REPO, "number": 7, "path": "not/there.md"}
        r3 = self._run([missing_path])
        self.assertEqual(r3.status, "FAIL")
        self.assertTrue(any("PR에 파일 없음" in p for p in r3.details["evidence"][0]["problems"]))

    def test_workflow_run_evidence(self):
        good = {"type": "workflow_run", "repo": REPO, "workflow": "pages build and deployment", "sha": COMMIT_SHA}
        res = self._run([good])
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.details["evidence"][0]["detail"]["run_id"], 99)
        bad_name = {"type": "workflow_run", "repo": REPO, "workflow": "없는 워크플로", "sha": COMMIT_SHA}
        self.assertEqual(self._run([bad_name]).status, "FAIL")
        bad_conclusion = {"type": "workflow_run", "repo": REPO, "workflow": "pages build and deployment", "sha": COMMIT_SHA, "conclusion": "failure"}
        self.assertEqual(self._run([bad_conclusion]).status, "FAIL")

    def test_mode_any_and_on_missing_warn(self):
        evidence = [
            {"type": "remote_url", "url": f"{self.base}/text"},
            {"type": "remote_url", "url": f"{self.base}/not-found"},
        ]
        self.assertEqual(self._run(evidence, mode="all").status, "FAIL")
        self.assertEqual(self._run(evidence, mode="any").status, "PASS")
        warn = self._run([{"type": "remote_url", "url": f"{self.base}/not-found"}], on_missing="WARN")
        self.assertEqual(warn.status, "WARN")
        self.assertIn("경고", warn.message)

    def test_github_403_without_fallback_is_failure(self):
        r = self._run([{"type": "remote_url", "url": f"{self.base}/forbidden"}])
        self.assertEqual(r.status, "FAIL")
        self.assertTrue(any("HTTP 403" in p for p in r.details["evidence"][0]["problems"]))
        commit = self._run([{"type": "commit", "repo": "denied/repo", "sha": COMMIT_SHA}])
        self.assertEqual(commit.status, "FAIL")
        self.assertTrue(any("HTTP 403" in p for p in commit.details["evidence"][0]["problems"]))

    def test_commit_latest_by_branch_and_path_resolves_commit(self):
        ev = {"type": "commit", "repo": REPO, "branch": "main", "path": "index.html"}
        res = self._run([ev])
        self.assertEqual(res.status, "PASS", res.details["evidence"])
        d = res.details["evidence"][0]["detail"]
        self.assertEqual(d["sha"], COMMIT_SHA)
        self.assertEqual(d["resolved"], "latest")
        self.assertEqual(d["resolved_path"], "index.html")
        resolved = res.details["resolved"][0]
        self.assertEqual(resolved["resolved_commit"], COMMIT_SHA)
        self.assertEqual(resolved["resolved_path"], "index.html")
        self.assertEqual(resolved["resolved_from"], "latest")
        # sha를 생략해도 branch가 있으면 최신 커밋 자동 조회로 통과한다.
        ev2 = {"type": "commit", "repo": REPO, "branch": "main"}
        res2 = self._run([ev2])
        self.assertEqual(res2.status, "PASS")
        self.assertEqual(res2.details["evidence"][0]["detail"]["sha"], OTHER_SHA)

    def test_commit_latest_with_glob_path_scans_commits_for_match(self):
        ev = {"type": "commit", "repo": REPO, "branch": "main", "path": "cards/weekly-card-*.png"}
        res = self._run([ev])
        self.assertEqual(res.status, "PASS", res.details["evidence"])
        d = res.details["evidence"][0]["detail"]
        self.assertEqual(d["sha"], COMMIT_SHA)
        self.assertEqual(d["resolved_path"], "cards/weekly-card-20261227.png")
        self.assertEqual(d["scanned_commits"], 2)
        self.assertEqual(res.details["resolved"][0]["resolved_path"], "cards/weekly-card-20261227.png")
        self.assertEqual(res.details["resolved"][0]["resolved_commit"], COMMIT_SHA)

    def test_commit_latest_glob_no_match_fails(self):
        ev = {"type": "commit", "repo": REPO, "branch": "main", "path": "docs/*.md"}
        res = self._run([ev])
        self.assertEqual(res.status, "FAIL")
        problems = res.details["evidence"][0]["problems"]
        self.assertTrue(any("일치하는 커밋 없음" in p for p in problems), problems)

    def test_commit_sha_head_token_resolves_latest(self):
        ev = {"type": "commit", "repo": REPO, "branch": "main", "sha": "HEAD", "path": "index.html"}
        res = self._run([ev])
        self.assertEqual(res.status, "PASS", res.details["evidence"])
        self.assertEqual(res.details["evidence"][0]["detail"]["sha"], COMMIT_SHA)
        res_latest = self._run([{"type": "commit", "repo": REPO, "branch": "main", "sha": "latest"}])
        self.assertEqual(res_latest.status, "PASS")
        self.assertEqual(res_latest.details["evidence"][0]["detail"]["sha"], OTHER_SHA)

    def test_workflow_run_branch_and_head_token(self):
        ev = {"type": "workflow_run", "repo": REPO, "workflow": "pages build and deployment", "branch": "main"}
        res = self._run([ev])
        self.assertEqual(res.status, "PASS", res.details["evidence"])
        self.assertEqual(res.details["evidence"][0]["detail"]["run_id"], 99)
        resolved = res.details["resolved"][0]
        self.assertEqual(resolved["resolved_commit"], COMMIT_SHA)
        self.assertEqual(resolved["resolved_from"], "branch")
        self.assertEqual(resolved["branch"], "main")
        ev_head = dict(ev, sha="HEAD")
        res2 = self._run([ev_head])
        self.assertEqual(res2.status, "PASS", res2.details["evidence"])
        self.assertEqual(res2.details["evidence"][0]["detail"]["run_id"], 102)
        self.assertEqual(res2.details["resolved"][0]["resolved_commit"], OTHER_SHA)
        self.assertEqual(res2.details["resolved"][0]["resolved_from"], "latest")

    def test_remote_url_network_error_is_reported_not_exception(self):
        import socket

        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        r = self._run([{"type": "remote_url", "url": f"http://127.0.0.1:{port}/x"}])
        self.assertEqual(r.status, "FAIL")
        ev = r.details["evidence"][0]
        self.assertEqual(ev["type"], "remote_url")
        self.assertTrue(any("요청 실패" in p for p in ev["problems"]), ev["problems"])
        self.assertFalse(any("예외" in p for p in ev["problems"]), ev["problems"])


if __name__ == "__main__":
    unittest.main()
