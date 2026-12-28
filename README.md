# 🛡️ artifact-gate

제작물이 실제로 **존재하고 · 열리고 · 최신이고 · 전달됐는지**를 4칸으로 검수해 `receipt.json` v1.0으로 증명하는 가벼운 공용 CLI입니다.
외부 의존성 없이 Python 3 표준 라이브러리만으로 돌아갑니다 (`python3 -m artifact_gate`).

- 정식 1판(고정 규격): `schema_version: "1.0"` · 필수 4칸(`files` · `url` · `freshness` · `delivery`) + `extensions` 확장 슬롯
- v1.1.0: **날짜·커밋 SHA 하드코딩 없이 '지금 최신'을 자동 선택**(glob + `pick: latest`, `{{latest:...}}` 자리표시자, 최신 커밋 자동 확인) — 기존 고정 경로/SHA 선언은 그대로 동작합니다.
- v1.1.1: **재사용 워크플로가 검사기(artifact-gate) 자체 체크아웃을 호출에 쓰인 커밋으로 고정** — 호출자가 `@v1.1.1`·`@<commit-sha>`로 부르면 실행 코드도 정확히 그 커밋을 받습니다(기본 브랜치 `main`을 따라가지 않음).
- 종료 코드: `PASS` → `0`, `FAIL` → `1` (CI 차단용), 입력 오류 → `2` (`WARN`은 0)
- 스키마: [`schemas/artifact.schema.json`](schemas/artifact.schema.json) · [`schemas/receipt.schema.json`](schemas/receipt.schema.json) · 상세 문서 [`docs/schema-v1.md`](docs/schema-v1.md)

## 1분 사용법

```bash
# 저장소 루트에서. --root 에 대상 제작물 체크아웃(또는 파일 디렉터리)을 지정한다.
python3 -m artifact_gate check examples/agent-weekly-card.artifact.yaml \
  --root ../agent-weekly-card \
  --out receipt.json \
  --summary-md summary.md
```

- stdout: 사람이 바로 읽는 한눈 요약 (`[PASS]/[FAIL]/[WARN]` + 실패 상세)
- `--out` (기본 `./receipt.json`): 고정 v1 스키마 영수증
- `--summary-md`: 선택, 표 형태 요약 마크다운
- `--now 2026-12-27T22:00:00+09:00`: 선택, 기준 시각 고정(재현용)
- `--plugin-module path.py`: 선택, 확장 플러그인 모듈 로드
- `--root` 생략 시: 선언의 `checks.files.root`(선언 파일 기준 상대) → 없으면 선언 파일 디렉터리

> YAML은 최소 서브셋 파서가 내장돼 있습니다. 서브셋 밖 문법은 PyYAML이 설치돼 있을 때 자동 폴백합니다. `.json` 선언도 됩니다.

## 4칸

| 칸 | 무엇을 보나 | 실패 예 |
|---|---|---|
| `files` | 지정 경로(또는 `glob`) 존재 · **0바이트 아님** · `min_bytes`/`max_bytes` · `min_count` · `must_contain` · `sha256` · glob `pick: latest`(최신 하나만 검사) | 파일 없음, 빈 파일, 개수 부족 |
| `url` | **실제 HTTP GET** 상태 코드(`expect_status`, 기본 200) · 빈 본문 · **소프트 404**(제목/본문의 `404`·`Not Found`·`찾을 수 없음` 등) · `content_type` · `must_contain` · `must_not_contain` · **타임아웃** · `retry_delay_seconds`/`retry_on_status`/`retry_on_mismatch`(배포 반영 대기 재시도) | 404, 200이지만 오류 페이지, 시간 초과 |
| `freshness` | `file_mtime` · `filename_date` · `text_date`(내부 날짜 필드) · `json_timestamp`(로컬/URL + JSON 포인터) · `git_commit_time` · `github_commit_time`(API, shallow 체크아웃용) 중 선언 소스가 `max_age_hours` 이내인지 (`mode: all` 기본 / `newest`). 소스에 `glob: true`+`pick: latest`를 쓰면 **패턴과 일치하는 가장 최신 파일을 자동 선택** | 최신 카드 334.9h > 72h, 미래 시각 |
| `delivery` | 실제 최종 전달 흔적: `commit`(커밋 존재 + 브랜치 포함 + 파일/메시지, **sha 생략/`HEAD`면 branch의 최신 커밋 자동 선택**, `path`는 glob 가능) · `pr`(머지 여부) · `workflow_run`(워크플로 성공 실행, `branch` 필터·`sha: HEAD`) · `log_file` · `manifest`(JSON 포인터) · `remote_url` | 미머지 PR, 배포 워크플로 실패, 증거 없음 |

