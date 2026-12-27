"""artifact-gate — 제작물 전달 검수 게이트 (정식 1판).

receipt.json ``schema_version: "1.0"`` 고정 스키마(필수 4칸 검사 + ``extensions``
확장 슬롯)를 쓰는 표준 라이브러리 중심 CLI.

설치 없이 저장소 루트에서::

    python3 -m artifact_gate check examples/agent-weekly-card.artifact.yaml --root <체크아웃>
"""

__version__ = "1.1.0"
ARTIFACT_SCHEMA_VERSION = "1.0"
RECEIPT_SCHEMA_VERSION = "1.0"

__all__ = ["__version__", "ARTIFACT_SCHEMA_VERSION", "RECEIPT_SCHEMA_VERSION"]
