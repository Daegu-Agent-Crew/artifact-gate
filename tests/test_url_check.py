import unittest

from tests import REPO_ROOT  # noqa: F401
from tests.helpers import MockServer
from artifact_gate.checks.url import detect_soft_error, run_url_check

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100


def _ok_routes():
    return {
        "/ok": (
            200,
            {"Content-Type": "text/html; charset=utf-8"},
            "<!doctype html><html><head><title>정상 페이지</title></head><body><h1>hello</h1></body></html>",
        ),
        "/png": (200, {"Content-Type": "image/png"}, PNG_BYTES),
        "/json-ok": (200, {"Content-Type": "application/json"}, '{"updatedAt": "2026-12-27T12:50:18+00:00"}'),
        "/not-found": (
            404,
            {"Content-Type": "text/html; charset=utf-8"},
            "<html><head><title>404: File not found</title></head><body>Not Found</body></html>",
        ),
        "/soft-title": (
            200,
            {"Content-Type": "text/html; charset=utf-8"},
            "<html><head><title>404 Not Found</title></head><body>Sorry</body></html>",
        ),
        "/soft-korean": (200, {"Content-Type": "text/html; charset=utf-8"}, "<html><body>페이지를 찾을 수 없음</body></html>"),
        "/soft-page-not-found": (200, {"Content-Type": "text/html; charset=utf-8"}, "<html><body>Page not found</body></html>"),
        "/soft-404-text": (200, {"Content-Type": "text/html; charset=utf-8"}, "<html><body>404</body></html>"),
        "/soft-empty": (200, {"Content-Type": "text/html; charset=utf-8"}, ""),
        "/soft-blank": (200, {"Content-Type": "text/html; charset=utf-8"}, "   \n  "),
        "/soft-json": (200, {"Content-Type": "application/json"}, '{"error": "Not Found"}'),
        "/long-article": (
            200,
            {"Content-Type": "text/html; charset=utf-8"},
            "<html><head><title>HTTP 상태 코드 안내</title></head><body><article>"
            + ("본문 내용입니다. " * 260)
            + " HTTP 404 Not Found 는 문서가 없다는 뜻입니다.</article></body></html>",
        ),
        "/number-1404": (200, {"Content-Type": "text/html; charset=utf-8"}, "<html><body>주문번호 1404 처리 완료, 4040원</body></html>"),
        "/normal-korean": (200, {"Content-Type": "text/html; charset=utf-8"}, "<html><body>오늘은 기록이 없음, 내일 다시 확인하세요.</body></html>"),
        "/spa-shell": (
            200,
            {"Content-Type": "text/html; charset=utf-8"},
            '<!doctype html><html><head><title>앱</title></head><body><div id="app"></div><script src="app.js"></script></body></html>',
        ),
        "/svg-with-phrase": (
            200,
            {"Content-Type": "image/svg+xml"},
            '<svg xmlns="http://www.w3.org/2000/svg"><text>찾을 수 없음</text></svg>',
        ),
        "/slow": (200, {"Content-Type": "text/plain"}, "late", 1.0),
        "/empty-json": (200, {"Content-Type": "application/json"}, ""),
    }


class TestUrlCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = MockServer(_ok_routes()).__enter__()
        cls.base = cls.server.base_url

    @classmethod
    def tearDownClass(cls):
        cls.server.__exit__(None, None, None)

    def _run(self, urls, **kw):
        return run_url_check({"timeout_seconds": kw.get("timeout", 5), "urls": urls})

    def test_pass_html_png_json(self):
        res = self._run(
            [
                {
                    "url": f"{self.base}/ok",
                    "expect_status": 200,
                    "min_bytes": 10,
                    "content_type": "text/html",
                    "must_contain": ["hello", "</html>"],
                },
                {"url": f"{self.base}/png", "min_bytes": 50, "content_type": "image/png"},
                {"url": f"{self.base}/json-ok", "min_bytes": 10, "content_type": "application/json"},
            ]
        )
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.details["passed"], 3)
        self.assertEqual(res.details["results"][0]["http_status"], 200)
        self.assertEqual(res.details["results"][1]["bytes"], len(PNG_BYTES))

    def test_real_404_fails(self):
        res = self._run([{"url": f"{self.base}/not-found"}])
        self.assertEqual(res.status, "FAIL")
        first = res.details["results"][0]
        self.assertEqual(first["http_status"], 404)
        self.assertTrue(any("HTTP 404 (기대 200)" in p for p in first["problems"]))

    def test_soft_404_variants_fail(self):
        cases = [
            ("/soft-title", "소프트 에러 제목"),
            ("/soft-korean", "찾을 수 없음"),
            ("/soft-page-not-found", "not found"),
            ("/soft-404-text", "404"),
            ("/soft-blank", "빈 본문"),
            ("/soft-json", "not found"),
        ]
        for path, needle in cases:
            with self.subTest(path=path):
                res = self._run([{"url": f"{self.base}{path}"}])
                self.assertEqual(res.status, "FAIL", path)
                problems = res.details["results"][0]["problems"]
                self.assertTrue(any(needle.lower() in p.lower() for p in problems), problems)

    def test_empty_body_fails(self):
        res = self._run([{"url": f"{self.base}/soft-empty"}])
        self.assertEqual(res.status, "FAIL")
        problems = res.details["results"][0]["problems"]
        self.assertTrue(any("빈 본문" in p for p in problems), problems)

    def test_false_positive_guards(self):
        # 긴 기사, 숫자 일부, 일반 한국어 페이지, SPA 셸, 이미지 SVG는 소프트 404로 잡지 않는다.
        cases = ["/long-article", "/number-1404", "/normal-korean", "/spa-shell", "/svg-with-phrase"]
        for path in cases:
            with self.subTest(path=path):
                res = self._run([{"url": f"{self.base}{path}"}])
                self.assertEqual(res.status, "PASS", res.details["results"][0]["problems"])

    def test_soft_error_check_can_be_disabled(self):
        res = self._run([{"url": f"{self.base}/soft-korean", "soft_error_check": False}])
        self.assertEqual(res.status, "PASS")

    def test_must_contain_and_must_not_contain(self):
        res = self._run(
            [
                {"url": f"{self.base}/ok", "must_contain": "없는문구"},
                {"url": f"{self.base}/ok", "must_not_contain": ["hello"]},
            ]
        )
        self.assertEqual(res.status, "FAIL")
        self.assertTrue(any("필수 문구 없음" in p for p in res.details["results"][0]["problems"]))
        self.assertTrue(any("금지 문구 발견" in p for p in res.details["results"][1]["problems"]))

    def test_content_type_and_min_bytes_mismatch(self):
        res = self._run([{"url": f"{self.base}/ok", "content_type": "image/png", "min_bytes": 99999}])
        self.assertEqual(res.status, "FAIL")
        problems = res.details["results"][0]["problems"]
        self.assertTrue(any("Content-Type" in p for p in problems))
        self.assertTrue(any("최소 99999B" in p for p in problems))

    def test_timeout_is_handled_as_failure(self):
        res = self._run([{"url": f"{self.base}/slow"}], timeout=0.2)
        self.assertEqual(res.status, "FAIL")
        first = res.details["results"][0]
        self.assertIsNone(first["http_status"])
        self.assertTrue(any("시간 초과" in p for p in first["problems"]), first["problems"])

    def test_network_error_is_handled_as_failure(self):
        # 닫혀 있는 포트(바인딩 직후 닫은 소켓)로 요청 → 연결 거부
        import socket

        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        res = self._run([{"url": f"http://127.0.0.1:{port}/x"}], timeout=1)
        self.assertEqual(res.status, "FAIL")
        self.assertIsNone(res.details["results"][0]["http_status"])
        self.assertTrue(res.details["results"][0]["problems"])

    def test_detect_soft_error_direct(self):
        self.assertIsNone(detect_soft_error("<!doctype html><html><body>정상</body></html>", "text/html"))
        self.assertIsNotNone(detect_soft_error("<html><title>404</title></html>", "text/html"))
        self.assertIsNone(detect_soft_error("404", "image/png"))
        self.assertIsNotNone(detect_soft_error("", "text/html"))

    def test_retry_on_status_waits_for_fresh_deploy(self):
        # 배포가 끝나기 전에 첫 요청이 404를 받았을 때, 재시도로 200을 받으면 통과한다.
        state = {"calls": 0}

        def route(_path):
            state["calls"] += 1
            if state["calls"] == 1:
                return (404, {"Content-Type": "text/html"}, "<html><title>404 Not Found</title></html>")
            return (200, {"Content-Type": "image/png"}, PNG_BYTES)

        with MockServer({"/cards/new.png": route}) as srv:
            res = run_url_check(
                {
                    "timeout_seconds": 5,
                    "retries": 2,
                    "retry_delay_seconds": 0.01,
                    "retry_on_status": [404],
                    "urls": [{"url": f"{srv.base_url}/cards/new.png", "min_bytes": 50, "content_type": "image/png"}],
                }
            )
            self.assertEqual(res.status, "PASS", res.details["results"])
            self.assertEqual(res.details["results"][0]["attempts"], 2)
            self.assertEqual(res.details["retry_on_status"], [404])
            self.assertEqual(res.details["retry_delay_seconds"], 0.01)

    def test_without_retry_on_status_404_fails_immediately(self):
        state = {"calls": 0}

        def route(_path):
            state["calls"] += 1
            if state["calls"] == 1:
                return (404, {"Content-Type": "text/html"}, "<html><title>404 Not Found</title></html>")
            return (200, {"Content-Type": "image/png"}, PNG_BYTES)

        with MockServer({"/cards/new.png": route}) as srv:
            res = run_url_check(
                {
                    "timeout_seconds": 5,
                    "retries": 2,
                    "retry_delay_seconds": 0.01,
                    "urls": [{"url": f"{srv.base_url}/cards/new.png"}],
                }
            )
            self.assertEqual(res.status, "FAIL")
            self.assertEqual(state["calls"], 1)

    def test_retry_on_mismatch_waits_for_new_page_content(self):
        state = {"calls": 0}

        def route(_path):
            state["calls"] += 1
            if state["calls"] == 1:
                return (200, {"Content-Type": "text/html"}, "<html>old card</html>")
            return (200, {"Content-Type": "text/html"}, "<html>new card cards/weekly-card-20261228.png</html>")

        with MockServer({"/": route}) as srv:
            res = run_url_check(
                {
                    "timeout_seconds": 5,
                    "retries": 2,
                    "retry_delay_seconds": 0.01,
                    "retry_on_mismatch": True,
                    "urls": [
                        {
                            "url": f"{srv.base_url}/",
                            "content_type": "text/html",
                            "must_contain": "cards/weekly-card-20261228.png",
                        }
                    ],
                }
            )
            self.assertEqual(res.status, "PASS", res.details["results"])
            self.assertEqual(res.details["results"][0]["attempts"], 2)
            self.assertTrue(res.details["retry_on_mismatch"])


if __name__ == "__main__":
    unittest.main()
