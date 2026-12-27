# examples — 실제 제작물 2종 시범 검수 재현

두 선언은 2026-12-27 KST 시점의 실제 운영 저장소 `main`을 기준으로 만들었고, 아래 명령으로 `samples/`의 영수증을 실제로 생성했습니다. 대상 저장소는 읽기만 합니다.

## agent-weekly-card

```bash
git clone --depth 1 https://github.com/Daegu-Agent-Crew/agent-weekly-card.git
cd agent-weekly-card        # 기준 커밋 bc62307
PYTHONPATH=<artifact-gate 경로> python3 -m artifact_gate check \
  <artifact-gate 경로>/examples/agent-weekly-card.artifact.yaml \
  --root . \
  --out <artifact-gate 경로>/samples/agent-weekly-card.receipt.json \
  --summary-md <artifact-gate 경로>/samples/agent-weekly-card.summary.md
```

- 2026-12-27 22:51 KST 실행 결과: **FAIL** (files PASS · url PASS · freshness **FAIL** · delivery PASS · `screenshot_diff` SKIPPED)
- 잡힌 문제: `index.html`의 아레나 데일리 카드 섹션 최신 카드 `cards/arena-daily-20261214.png`가 2026-12-14 기준 → 334.9h 전, `max_age_hours: 72` 초과. 최신 주간 카드(`weekly-card-20261227`) 자체는 커밋 17.25h·파일명 날짜 22.85h로 신선합니다.
- `freshness`의 아레나 데일리 소스는 페이지가 실제로 게시 중인 섹션이라 일부러 빼지 않고 포함했습니다.

## ai-agent-news

저장소가 커서(약 453MB) 일반 clone이 HTTP 413으로 실패할 수 있습니다. 필요한 디렉터리만 sparse-checkout 하면 11MB 정도로 검수됩니다. `files` 검사가 참조하는 `README.md`·`index.html`·`archive.html`은 루트 파일이라 기본 포함됩니다.

```bash
git clone --depth 1 --filter=blob:none --sparse https://github.com/Daegu-Agent-Crew/ai-agent-news.git
cd ai-agent-news            # 기준 커밋 1366b38
git sparse-checkout set context/records context/briefings context/wiki
PYTHONPATH=<artifact-gate 경로> python3 -m artifact_gate check \
  <artifact-gate 경로>/examples/ai-agent-news.artifact.yaml \
  --root . \
  --out <artifact-gate 경로>/samples/ai-agent-news.receipt.json \
  --summary-md <artifact-gate 경로>/samples/ai-agent-news.summary.md
```

- 2026-12-27 22:51 KST 실행 결과: **PASS** (files · url · freshness · delivery 4칸 모두 PASS, `rubric_score` SKIPPED)
- 신선도 3/3: `archive-data.json` `updatedAt` 1.02h · 파일명 날짜 22.85h · 브리핑 `발행시각` 1.04h (≤ 26h)
- 전달 증거 4/4: 커밋 `1366b38`(main) · `Publish news and picture books` 성공 run `52111015688` · 공개 `archive-data.json` · 브리핑 원문

> 재실행 시점이 바뀌면 신선도·전달 증거(최신 커밋/run)와 URL 응답 내용이 달라져 판정이 달라질 수 있습니다. `samples/`는 2026-12-27 22:51 KST 실행 당시의 실제 출력 그대로입니다.
