# artifact-gate 스키마 문서 — v1.0

정식 1판(v1.0)의 고정 규격입니다. 두 JSON Schema 파일이 기계 검증용 정본입니다.

- 선언: [`schemas/artifact.schema.json`](../schemas/artifact.schema.json)
- 영수증: [`schemas/receipt.schema.json`](../schemas/receipt.schema.json)

버전 규칙: **v1대는 `schema_version: "1.0"` 고정**입니다. 새 플러그인 결과는 `extensions` 슬롯에만 쌓고 스키마를 바꾸지 않습니다(하위 호환). 필드를 깨는 변경은 2.0에서만 합니다.

---

## 1. artifact 선언 (`artifact.yaml` / `.yml` / `.json`)

### 최상위 필드

| 필드 | 필수 | 타입 | 설명 |
|---|---|---|---|
| `schema_version` | ✔ | `"1.0"` const | 문자열 `"1.0"` 고정 |
| `name` | ✔ | string | 제작물 식별자 (`^[a-z0-9][a-z0-9._-]*$`), `receipt.name` |
| `title` | | string | 사람이 읽는 제목 |
| `description` | | string | 설명 |
| `repo` | | `owner/name` | GitHub 저장소 |
| `artifact_type` | | `"A"\|"B"\|"C"\|"D"` | 제작물 4대 유형 |
| `url` | | http(s) URL | 대표 공개 URL (receipt `artifact_url`) |
| `checks` | ✔ | object | 필수 4칸 `files`, `url`, `freshness`, `delivery` 모두 필요. 모르는 키 불가 |
| `extensions` | | object | 플러그인 이름 → `{enabled: bool, params?: object}` |

### `checks.files`

```yaml
files:
  root: "."               # 선택. 선언 파일 기준 상대 루트 (CLI --root 우선)
  items:                  # 1개 이상
    - path: index.html    # 필수. 파일 경로 또는 glob 패턴
      glob: false         # true면 path를 glob으로 해석 (기본 false)
      pick: latest        # 선택. glob: true와 함께 — 일치 파일 중 최신 하나만 검사
      by: name            # 선택. 최신 기준 name(기본)|mtime|git_commit_time
      min_bytes: 1        # 기본 1 → 0바이트 파일 차단
      max_bytes: 1048576  # 선택
      min_count: 1        # glob 항목의 최소 일치 파일 수 (glob일 때만)
      must_contain: "</html>"   # 문자열 또는 문자열 목록. {{latest:...}} 자리표시자 가능
      sha256: "<64자리 hex>"    # 선택
```

- 각 일치 파일에 `min_bytes`·`max_bytes`·`must_contain`·`sha256`을 적용합니다. `pick: latest`면 그 중 `resolved_path` 하나만 검사합니다.
- 판정: 모든 항목 통과 → `PASS`, 하나라도 실패 → `FAIL`. `details.resolved`에 선택된 파일 경로가 남습니다.

### `checks.url`

```yaml
url:
  timeout_seconds: 15     # 기본 15, > 0
  retries: 0              # 시간 초과·네트워크 오류·5xx(·retry_on_status·retry_on_mismatch)에 한해 재시도
  retry_delay_seconds: 0  # 선택. 재시도 사이 대기(초). 배포 반영 대기용
  retry_on_status: [404]  # 선택. 이 HTTP 상태도 재시도(배포 직후 새 파일 404 대응)
  retry_on_mismatch: true # 선택. 기본 false. 본문 검사(문구·Content-Type·크기) 실패도 재시도
  user_agent: "..."       # 선택
  urls:                   # 1개 이상
    - url: https://...    # 필수, http(s)
      expect_status: 200  # 기본 200
      min_bytes: 1        # 기본 1 (빈 본문 차단)
      max_bytes: ...      # 선택
      content_type: text/html      # 응답 Content-Type이 이 값으로 시작
      must_contain: "..."          # 문자열 또는 목록
      must_not_contain: ["..."]    # 목록
      soft_error_check: true       # 기본 true
```

소프트 404 판별(`soft_error_check: true`)은 응답이 텍스트 계열(`text/*`, `*html*`, `*json*`, `*xml*`)일 때만 동작합니다.