- 최상위 `status` = 4칸 중 가장 나쁜 값(`PASS < WARN < FAIL`). `delivery.on_missing: WARN`이면 증거가 없을 때 `WARN`(종료 코드 0)이 됩니다.
- 소프트 404 오탐 방지: 가시 텍스트가 2000자를 넘는 긴 문서는 제목·문서 첫머리만 검사하고, `1404`·`4040` 같은 숫자 일부, `image/svg+xml`·이미지 본문, 가시 텍스트가 없는 SPA 셸은 오류로 보지 않습니다.

## 날짜·커밋 SHA 없이 — 동적 선택 (v1.1.0)

날짜(`2026-12-27`)나 커밋 SHA를 선언에 박지 않고, 검수 시점의 기준 루트에서 '지금 최신'을 해석합니다.

| 방법 | 쓰는 곳 | 예 |
|---|---|---|
| `glob: true` + `pick: latest` | `files.items`, `freshness.sources` | `{path: "cards/weekly-card-*.png", glob: true, pick: latest, min_bytes: 50000}` — 일치 파일 중 최신 하나만 검사 |
| `by: name \| mtime \| git_commit_time` | 위와 함께 (기본 `name`) | 파일명 자연 정렬(날짜가 박힌 이름에 적합) · 수정 시각 · 마지막 커밋 시각 |
| `{{latest:GLOB}}` | 문자열 값 어디에나 (YAML은 따옴표) | `must_contain: "{{latest:cards/weekly-card-*.png}}"` → 최신 파일의 상대 경로 |
| `{{latest_date:GLOB}}` | 위와 같음 | `"date": "{{latest_date:context/records/2026-*.md}}"` → 최신 파일 이름의 `YYYY-MM-DD` |
| `commit` 증거 `sha` 생략 / `HEAD` / `latest` | `delivery.evidence` | `{type: commit, repo: o/r, branch: main, path: "cards/weekly-card-*.png"}` → 그 경로(glob)를 바꾼 main 최신 커밋 |
| `workflow_run` `branch` / `sha: HEAD` | `delivery.evidence` | `{type: workflow_run, repo: o/r, workflow: "pages build and deployment", branch: main}` |
| `github_commit_time` | `freshness.sources` | `{type: github_commit_time, repo: o/r, branch: main, path: "context/records/2026-*.md", glob: true, pick: latest}` — shallow 체크아웃에서도 커밋 시각을 GitHub API로 확인 |
| `retry_delay_seconds` · `retry_on_status` · `retry_on_mismatch` | `checks.url` | 같은 push가 띄운 Pages 배포(~50–70초)를 기다리도록 404·본문 불일치를 재시도 |

**재현용 기록**: 실제로 선택된 값은 `receipt.json`의 각 칸 `details`에 남습니다.
- `details.dynamic` — 자리표시자 → 해석값 맵 (예: `{"{{latest:cards/weekly-card-*.png}}": "cards/weekly-card-20261227.png"}`)
- `details.resolved` — `[{"source": "freshness.sources[0]", "pattern": "...", "resolved_path": "...", "resolved_commit": "<full sha>"}]` 선택된 파일 경로·커밋 SHA(워크플로 실행이면 `run_id`)
- `freshness.sources[]` 각 항목에도 `resolved_path` / `resolved_commit`, `files.items[]`의 `pick: latest` 항목에도 `resolved_path`가 들어갑니다.
- 해석 실패(일치 파일 없음 등)는 그 칸이 `동적 값 해석 실패: …`으로 FAIL합니다(설정 오류가 아니라 검수 실패).

## 선언 파일 최소 예

