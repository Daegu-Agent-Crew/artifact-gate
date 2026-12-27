import copy
import json
import unittest

from tests import REPO_ROOT
from tests.helpers import make_full_config, temp_dir, write_config_json, write_text
from artifact_gate.errors import InputError
from artifact_gate.loader import (
    load_structured,
    load_validated_artifact,
    resolve_root,
    validate_artifact_config,
)


def base_config():
    return make_full_config("http://127.0.0.1:1")


class TestLoaderValidation(unittest.TestCase):
    def test_examples_are_valid(self):
        for name in ("agent-weekly-card.artifact.yaml", "ai-agent-news.artifact.yaml"):
            cfg = load_validated_artifact(REPO_ROOT / "examples" / name)
            self.assertEqual(validate_artifact_config(cfg), [])

    def test_minimal_config_is_valid(self):
        self.assertEqual(validate_artifact_config(base_config()), [])

    def test_missing_required_check(self):
        cfg = base_config()
        del cfg["checks"]["url"]
        errors = validate_artifact_config(cfg)
        self.assertTrue(any("필수 검사 'url'가 없습니다" in e for e in errors), errors)

    def test_schema_version_must_be_string_1_0(self):
        cfg = base_config()
        cfg["schema_version"] = 1.0
        self.assertTrue(any("schema_version" in e for e in validate_artifact_config(cfg)))
        cfg["schema_version"] = "2.0"
        self.assertTrue(any("schema_version" in e for e in validate_artifact_config(cfg)))

    def test_unknown_keys_rejected(self):
        cfg = base_config()
        cfg["checks"]["files"]["typo"] = True
        self.assertTrue(any("알 수 없는 키 'typo'" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["extra"] = 1
        self.assertTrue(any("알 수 없는 키 'extra'" in e for e in validate_artifact_config(cfg)))

    def test_files_validation_details(self):
        cfg = base_config()
        cfg["checks"]["files"]["items"] = [{"path": "a.txt", "min_count": 2}]
        self.assertTrue(any("glob: true 항목에만" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["files"]["items"] = [{"path": "a.txt", "min_bytes": 10, "max_bytes": 5}]
        self.assertTrue(any("min_bytes가 max_bytes보다 큽니다" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["files"]["items"] = []
        self.assertTrue(any("items" in e for e in validate_artifact_config(cfg)))

    def test_url_validation_details(self):
        cfg = base_config()
        cfg["checks"]["url"]["urls"] = [{"url": "ftp://x"}]
        self.assertTrue(any("http(s) URL" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["url"]["urls"][0]["must_not_contain"] = "not-a-list"
        self.assertTrue(any("must_not_contain" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["url"]["timeout_seconds"] = 0
        self.assertTrue(any("timeout_seconds" in e for e in validate_artifact_config(cfg)))

    def test_freshness_validation_details(self):
        cfg = base_config()
        cfg["checks"]["freshness"]["sources"] = [{"type": "json_timestamp", "path": "a.json", "url": "https://x"}]
        self.assertTrue(any("정확히 하나" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["freshness"]["sources"] = [{"type": "json_timestamp"}]
        self.assertTrue(any("정확히 하나" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["freshness"]["sources"] = [{"type": "text_date", "path": "a.md", "regex": "("}]
        self.assertTrue(any("정규식 오류" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["freshness"]["sources"] = [{"type": "unknown_kind"}]
        self.assertTrue(any("file_mtime|filename_date" in e for e in validate_artifact_config(cfg)))

    def test_delivery_validation_details(self):
        cfg = base_config()
        cfg["checks"]["delivery"]["evidence"] = [{"type": "commit", "repo": "o/r", "sha": "xyz"}]
        self.assertTrue(any(".sha" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["delivery"]["evidence"] = [{"type": "webhook"}]
        self.assertTrue(any("commit|pr|log_file" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["delivery"]["on_missing"] = "IGNORE"
        self.assertTrue(any("on_missing" in e for e in validate_artifact_config(cfg)))

    def test_extensions_validation(self):
        cfg = base_config()
        cfg["extensions"] = {"rubric_score": {"enabled": "yes"}}
        self.assertTrue(any("enabled" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["extensions"] = {"x": {"enabled": True, "params": []}}
        self.assertTrue(any("params" in e for e in validate_artifact_config(cfg)))

    def test_dynamic_field_validation(self):
        # pick/by는 glob: true에서만
        cfg = base_config()
        cfg["checks"]["files"]["items"] = [{"path": "cards/*.png", "pick": "latest"}]
        self.assertTrue(any("glob: true 항목에만" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["files"]["items"] = [{"path": "cards/*.png", "glob": True, "pick": "newest"}]
        self.assertTrue(any("pick" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["files"]["items"] = [{"path": "cards/*.png", "glob": True, "by": "size"}]
        self.assertTrue(any(".by" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["files"]["items"] = [{"path": "cards/*.png", "glob": True, "pick": "latest", "by": "mtime"}]
        self.assertEqual(validate_artifact_config(cfg), [])

        # url retry 필드
        cfg = base_config()
        cfg["checks"]["url"]["retry_on_status"] = ["404"]
        self.assertTrue(any("retry_on_status" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["url"]["retry_delay_seconds"] = -1
        self.assertTrue(any("retry_delay_seconds" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["url"]["retries"] = 4
        cfg["checks"]["url"]["retry_delay_seconds"] = 15
        cfg["checks"]["url"]["retry_on_status"] = [404]
        self.assertEqual(validate_artifact_config(cfg), [])

        # freshness glob / github_commit_time
        cfg = base_config()
        cfg["checks"]["freshness"]["sources"] = [{"type": "filename_date", "path": "cards/*.png", "glob": True, "pick": "latest"}]
        self.assertEqual(validate_artifact_config(cfg), [])
        cfg = base_config()
        cfg["checks"]["freshness"]["sources"] = [{"type": "filename_date", "path": "cards/*.png", "pick": "latest"}]
        self.assertTrue(any("glob: true 항목에만" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["freshness"]["sources"] = [{"type": "github_commit_time", "repo": "o/r", "branch": "main", "path": "a/*.md", "glob": True}]
        self.assertEqual(validate_artifact_config(cfg), [])
        cfg = base_config()
        cfg["checks"]["freshness"]["sources"] = [{"type": "github_commit_time", "path": "a.md"}]
        self.assertTrue(any("repo" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["freshness"]["sources"] = [{"type": "github_commit_time", "repo": "o/r", "glob": True}]
        self.assertTrue(any("glob: true에는 path" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["freshness"]["sources"] = [{"type": "json_timestamp", "url": "https://x/a.json", "glob": True, "path": "a.json"}]
        self.assertTrue(any("url 소스에는 glob" in e for e in validate_artifact_config(cfg)))

    def test_delivery_latest_validation(self):
        cfg = base_config()
        cfg["checks"]["delivery"]["evidence"] = [{"type": "commit", "repo": "o/r"}]
        self.assertTrue(any("'sha' 또는 'branch'" in e for e in validate_artifact_config(cfg)))
        cfg = base_config()
        cfg["checks"]["delivery"]["evidence"] = [{"type": "commit", "repo": "o/r", "branch": "main", "path": "cards/*.png"}]
        self.assertEqual(validate_artifact_config(cfg), [])
        cfg = base_config()
        cfg["checks"]["delivery"]["evidence"] = [{"type": "commit", "repo": "o/r", "sha": "HEAD", "branch": "main"}]
        self.assertEqual(validate_artifact_config(cfg), [])
        cfg = base_config()
        cfg["checks"]["delivery"]["evidence"] = [{"type": "commit", "repo": "o/r", "sha": "latest", "branch": "main"}]
        self.assertEqual(validate_artifact_config(cfg), [])
        cfg = base_config()
        cfg["checks"]["delivery"]["evidence"] = [{"type": "workflow_run", "repo": "o/r", "workflow": "ci", "branch": "main"}]
        self.assertEqual(validate_artifact_config(cfg), [])
        cfg = base_config()
        cfg["checks"]["delivery"]["evidence"] = [{"type": "workflow_run", "repo": "o/r", "workflow": "ci", "sha": "HEAD", "branch": "main"}]
        self.assertEqual(validate_artifact_config(cfg), [])
        cfg = base_config()
        cfg["checks"]["delivery"]["evidence"] = [{"type": "workflow_run", "repo": "o/r", "workflow": "ci", "sha": "zzzz"}]
        self.assertTrue(any("HEAD/latest" in e for e in validate_artifact_config(cfg)))

    def test_template_validation_errors(self):
        cfg = base_config()
        cfg["checks"]["files"]["items"][0]["must_contain"] = "{{latest:hello.txt}}"
        self.assertEqual(validate_artifact_config(cfg), [])
        bad = base_config()
        bad["checks"]["files"]["items"][0]["must_contain"] = "{{bogus:hello.txt}}"
        errors = validate_artifact_config(bad)
        self.assertTrue(any("동적 자리표시자" in e for e in errors), errors)
        bad2 = base_config()
        bad2["checks"]["url"]["urls"][0]["must_contain"] = "{{latest:cards/*.png|nope}}"
        errors2 = validate_artifact_config(bad2)
        self.assertTrue(any("최신 기준" in e for e in errors2), errors2)

    def test_load_errors_are_input_errors(self):
        with temp_dir() as d:
            with self.assertRaises(InputError):
                load_validated_artifact(d / "missing.yaml")
            bad = write_text(d / "bad.yaml", "name: [unclosed\n")
            with self.assertRaises(InputError):
                load_validated_artifact(bad)
            wrong_ext = write_text(d / "artifact.txt", "a: 1\n")
            with self.assertRaises(InputError):
                load_structured(wrong_ext)
            invalid_cfg = base_config()
            invalid_cfg["name"] = "Bad Name"
            p = write_config_json(d, invalid_cfg)
            with self.assertRaises(InputError) as ctx:
                load_validated_artifact(p)
            self.assertIn("name", str(ctx.exception))

    def test_artifact_json_loads(self):
        with temp_dir() as d:
            cfg = base_config()
            p = write_config_json(d, cfg)
            loaded = load_validated_artifact(p)
            self.assertEqual(loaded["name"], "demo-artifact")

    def test_resolve_root_precedence(self):
        with temp_dir() as d:
            art_dir = d / "examples"
            art_dir.mkdir()
            cfg = copy.deepcopy(base_config())
            cfg["checks"]["files"]["root"] = "../checkout"
            artifact = art_dir / "a.json"
            artifact.write_text(json.dumps(cfg), encoding="utf-8")
            root, label = resolve_root(cfg, artifact)
            self.assertEqual(root, (art_dir / "../checkout").resolve())
            self.assertEqual(label, "../checkout")
            root2, label2 = resolve_root(cfg, artifact, str(d))
            self.assertEqual(root2, d.resolve())
            self.assertEqual(label2, str(d))
            cfg["checks"]["files"].pop("root")
            root3, label3 = resolve_root(cfg, artifact)
            self.assertEqual(root3, art_dir.resolve())
            self.assertEqual(label3, ".")


if __name__ == "__main__":
    unittest.main()