1. 본문이 비었거나 공백뿐이면 → `빈 본문`
2. `<title>`에 `404` / `Not Found` / `찾을 수 없` / `존재하지 않` / 일본어 오류 문구 → `소프트 에러 제목`
3. 가시 텍스트가 2000자 이하이면 `404 not found`, `not found`, `page not found`, `file not found`, `error 404`, `404 error`, `http 404`, `찾을 수 없음`, `페이지를 찾을 수 없`, `존재하지 않는 페이지` 등의 문구와 **단독 토큰 `404`**(앞뒤가 숫자·점이 아님) → `소프트 에러 문구`
4. 가시 텍스트가 2000자 초과인 긴 문서는 제목과 **문서 첫 200자**만 검사(기사 본문 속 `404` 언급 오탐 방지)
5. 가시 텍스트가 없는 SPA 셸, 이미지(`image/*`), `octet-stream`, PDF는 검사하지 않음

타임아웃·연결 실패·DNS 실패는 예외로 죽지 않고 해당 URL 실패(`시간 초과`, `요청 실패: …`)로 기록합니다.

### `checks.freshness`

```yaml
freshness:
  max_age_hours: 72       # 필수, > 0
  mode: all               # all(기본, 모든 소스) | newest(하나라도 신선)
  sources:                # 1개 이상
    - {type: file_mtime, path: report.json}
    - {type: filename_date, path: card-20261227.png, timezone: "+09:00"}
    - {type: json_timestamp, url: "https://.../archive-data.json", pointer: "/updatedAt"}
    - {type: json_timestamp, path: local.json, pointer: "/updatedAt"}
    - {type: text_date, path: brief.md, regex: '^발행시각:\s*(\S+)$', format: "%Y-%m-%d %H:%M", timezone: "+09:00"}
    - {type: git_commit_time, path: cards/card.png}   # path 생략 시 HEAD
```

| type | 필드 | 시간 해석 |
|---|---|---|
| `file_mtime` | `path`, `glob?`, `pick?`, `by?` | 파일 수정 시각(UTC epoch) |
| `filename_date` | `path`, `timezone?`, `glob?`, `pick?`, `by?` | 파일명의 `YYYY-MM-DD` 또는 `YYYYMMDD`를 그 날 00:00으로 |
| `json_timestamp` | `path` **xor** `url`, `pointer?`, `timezone?`, `glob?`(path만), `pick?`, `by?` | JSON 포인터 값이 ISO 8601 문자열 또는 epoch 숫자 |
| `text_date` | `path`, `regex`(그룹 1 우선), `format?`, `timezone?`, `glob?`, `pick?`, `by?` | 정규식 캡처를 `format`(strptime) 또는 ISO로 |
| `git_commit_time` | `path?`, `glob?`, `pick?`, `by?` | `git -C <root> log -1 --format=%cI -- <path>` (로컬 이력 필요) |
| `github_commit_time` | `repo`, `path?`, `branch?`, `glob?`, `pick?`, `by?` | GitHub API `GET /repos/{repo}/commits?path=…`의 커밋 시각 (shallow 체크아웃에서도 동작) |

- **glob 최신 선택**: 어느 소스든 `glob: true`를 주면 `path`를 glob 패턴으로 보고 일치하는 파일 중 가장 최신 하나를 자동 선택합니다(`pick: latest`는 기본값과 같은 의미의 명시적 표기). `by`는 `name`(기본, 파일명 자연 정렬 — 날짜가 박힌 이름에 적합) · `mtime` · `git_commit_time`입니다. `github_commit_time`은 로컬에서 최신 파일을 고른 뒤 그 경로의 커밋 시각을 API로 봅니다.
- 선택된 파일·커밋은 각 소스 결과의 `resolved_path` / `resolved_commit`(40자리 SHA)에 남고, `details.resolved`에도 모아집니다.
- 경과 시간 `age = now - timestamp`(시간). `age > max_age_hours` → 실패, `now`보다 5분 넘게 미래 → 실패.
- 시간대 없는 값은 `timezone` → 없으면 `now`의 시간대 → 로컬 순으로 적용.
- `json_timestamp`의 `url`은 `updatedAt` 같은 공개 JSON 타임스탬프를 읽습니다. `path`·`url` 둘 다 있거나 둘 다 없으면 선언 오류(종료 코드 2).

### `checks.delivery`

```yaml
delivery:
  mode: all               # all(기본) | any
  on_missing: FAIL        # FAIL(기본) | WARN
  evidence:               # 1개 이상
    - {type: commit, repo: o/r, sha: "<sha>", branch: main, path: index.html, message_contains: "발행"}
    - {type: commit, repo: o/r, branch: main, path: "cards/card-*.png"}   # sha 생략 → 최신 커밋 자동 선택
    - {type: pr, repo: o/r, number: 7, require_merged: true, path: cards/x.png}
    - {type: workflow_run, repo: o/r, workflow: "pages build and deployment", branch: main, conclusion: success}
    - {type: workflow_run, repo: o/r, workflow: "pages build and deployment", sha: HEAD, conclusion: success}
    - {type: log_file, path: deploy.log, must_contain: "delivered", regex: "..."}
    - {type: manifest, path: manifest.json, pointer: "/delivery/done", equals: true}
    - {type: remote_url, url: https://..., must_contain: "...", min_bytes: 1}
```