```yaml
schema_version: "1.0"
name: my-artifact
title: "내 제작물"
repo: Daegu-Agent-Crew/my-artifact
artifact_type: B
url: https://daegu-agent-crew.github.io/my-artifact/

checks:
  files:
    items:
      - path: index.html
        min_bytes: 500
        must_contain: "</html>"
      - path: "cards/*.png"
        glob: true
        min_count: 2
  url:
    timeout_seconds: 15
    urls:
      - url: https://daegu-agent-crew.github.io/my-artifact/
        expect_status: 200
        min_bytes: 500
        content_type: text/html
  freshness:
    max_age_hours: 72
    sources:
      - type: git_commit_time
        path: index.html
  delivery:
    on_missing: FAIL
    evidence:
      - type: commit
        repo: Daegu-Agent-Crew/my-artifact
        sha: <40자리 SHA>
        branch: main
        path: index.html
      - type: workflow_run
        repo: Daegu-Agent-Crew/my-artifact
        workflow: pages build and deployment
        sha: <40자리 SHA>

extensions:
  rubric_score:        # 아직 구현 안 된 플러그인 → receipt에 SKIPPED로 기록
    enabled: true
    params: {track: B}
```

전체 필드는 [`docs/schema-v1.md`](docs/schema-v1.md)와 [`schemas/artifact.schema.json`](schemas/artifact.schema.json)을 봅니다.
GitHub API 증거(`commit`·`pr`·`workflow_run`)는 토큰 없이 공개 저장소 조회가 되고, 비공개 저장소는 `ARTIFACT_GATE_GITHUB_TOKEN`(또는 `GITHUB_TOKEN`)에 실제 GitHub 토큰을 넣거나 `gh` CLI가 로그인돼 있으면 그쪽으로 폴백합니다.

## `extensions` 플러그인 추가 방법

1. 선언에 슬롯을 적는다: `extensions.<이름>: {enabled: true, params: {...}}`
2. 플러그인 함수를 만든다. 반환 형식은 `{"status": "PASS|FAIL|WARN|SKIPPED", "message": str, "details": dict, "plugin_version": "0.1.0"(선택)}`.
3. 등록한다 — 두 방법 중 하나:

```python
# 방법 A: --plugin-module some_plugin.py
def register(registry):
    registry["screenshot_diff"] = my_plugin

def my_plugin(ctx):  # ctx: name, params, artifact, root, now
    return {"status": "PASS", "message": "차이 3%", "details": {"changed_pixels": 1200}, "plugin_version": "0.1.0"}
```

```python
# 방법 B: 패키지에 직접 등록
from artifact_gate.extensions import register_plugin

@register_plugin("rubric_score")
def rubric_score(ctx):
    ...
```

- 구현되지 않은 플러그인은 `SKIPPED`(`details.reason = "not_implemented"`), `enabled: false`는 `SKIPPED`(`reason = "disabled"`)로 기록됩니다.
- **v1에서 extensions는 최상위 판정·종료 코드를 바꾸지 않습니다.** 플러그인이 실패하거나 예외를 던져도 4칸 결과는 그대로입니다. 스키마 변경 없이 `receipt.extensions.<이름>`에 결과가 쌓입니다.

## 비파괴 시범 검수 결과 (2026-12-27 22:51 KST 기준, 실제 운영 저장소 읽기 전용)

대상 저장소는 수정하지 않았고, 각 저장소의 `main` 체크아웃을 `--root .`로 읽어서만 검수했습니다.

| 제작물 | 기준 커밋 | 판정 | files | url | freshness | delivery | extensions |
|---|---|---|---|---|---|---|---|
| `agent-weekly-card` | `bc62307` | **FAIL** | PASS (7/7) | PASS (4/4) | **FAIL** (2/3) | PASS (3/3) | `screenshot_diff` SKIPPED |
| `ai-agent-news` | `1366b38` | **PASS** | PASS (7/7) | PASS (5/5) | PASS (3/3) | PASS (4/4) | `rubric_score` SKIPPED |

