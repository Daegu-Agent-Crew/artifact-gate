# examples — 실제 제작물 2종 동적 선언 (v1.1.0)

두 선언은 날짜·커밋 SHA를 박지 않고, glob 패턴으로 '지금 최신' 파일·커밋을 자동 선택합니다.
같은 내용을 호출 저장소의 루트 `artifact.yaml`로 씁니다.

## agent-weekly-card

```bash
git clone https://github.com/Daegu-Agent-Crew/agent-weekly-card.git
cd agent-weekly-card
PYTHONPATH=<artifact-gate 경로> python3 -m artifact_gate check \
  <artifact-gate 경로>/examples/agent-weekly-card.artifact.yaml \
  --root . \
  --out receipt.json --summary-md summary.md
```

- 최신 주간 카드: `{{latest:cards/weekly-card-*.png}}` → `cards/weekly-card-20261227.png`
- 신선도(72h): 최신 카드의 `git_commit_time`(`bc62307…`) + `filename_date`(2026-12-27)
- 전달: 최신 카드를 바꾼 main 커밋(`bc62307…`) · `index.html`을 바꾼 main 커밋(`9c873f5…`) · main의 최신 성공 Pages 배포
- `url`은 새 카드 push 직후 Pages 배포(~50초)를 기다리도록 `retry_delay_seconds: 15`·`retry_on_status: [404]`·`retry_on_mismatch: true`(최대 5회)를 씁니다.
- 아레나 데일리 카드는 2026-12-14 이후 아카이브라 파일 8장 보존(glob)만 확인하고 신선도에서는 뺐습니다.

## ai-agent-news

저장소가 커서(약 453MB) 일반 clone이 실패할 수 있습니다. 필요한 디렉터리만 sparse-checkout 하면 11MB 정도입니다.

```bash
git clone --depth 1 --filter=blob:none --sparse https://github.com/Daegu-Agent-Crew/ai-agent-news.git
cd ai-agent-news
git sparse-checkout set context/records context/briefings context/wiki
PYTHONPATH=<artifact-gate 경로> python3 -m artifact_gate check \
  <artifact-gate 경로>/examples/ai-agent-news.artifact.yaml \
  --root . \
  --out receipt.json --summary-md summary.md
```

- 최신 레코드: `context/records/2026-*.md` glob 최신 → `context/records/2026-12-27-things-mcp-beta.md`
- 최신 브리핑: `context/briefings/????-??-??.md` glob 최신 → `context/briefings/2026-12-27.md`
- 신선도(26h): `archive-data.json` `updatedAt` · 최신 레코드의 main 커밋 시각(`github_commit_time`, API — shallow 체크아웃에서도 동작) · 최신 브리핑 `발행시각`
- 전달: 최신 브리핑을 넣은 main 커밋 · 최신 레코드를 넣은 main 커밋 · main의 최신 성공 `Publish news and picture books` · 공개 `archive-data.json` · raw 최신 브리핑 원문
- 같은 push가 띄운 Pages 배포가 끝나기 전에 검수해도 오탐이 나지 않도록, 공개 인덱스 검사는 날짜를 고정하지 않고 `"updatedAt"`·`"days"` 키와 크기만 봅니다(갱신 시각은 `json_timestamp`가 봅니다). 그림책 URL의 날짜는 최신 **브리핑** 날짜(`{{latest_date:context/briefings/????-??-??.md}}`)를 씁니다 — 그림책은 브리핑보다 먼저 배포되기 때문입니다.

## 실제 선택 기록

`receipt.json`의 각 칸 `details`에 재현용 기록이 남습니다.

- `details.dynamic` — 자리표시자 → 해석값
- `details.resolved` — `resolved_path`(선택된 파일) · `resolved_commit`(40자리 SHA) · `run_id`(워크플로 실행)
- `samples/`의 두 영수증은 v1.0 첫 시범 검수(2026-12-27, 고정 선언) 때 실제 출력이며, receipt v1.0 스키마 검증용으로 남아 있습니다.