| type | 확인 내용 |
|---|---|
| `commit` | GitHub API로 커밋 존재 → `path`(glob 가능)가 바뀐 파일 목록에 포함 → `message_contains` → `branch`(compare API `identical`/`behind`). `sha`를 생략하거나 `HEAD`/`latest`로 쓰면 `branch`(기본 브랜치)의 최신 커밋 중 `path`(glob)를 바꾼 커밋을 자동 선택합니다(`details.resolved[].resolved_commit`, `resolved_path`에 기록). |
| `pr` | PR 조회, `require_merged`(기본 true)면 `merged: true`여야 함, `path`면 PR 파일 목록 |
| `workflow_run` | `GET /repos/{repo}/actions/runs`에서 `name == workflow`, `status == completed`, `conclusion == conclusion`(기본 `success`), `sha`가 있으면 `head_sha` 일치. `branch`면 그 브랜치 실행만, `sha: HEAD`/`latest`면 branch 최신 커밋의 실행만 봅니다. |
| `log_file` | 루트 기준 로그 파일 존재·0바이트 아님·`must_contain`·`regex` |
| `manifest` | 루트 기준 JSON을 읽어 JSON 포인터 값 확인, `equals`가 있으면 일치, 없으면 비어 있지 않아야 함 |
| `remote_url` | HTTP GET 200·본문 크기·`must_contain` (`url`·`must_contain`에 `{{latest:...}}` 자리표시자 가능) |

- `mode: all`은 모든 증거 통과, `any`는 하나 이상이면 통과.
- 통과하지 못하면 결과는 `on_missing` 값(`FAIL` 또는 `WARN`)입니다.
- GitHub API 인증: `ARTIFACT_GATE_GITHUB_TOKEN` 또는 `GITHUB_TOKEN` 환경변수에 실제 토큰(`ghp_`·`github_pat_` 등)이 있으면 `Authorization: Bearer`. 공개 저장소는 토큰 없이 조회하고, 401/403이면 토큰 없이 고쳐 보고, 그래도 안 되면(기본 API 주소일 때만) `gh api` CLI로 폴백합니다.

### 동적 자리표시자 (v1.1.0, 선택)

선언의 문자열 값 어디에나(파일·URL·전달 증거) `{{...}}` 자리표시자를 쓸 수 있습니다(YAML에서는 따옴표로 감쌀 것).

| 자리표시자 | 해석 |
|---|---|
| `{{latest:GLOB}}` | 기준 루트에서 GLOB과 일치하는 가장 최신 파일의 상대 경로 |
| `{{latest_date:GLOB}}` | 같은 최신 파일 이름에서 뽑은 날짜(`YYYY-MM-DD`) |
| `{{latest:GLOB|mtime}}` · `|git_commit_time` | 최신 기준을 mtime·git 커밋 시각으로 변경(기본 `name`, 파일명 자연 정렬) |

- 자리표시자는 각 칸을 실행하기 직전에 해석하고, 해석 결과를 `details.dynamic`(자리표시자 → 값)에 기록합니다.
- 해석할 파일이 없으면 그 칸은 FAIL(`동적 값 해석 실패: 패턴과 일치하는 파일 없음: ...`)합니다. 문법 오류는 입력 오류(종료 코드 2)입니다.
- 실제로 선택된 파일·커밋은 `details.resolved` 배열에 `resolved_path`·`resolved_commit`으로 남습니다(워크플로 실행이면 `run_id`). `receipt.json` v1.0 필수 키 구조는 그대로입니다(`details`는 자유형 객체).

### `extensions`

```yaml
extensions:
  screenshot_diff:
    enabled: true
    params: {baseline: "a.png", candidate: "b.png"}
```

`enabled: false` → `SKIPPED`(`reason: disabled`), 구현 안 된 플러그인 → `SKIPPED`(`reason: not_implemented`).

---

## 2. receipt v1.0 고정 스키마 (`receipt.json`)

### 최상위 (모르는 키 불가)

