import copy
import json
import unittest

from tests import REPO_ROOT
from tests import schema_lite
from tests.helpers import (
    FIXED_NOW,
    MockServer,
    make_full_config,
    prepare_passing_root,
    temp_dir,
)
from artifact_gate.loader import load_structured
from artifact_gate.runner import run_gate

ARTIFACT_SCHEMA = REPO_ROOT / "schemas" / "artifact.schema.json"
RECEIPT_SCHEMA = REPO_ROOT / "schemas" / "receipt.schema.json"


class TestSchemas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.artifact_schema = schema_lite.load_schema(ARTIFACT_SCHEMA)
        cls.receipt_schema = schema_lite.load_schema(RECEIPT_SCHEMA)

    def test_schema_files_are_valid_json_and_draft_2020_12(self):
        for schema in (self.artifact_schema, self.receipt_schema):
            self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
            self.assertIn("$defs", schema)
        self.assertEqual(self.receipt_schema["properties"]["schema_version"]["const"], "1.0")
        self.assertEqual(self.receipt_schema["properties"]["status"]["enum"], ["PASS", "FAIL", "WARN"])
        self.assertEqual(
            set(self.receipt_schema["properties"]["checks"]["required"]), {"files", "url", "freshness", "delivery"}
        )
        self.assertIn("extensions", self.receipt_schema["properties"])

    def test_examples_match_artifact_schema(self):
        for name in ("agent-weekly-card.artifact.yaml", "ai-agent-news.artifact.yaml"):
            with self.subTest(example=name):
                data = load_structured(REPO_ROOT / "examples" / name)
                errors = schema_lite.validate(data, self.artifact_schema)
                self.assertEqual(errors, [])

    def test_generated_receipt_matches_receipt_schema(self):
        with temp_dir() as root:
            prepare_passing_root(root)
            with MockServer({"/ok": (200, {"Content-Type": "text/html"}, "<html><body>hello</body></html>")}) as srv:
                cfg = make_full_config(
                    srv.base_url,
                    extensions={
                        "rubric_score": {"enabled": True, "params": {"track": "B"}},
                        "delivery_webhook": {"enabled": False},
                    },
                )
                receipt = run_gate(cfg, root, ".", FIXED_NOW)
        errors = schema_lite.validate(receipt, self.receipt_schema)
        self.assertEqual(errors, [])
        self.assertEqual(receipt["schema_version"], "1.0")
        self.assertEqual(list(receipt["checks"].keys()), ["files", "url", "freshness", "delivery"])
        self.assertEqual(receipt["extensions"]["rubric_score"]["status"], "SKIPPED")
        self.assertEqual(receipt["extensions"]["delivery_webhook"]["status"], "SKIPPED")

    def test_sample_receipts_match_receipt_schema(self):
        samples = [
            REPO_ROOT / "samples" / "agent-weekly-card.receipt.json",
            REPO_ROOT / "samples" / "ai-agent-news.receipt.json",
        ]
        for path in samples:
            with self.subTest(sample=path.name):
                self.assertTrue(path.exists(), f"샘플 영수증이 없습니다: {path}")
                receipt = json.loads(path.read_text(encoding="utf-8"))
                errors = schema_lite.validate(receipt, self.receipt_schema)
                self.assertEqual(errors, [])
                self.assertEqual(set(receipt["checks"]), {"files", "url", "freshness", "delivery"})
                self.assertIn(receipt["status"], ("PASS", "FAIL", "WARN"))

    def test_schema_rejects_broken_receipts_and_accepts_extension_slot(self):
        with temp_dir() as root:
            prepare_passing_root(root)
            with MockServer({"/ok": (200, {"Content-Type": "text/html"}, "<html><body>hello</body></html>")}) as srv:
                receipt = run_gate(make_full_config(srv.base_url), root, ".", FIXED_NOW)

        missing_check = copy.deepcopy(receipt)
        del missing_check["checks"]["freshness"]
        self.assertTrue(schema_lite.validate(missing_check, self.receipt_schema))

        bad_status = copy.deepcopy(receipt)
        bad_status["status"] = "OK"
        self.assertTrue(schema_lite.validate(bad_status, self.receipt_schema))

        bad_version = copy.deepcopy(receipt)
        bad_version["schema_version"] = "2.0"
        self.assertTrue(schema_lite.validate(bad_version, self.receipt_schema))

        extra_top = copy.deepcopy(receipt)
        extra_top["unexpected"] = 1
        self.assertTrue(schema_lite.validate(extra_top, self.receipt_schema))

        # extensions 슬롯은 임의 이름의 플러그인 결과를 스키마 변경 없이 받는다.
        with_ext = copy.deepcopy(receipt)
        with_ext["extensions"]["character_sheet"] = {
            "status": "SKIPPED",
            "plugin_version": None,
            "message": "미구현",
            "details": {"characters": ["du-mong"]},
        }
        with_ext["extensions"]["screenshot_diff"] = {
            "status": "PASS",
            "plugin_version": "0.2.0",
            "message": "변화 3%",
            "details": {},
        }
        self.assertEqual(schema_lite.validate(with_ext, self.receipt_schema), [])

        bad_ext = copy.deepcopy(receipt)
        bad_ext["extensions"]["x"] = {"status": "MAYBE", "message": "?", "details": {}}
        self.assertTrue(schema_lite.validate(bad_ext, self.receipt_schema))

    def test_schema_rejects_bad_artifact_declarations(self):
        data = load_structured(REPO_ROOT / "examples" / "agent-weekly-card.artifact.yaml")
        broken = copy.deepcopy(data)
        broken["checks"]["url"]["urls"][0]["url"] = "ftp://bad"
        self.assertTrue(schema_lite.validate(broken, self.artifact_schema))
        broken2 = copy.deepcopy(data)
        del broken2["checks"]["delivery"]
        self.assertTrue(schema_lite.validate(broken2, self.artifact_schema))
        broken3 = copy.deepcopy(data)
        broken3["extensions"]["x"] = {"enabled": True, "bogus": 1}
        self.assertTrue(schema_lite.validate(broken3, self.artifact_schema))

    def test_dynamic_gate_records_resolved_paths_and_stays_v1_schema(self):
        from tests.helpers import write_text

        with temp_dir() as root:
            write_text(root / "cards" / "weekly-card-20261220.png", "x" * 20)
            write_text(root / "cards" / "weekly-card-20261227.png", "x" * 200)
            write_text(root / "index.html", '<html><img src="cards/weekly-card-20261227.png"></html>')
            write_text(root / "delivered.log", "delivered to pages\n")
            with MockServer(
                {
                    "/ok": (
                        200,
                        {"Content-Type": "text/html"},
                        "<html>cards/weekly-card-20261227.png hello</html>",
                    )
                }
            ) as srv:
                cfg = {
                    "schema_version": "1.0",
                    "name": "dynamic-demo",
                    "repo": "o/r",
                    "artifact_type": "B",
                    "url": f"{srv.base_url}/ok",
                    "checks": {
                        "files": {
                            "items": [
                                {
                                    "path": "index.html",
                                    "min_bytes": 10,
                                    "must_contain": ["</html>", "{{latest:cards/weekly-card-*.png}}"],
                                },
                                {"path": "cards/weekly-card-*.png", "glob": True, "pick": "latest", "min_bytes": 100},
                            ]
                        },
                        "url": {
                            "timeout_seconds": 5,
                            "urls": [
                                {
                                    "url": f"{srv.base_url}/ok",
                                    "content_type": "text/html",
                                    "must_contain": "{{latest:cards/weekly-card-*.png}}",
                                }
                            ],
                        },
                        "freshness": {
                            "max_age_hours": 72,
                            "sources": [
                                {"type": "filename_date", "path": "cards/weekly-card-*.png", "glob": True, "timezone": "+09:00"}
                            ],
                        },
                        "delivery": {
                            "evidence": [{"type": "log_file", "path": "delivered.log", "must_contain": "delivered"}]
                        },
                    },
                }
                receipt = run_gate(cfg, root, ".", FIXED_NOW)
        self.assertEqual(receipt["status"], "PASS", receipt["checks"])
        self.assertEqual(schema_lite.validate(receipt, self.receipt_schema), [])
        self.assertEqual(receipt["schema_version"], "1.0")
        files = receipt["checks"]["files"]["details"]
        self.assertEqual(files["dynamic"], {"{{latest:cards/weekly-card-*.png}}": "cards/weekly-card-20261227.png"})
        self.assertEqual(
            files["resolved"],
            [
                {
                    "source": "files.items[1]",
                    "pattern": "cards/weekly-card-*.png",
                    "by": "name",
                    "resolved_path": "cards/weekly-card-20261227.png",
                }
            ],
        )
        url_det = receipt["checks"]["url"]["details"]
        self.assertEqual(url_det["dynamic"], {"{{latest:cards/weekly-card-*.png}}": "cards/weekly-card-20261227.png"})
        fresh_det = receipt["checks"]["freshness"]["details"]
        self.assertEqual(fresh_det["resolved"][0]["resolved_path"], "cards/weekly-card-20261227.png")
        self.assertEqual(fresh_det["sources"][0]["resolved_path"], "cards/weekly-card-20261227.png")

    def test_dynamic_resolution_failure_marks_only_that_check_fail(self):
        with temp_dir() as root:
            prepare_passing_root(root)
            with MockServer({"/ok": (200, {"Content-Type": "text/html"}, "<html>hello</html>")}) as srv:
                cfg = make_full_config(srv.base_url)
                cfg["checks"]["files"]["items"][0]["must_contain"] = "{{latest:cards/missing-*.png}}"
                receipt = run_gate(cfg, root, ".", FIXED_NOW)
        self.assertEqual(schema_lite.validate(receipt, self.receipt_schema), [])
        self.assertEqual(receipt["checks"]["files"]["status"], "FAIL")
        self.assertIn("동적 값 해석 실패", receipt["checks"]["files"]["message"])
        self.assertIn("패턴과 일치하는 파일 없음", receipt["checks"]["files"]["message"])
        self.assertEqual(receipt["checks"]["freshness"]["status"], "PASS")
        self.assertEqual(receipt["checks"]["url"]["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
