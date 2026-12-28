"""재사용 워크플로의 검사기 체크아웃 고정(v1.1.1) 회귀 테스트.

워크플로 YAML의 'Resolve artifact-gate checkout ref' 스텝 셸 스크립트를 실제로 실행해
호출 ref(job.workflow_sha·job.workflow_ref·inputs.gate_ref)에 따른 체크아웃 ref 선택을
검증하고, 체크아웃 스텝이 그 출력으로 고정되는지 정적으로 확인한다.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import REPO_ROOT

WORKFLOW = REPO_ROOT / ".github" / "workflows" / "artifact-gate.yml"
RESOLVE_STEP_NAME = "Resolve artifact-gate checkout ref"


def _workflow_text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _step_lines(text: str, name: str):
    """'- name: <name>' 스텝 블록의 줄 목록을 반환한다(다음 스텝 직전까지)."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == f"- name: {name}":
            start = i
            break
    else:
        raise AssertionError(f"스텝을 찾지 못함: {name}")
    indent = len(lines[start]) - len(lines[start].lstrip())
    block = [lines[start]]
    for line in lines[start + 1:]:
        if line.strip() and (len(line) - len(line.lstrip())) <= indent and line.lstrip().startswith("- "):
            break
        block.append(line)
    return block


def _run_script(block) -> str:
    """스텝 블록에서 run: | 본문을 꺼내 공백을 제거한다."""
    for i, line in enumerate(block):
        if line.strip().startswith("run:"):
            run_indent = len(line) - len(line.lstrip())
            body = []
            for row in block[i + 1:]:
                if row.strip() == "":
                    body.append("")
                    continue
                row_indent = len(row) - len(row.lstrip())
                if row_indent <= run_indent:
                    break
                body.append(row)
            non_empty = [r for r in body if r.strip()]
            cut = min(len(r) - len(r.lstrip()) for r in non_empty)
            return "\n".join(r[cut:] if len(r) >= cut else "" for r in body)
    raise AssertionError("run 스텝 본문을 찾지 못함")


class TestWorkflowPinStatic(unittest.TestCase):
    def test_gate_ref_input_declared_with_empty_default(self):
        text = _workflow_text()
        self.assertRegex(
            text,
            r"gate_ref:\n\s+description:.*\n\s+required: false\n\s+type: string\n\s+default: \"\"",
        )

    def test_checkout_uses_resolved_ref(self):
        text = _workflow_text()
        block = _step_lines(text, "Checkout artifact-gate (public, no token needed)")
        joined = "\n".join(block)
        self.assertIn("repository: Daegu-Agent-Crew/artifact-gate", joined)
        self.assertIn("ref: ${{ steps.gate-ref.outputs.ref }}", joined)

    def test_resolve_step_precedes_checkout(self):
        text = _workflow_text()
        self.assertLess(text.index(RESOLVE_STEP_NAME), text.index("Checkout artifact-gate (public"))
        resolve = "\n".join(_step_lines(text, RESOLVE_STEP_NAME))
        # 재사용 워크플로 안에서 github.workflow_ref는 호출자 워크플로 ref라 단독 근거로 쓰지 않는다.
        self.assertIn("job.workflow_sha", resolve)
        self.assertIn("job.workflow_ref", resolve)
        self.assertIn("inputs.gate_ref", resolve)

    def test_summary_records_checked_out_commit(self):
        text = _workflow_text()
        self.assertIn("steps.gate-commit.outputs.sha", text)
        self.assertIn("Record checked-out artifact-gate commit", text)


@unittest.skipUnless(shutil.which("bash"), "bash가 없으면 스크립트 실행 테스트를 건너뛴다")
class TestResolveScript(unittest.TestCase):
    def setUp(self):
        self.script = _run_script(_step_lines(_workflow_text(), RESOLVE_STEP_NAME))

    def _run(self, gate_ref="", sha="", wf_ref="", caller_ref=""):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "github_output.txt"
            out.write_text("", encoding="utf-8")
            env = dict(os.environ)
            env.update(
                {
                    "GITHUB_OUTPUT": str(out),
                    "GATE_REF_INPUT": gate_ref,
                    "JOB_WORKFLOW_SHA": sha,
                    "JOB_WORKFLOW_REF": wf_ref,
                    "CALLER_WORKFLOW_REF": caller_ref,
                }
            )
            proc = subprocess.run(
                ["bash", "-c", self.script], env=env, capture_output=True, text=True, timeout=30
            )
            outputs = {}
            for line in out.read_text(encoding="utf-8").splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    outputs[k] = v
            return proc, outputs

    def test_gate_ref_input_wins(self):
        proc, out = self._run(gate_ref="refs/tags/v1.1.0", sha="a" * 40, wf_ref="x@refs/tags/v1.1.1")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out["ref"], "refs/tags/v1.1.0")
        self.assertEqual(out["source"], "inputs.gate_ref")

    def test_job_workflow_sha_preferred(self):
        sha = "2" * 40
        proc, out = self._run(
            sha=sha, wf_ref="Daegu-Agent-Crew/artifact-gate/.github/workflows/artifact-gate.yml@refs/tags/v1.1.1"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out["ref"], sha)
        self.assertEqual(out["source"], "job.workflow_sha")

    def test_parses_job_workflow_ref_when_sha_missing(self):
        proc, out = self._run(
            wf_ref="Daegu-Agent-Crew/artifact-gate/.github/workflows/artifact-gate.yml@refs/tags/v1.1.1"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out["ref"], "refs/tags/v1.1.1")
        self.assertEqual(out["source"], "job.workflow_ref")

    def test_parses_commit_sha_after_at(self):
        sha = "3" * 40
        proc, out = self._run(
            wf_ref=f"Daegu-Agent-Crew/artifact-gate/.github/workflows/artifact-gate.yml@{sha}"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out["ref"], sha)
        self.assertEqual(out["source"], "job.workflow_ref")

    def test_caller_workflow_ref_used_only_for_this_repository(self):
        proc, out = self._run(
            caller_ref="Daegu-Agent-Crew/artifact-gate/.github/workflows/artifact-gate.yml@refs/heads/main"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out["ref"], "refs/heads/main")
        self.assertEqual(out["source"], "github.workflow_ref")

    def test_fails_closed_not_default_branch(self):
        # 호출자 다른 저장소의 ref만 있으면 이 저장소 체크아웃 근거가 아니다 → 실패.
        proc, out = self._run(
            caller_ref="Daegu-Agent-Crew/creative-loop-engineering2/.github/workflows/gate.yml@refs/heads/main"
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("ref", out)
        self.assertIn("gate_ref", proc.stderr)

    def test_fails_when_job_workflow_ref_has_no_at(self):
        proc, out = self._run(
            wf_ref="Daegu-Agent-Crew/artifact-gate/.github/workflows/artifact-gate.yml"
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("ref", out)

    def test_rejects_whitespace_in_ref(self):
        proc, out = self._run(gate_ref="refs/tags/v1.1.1\ninjected=1")
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("ref", out)


if __name__ == "__main__":
    unittest.main()