- **agent-weekly-card — 잡힌 실제 문제**: 페이지(`index.html`)의 `🏟️ 아레나 데일리 카드` 섹션에 실린 최신 카드가 `cards/arena-daily-20261214.png`(2026-12-14)로, 검수 시점 **334.9시간 전** → `max_age_hours: 72` 초과. 최신 주간 카드 `weekly-card-20261227` 자체는 커밋 17.25h·파일명 날짜 22.85h로 신선하고, 파일·URL·전달(커밋 `bc62307` main 포함, `pages build and deployment` 성공 run `52005203978`)은 모두 통과했습니다.
- **ai-agent-news — 4칸 모두 통과**: `archive-data.json` `updatedAt` 1.02h · 최신 레코드 파일명 22.85h · 브리핑 `발행시각` 1.04h (≤26h). 전달 증거 4/4 — 커밋 `1366b38`(main, `context/briefings/2026-12-27.md`), `Publish news and picture books` 성공 run `52111015688`, 공개 `archive-data.json`, 브리핑 원문.
- 영수증·요약 원본: [`samples/agent-weekly-card.receipt.json`](samples/agent-weekly-card.receipt.json) · [`samples/agent-weekly-card.summary.md`](samples/agent-weekly-card.summary.md) · [`samples/ai-agent-news.receipt.json`](samples/ai-agent-news.receipt.json) · [`samples/ai-agent-news.summary.md`](samples/ai-agent-news.summary.md)
- 재현 명령·체크아웃 방법: [`examples/README.md`](examples/README.md)

**4칸이 잡지 못한 것(같은 시범 검수에서 눈으로 확인, 참고)** — 게이트의 4칸은 존재·열림·최신·전달만 보고 내용 품질은 보지 않습니다.
- `agent-weekly-card`의 2026-12-27 카드 SVG 본문이 `성과 근거 확인 불가 / 기간 기록 없음`(일일 노트 부재)으로 발행돼 있습니다.
- `ai-agent-news`의 메인 SPA(`/`)는 724B 셸이고, 알려진 대로 PAT 없이 열면 0건으로 보이는 결함은 정적 HTTP 검사 밖입니다.

## GitHub Actions에서 쓰기 (재사용 워크플로)

이 저장소는 `workflow_call` 재사용 워크플로 [`.github/workflows/artifact-gate.yml`](.github/workflows/artifact-gate.yml)을 제공합니다. 공개 저장소라 호출 저장소에 별도 토큰·시크릿이 필요 없습니다(호출 저장소의 `contents: read` 최소 권한 토큰만 API 조회에 씁니다).

호출 저장소의 `.github/workflows/artifact-gate.yml`:

```yaml
name: artifact-gate
on: [pull_request, push, workflow_dispatch]
permissions:
  contents: read
jobs:
  gate:
    uses: Daegu-Agent-Crew/artifact-gate/.github/workflows/artifact-gate.yml@main
    with:
      artifact_path: artifact.yaml   # 기본값 artifact.yaml
      upload_artifact: true          # 기본값 true
```

- 입력
  - `artifact_path`(기본 `artifact.yaml`) — 호출 저장소 루트 기준 선언 파일 경로
  - `upload_artifact`(기본 `true`) — `receipt.json`·`summary.md`를 `artifact-gate-receipt` 아티팩트로 업로드(14일 보관)
  - `fetch_depth`(기본 `0`) — `freshness.git_commit_time` 소스가 과거 커밋을 읽으려면 전체 이력이 필요합니다. 큰 저장소는 `1`로 줄이세요.
  - `sparse_checkout`(기본 빈 값) — 줄바꿈 구분 디렉터리 목록(cone 모드, 루트 파일은 항상 포함). 비우면 전체 체크아웃.
  - `gate_ref`(기본 빈 값) — 검사기(이 저장소) 체크아웃 ref·커밋을 직접 지정합니다. 비우면 이 재사용 워크플로가 실제 실행된 커밋(`job.workflow_sha`, 없으면 `job.workflow_ref`의 `@` 뒤)으로 고정됩니다. 어느 것도 없으면 기본 브랜치로 받지 않고 실패합니다(fail-closed).