| 필드 | 필수 | 타입 | 설명 |
|---|---|---|---|
| `schema_version` | ✔ | `"1.0"` const | 고정 |
| `gate_version` | ✔ | string | 예: `"1.0.0"` |
| `generated_at` | ✔ | date-time | 검수 기준 시각(ISO 8601, 오프셋 포함) |
| `name` | ✔ | string | 선언의 `name` |
| `title` · `repo` · `artifact_url` · `artifact_type` | | string\|null / enum\|null | 선언 값 그대로 |
| `status` | ✔ | `PASS \| FAIL \| WARN` | 4칸 중 가장 나쁜 값. **extensions는 영향 없음** |
| `summary` | ✔ | object | `{total: 4, passed, warned, failed, duration_ms}` |
| `checks` | ✔ | object | `files`, `url`, `freshness`, `delivery` 4개 필수, 다른 키 불가 |
| `extensions` | ✔ | object | 플러그인 이름 → `extensionResult` (0개면 `{}`) |

### `checkResult` (4칸 각각)

```json
{
  "status": "PASS | FAIL | WARN",
  "message": "사람이 읽는 한 줄 요약",
  "checked_at": "2026-12-27T22:51:11+09:00",
  "duration_ms": 12,
  "details": { "...": "검사별 자유형 상세" }
}
```

`details`의 대표 구조:

- `files`: `{root, total, passed, failed, file_count, total_bytes, items[], resolved?}` — item: `{path, glob, status, bytes, matched_count?, matched?, pick?, by?, resolved_path?, problems[]}`; `resolved`: `[{source, pattern, by, resolved_path}]`
- `url`: `{timeout_seconds, retries, retry_delay_seconds?, retry_on_status?, retry_on_mismatch?, total, passed, failed, results[]}` — result: `{url, status, http_status, content_type, bytes, elapsed_ms, attempts, problems[]}`
- `freshness`: `{max_age_hours, mode, now, total, passed, failed, sources[], resolved?}` — source: `{type, target, timestamp, age_hours, max_age_hours, status, problems[], pattern?, by?, resolved_path?, resolved_commit?}`; `resolved`: `[{source, type, pattern?, by?, resolved_path?, resolved_commit?}]`
- `delivery`: `{mode, on_missing, total, passed, failed, evidence[], resolved?}` — evidence: `{type, status, summary, detail, problems[]}` (`detail`에 `sha`, `resolved`, `branch`, `requested_path`, `resolved_path`, `scanned_commits`, `run_id` 등); `resolved`: `[{source, type, resolved_commit?, resolved_path?, branch?, run_id?, resolved_from}]`
- 어느 칸이든 자리표시자를 썼으면 `dynamic`: `{"{{latest:...}}": "해석값", ...}`가 함께 들어갑니다.

### `extensionResult`

```json
{
  "status": "PASS | FAIL | WARN | SKIPPED",
  "plugin_version": "0.1.0 | null",
  "message": "플러그인 결과 메시지",
  "details": { "...": "플러그인 자유형" }
}
```

`extensions` 오브젝트는 `additionalProperties: extensionResult`라서 `screenshot_diff` · `character_sheet` · `rubric_score` · `delivery_webhook` 같은 새 플러그인 결과를 **스키마 변경 없이** 끼워 넣습니다.

### 판정·종료 코드

| receipt.status | 종료 코드 |
|---|---|
| `PASS` | 0 |
| `WARN` | 0 (경고는 stdout에 `[WARN]`로 표시) |
| `FAIL` | 1 (CI 차단) |
| — (입력 오류: 선언 파일 없음·파싱 실패·검증 실패·`--root` 없음·`--now` 오류·플러그인 모듈 오류) | 2 (stderr `artifact-gate: 입력 오류 — …`) |

`summary.total`은 항상 4이고 `passed + warned + failed = 4`입니다. `--now`를 주지 않으면 현재 시각(`generated_at`)으로 계산합니다.

---

## 3. 확장 플러그인 계약

- 입력: `ExtensionContext(name, params, artifact, root, now)` — `artifact`는 선언 dict 전체, `root`는 기준 루트 `Path`.
- 반환: `{"status": "PASS|FAIL|WARN|SKIPPED", "message": str, "details": dict, "plugin_version": str|None}` (`plugin_version` 생략 가능).
- 등록: `artifact_gate.extensions.register_plugin(name, func)` 또는 CLI `--plugin-module file.py`의 `register(registry)` 함수.
- 플러그인이 예외를 던지거나 반환 형식이 틀리면 `status: FAIL`, `message: "플러그인 '…' 실행 오류: …"`로 기록하고 **4칸 판정과 종료 코드는 바꾸지 않습니다**.
- v1에서는 플러그인 결과가 최상위 `status`에 영향을 주지 않습니다(고정 규칙). 차단이 필요한 플러그인은 2.0에서 별도 규칙으로 다룹니다.
