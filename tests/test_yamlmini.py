import unittest

from tests import REPO_ROOT  # noqa: F401 - sys.path 등록
from artifact_gate.loader import load_structured
from artifact_gate.yamlmini import YamlSubsetError, parse_yaml


class TestYamlMini(unittest.TestCase):
    def test_nested_mapping_and_sequences(self):
        text = """
schema_version: "1.0"
name: demo
checks:
  files:
    items:
      - path: README.md
        min_bytes: 10
        must_contain: "</html>"
      - path: "cards/*.png"
        glob: true
        min_count: 2
  url:
    urls:
      - url: https://example.com/a
        expect_status: 200
"""
        data = parse_yaml(text)
        self.assertEqual(data["schema_version"], "1.0")
        self.assertEqual(data["name"], "demo")
        items = data["checks"]["files"]["items"]
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0], {"path": "README.md", "min_bytes": 10, "must_contain": "</html>"})
        self.assertEqual(items[1], {"path": "cards/*.png", "glob": True, "min_count": 2})
        self.assertEqual(data["checks"]["url"]["urls"][0]["url"], "https://example.com/a")

    def test_inline_structures_scalars_comments(self):
        text = """
# 주석 줄
list_inline: [a, "b, c", 3]
map_inline: {x: 1, y: true, z: null}
number: 72
ratio: 0.5
negative: -2
flag_false: false
empty_value:
plain: hello world # 뒤쪽 주석
single: 'it''s # not comment'
double: "line\\nvalue"
"""
        data = parse_yaml(text)
        self.assertEqual(data["list_inline"], ["a", "b, c", 3])
        self.assertEqual(data["map_inline"], {"x": 1, "y": True, "z": None})
        self.assertEqual(data["number"], 72)
        self.assertEqual(data["ratio"], 0.5)
        self.assertEqual(data["negative"], -2)
        self.assertIs(data["flag_false"], False)
        self.assertIsNone(data["empty_value"])
        self.assertEqual(data["plain"], "hello world")
        self.assertEqual(data["single"], "it's # not comment")
        self.assertEqual(data["double"], "line\nvalue")

    def test_yes_no_on_off_stay_strings(self):
        data = parse_yaml("a: yes\nb: no\nc: on\nd: off\n")
        self.assertEqual(data, {"a": "yes", "b": "no", "c": "on", "d": "off"})

    def test_sequence_of_scalars_and_nested_block_value(self):
        text = """
paths:
  - a.txt
  - b.txt
nested:
  - path: x.txt
    flags: [a, b]
  - path: y.txt
"""
        data = parse_yaml(text)
        self.assertEqual(data["paths"], ["a.txt", "b.txt"])
        self.assertEqual(data["nested"], [{"path": "x.txt", "flags": ["a", "b"]}, {"path": "y.txt"}])

    def test_block_scalars(self):
        text = """
note: |
  first line
  second line
folded: >-
  hello
  world
after: ok
"""
        data = parse_yaml(text)
        self.assertEqual(data["note"], "first line\nsecond line\n")
        self.assertEqual(data["folded"], "hello world")
        self.assertEqual(data["after"], "ok")

    def test_trailing_comment_only_lines_and_doc_markers(self):
        data = parse_yaml("---\n# c\na: 1\n\n...\n")
        self.assertEqual(data, {"a": 1})

    def test_errors(self):
        with self.assertRaises(YamlSubsetError):
            parse_yaml("a: 1\n  b: 2\n")  # 잘못된 들여쓰기
        with self.assertRaises(YamlSubsetError):
            parse_yaml("a: 1\na: 2\n")  # 중복 키
        with self.assertRaises(YamlSubsetError):
            parse_yaml("a: &anchor 1\n")  # 미지원 앵커
        with self.assertRaises(YamlSubsetError):
            parse_yaml("just a sentence without colon\n")

    def test_examples_parse_and_json_loader(self):
        for name in ("agent-weekly-card.artifact.yaml", "ai-agent-news.artifact.yaml"):
            data = load_structured(REPO_ROOT / "examples" / name)
            self.assertIsInstance(data, dict)
            self.assertEqual(data["schema_version"], "1.0")
            self.assertIn("checks", data)


if __name__ == "__main__":
    unittest.main()