- 동작: 호출 저장소 + 이 저장소(공개, 토큰 불필요, 호출 커밋으로 고정 체크아웃)를 체크아웃 → `python3 -m artifact_gate check "$artifact_path" --root . --out receipt.json --summary-md summary.md` → `summary.md`를 GitHub Step Summary에 출력(검사기 체크아웃 커밋`·`ref`·`source` 첫 줄) → `receipt.json`·`summary.md` 업로드 → 종료 코드로 PASS(0)/FAIL(1) 판정.
- 자체 CI: [`.github/workflows/ci.yml`](.github/workflows/ci.yml)이 `push`(main)·`pull_request`에서 Python 3.11·3.12로 `python3 -m unittest discover -s tests -t . -v`를 실행합니다.
- 참조: 선언(`artifact.yaml`)에 날짜·커밋 sha를 고정하지 않고 위 동적 선택을 쓰면 발행기(카드·뉴스 수집)가 돌 때마다 선언을 고칠 필요가 없습니다. 다만 발행기가 실제로 돌지 않으면 신선도·전달 검사가 정직하게 FAIL합니다. 같은 push가 띄운 배포가 끝나기 전에 검수하면 `url`은 `retry_delay_seconds`·`retry_on_status`·`retry_on_mismatch`로 잠깐 기다립니다(기본값 0 = 재시도 안 함).

## 테스트

```bash
python3 -m unittest discover -s tests -t . -v
# Ran 124 tests ... OK (2026-12-28)
```

- 4칸 각각 통과/실패, 0바이트 파일, 소프트 404(제목·한국어·빈 본문·JSON 오류)와 오탐 방지(긴 문서·숫자·SPA 셸·SVG), 타임아웃·연결 거부, 신선도 초과·미래 시각, 전달 누락·미머지 PR·워크플로 실패, `extensions` 슬롯 호환성(미구현 SKIPPED·플러그인 실패/예외가 v1 판정 불변), receipt/artifact JSON Schema 적합성, 종료 코드 0/1/2를 검증합니다.
- 동적 선택: `{{latest:...}}`/`{{latest_date:...}}` 해석·문법 검증, 최신 선택(`name`/`mtime`/`git_commit_time`), `files`·`freshness`의 `pick: latest`, 최신 커밋 자동 확인(`commit`/`workflow_run`)과 `details.resolved`의 `resolved_path`·`resolved_commit` 기록, `github_commit_time`, URL 재시도(`retry_on_status`/`retry_on_mismatch`)를 검증합니다.
- 워크플로 고정: `artifact-gate.yml`의 ref 해석 스텝을 bash로 실제 실행해 `gate_ref` 입력 > `job.workflow_sha` > `job.workflow_ref`(`@` 뒤) 순선위와 fail-closed, 체크아웃 스텝의 `ref:` 연결을 검증합니다(12건).
- 외부 네트워크 없이 로컬 목 HTTP 서버로만 돌아갑니다.

## 구조

```
artifact_gate/          CLI 패키지 (표준 라이브러리만)
  cli.py __main__.py    진입점, 인자, 종료 코드
  loader.py yamlmini.py 선언 로드·검증, 최소 YAML 서브셋 파서
  runner.py summary.py  receipt v1 조립, 텍스트/마크다운 요약
  extensions.py         확장 슬롯 실행 훅·레지스트리
  dynamic.py            동적 선택({{latest:...}}·glob 최신 선택) 해석
  checks/               files.py · url.py · freshness.py · delivery.py
schemas/                artifact.schema.json · receipt.schema.json
docs/schema-v1.md       스키마·플러그인 계약 문서
examples/               실제 제작물 2종 동적 선언 + 재현 안내
samples/                v1.0 첫 시범 검수(2026-12-27) 영수증·요약
tests/                  unittest 124건 + 경량 JSON Schema 검증기
.github/workflows/      ci.yml(자체 테스트 CI) · artifact-gate.yml(workflow_call 재사용 워크플로)
```

## 이번 1판의 범위 밖

- `extensions` 플러그인(`rubric_score`·`screenshot_diff` 등)은 슬롯·계약만 있고 구현체는 아직 없습니다.
- 글로벌 `latest` 선택은 파일명·mtime·git 커밋 시각 기준입니다(시맨틱 버전 비교 등은 없음).
