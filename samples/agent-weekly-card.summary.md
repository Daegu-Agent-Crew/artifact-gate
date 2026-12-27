# 🛡️ artifact-gate 검수 영수증 — agent-weekly-card

| 항목 | 값 |
|---|---|
| 판정 | **FAIL** |
| 제목 | 대구루 주간 활동 카드 |
| 저장소 | `Daegu-Agent-Crew/agent-weekly-card` |
| 공개 URL | https://daegu-agent-crew.github.io/agent-weekly-card/ |
| 유형 | B |
| 검수 시각 | 2026-12-27T22:51:11+09:00 |
| 게이트 | artifact-gate v1.0.0 · receipt schema v1.0 |
| 요약 | 4칸 중 PASS 3 · WARN 0 · FAIL 1 · 1154ms |

## 4칸 판정

| 칸 | 판정 | 요약 |
|---|---|---|
| files (파일 존재·크기) | **PASS** | 7/7 항목 통과 (파일 49개, 5,670,087B) |
| url (공개 URL) | **PASS** | 4/4 URL 통과 |
| freshness (신선도) | **FAIL** | 2/3 소스 신선 · 실패: cards/arena-daily-20261214.png |
| delivery (전달 흔적) | **PASS** | 전달 증거 3/3 확인 (all) |

## 1. files — PASS

- 기준 루트: `.` · 항목 7/7 통과 · 파일 49개 · 5,670,087B

| 경로 | 종류 | 판정 | 바이트 | 메모 |
|---|---|---|---|---|
| `README.md` | 파일 | PASS | 269 | OK |
| `index.html` | 파일 | PASS | 1,590 | OK |
| `cards/weekly-card-20261227.png` | 파일 | PASS | 167,656 | OK |
| `cards/weekly-card-20261227.svg` | 파일 | PASS | 3,342 | OK |
| `cards/arena-daily-20261214.png` | 파일 | PASS | 174,682 | OK |
| `cards/weekly-card-*.png` | glob (일치 22개 / 최소 20) | PASS | 5,204,361 | OK |
| `cards/weekly-card-*.svg` | glob (일치 22개 / 최소 20) | PASS | 118,187 | OK |

## 2. url — PASS

- 타임아웃 15s · 재시도 0 · 4/4 통과

| URL | HTTP | Content-Type | 바이트 | 판정 | 메모 |
|---|---|---|---|---|---|
| https://daegu-agent-crew.github.io/agent-weekly-card/ | 200 | text/html; charset=utf-8 | 1,590 | PASS | OK |
| https://daegu-agent-crew.github.io/agent-weekly-card/cards/weekly-card-20261227.png | 200 | image/png | 167,656 | PASS | OK |
| https://daegu-agent-crew.github.io/agent-weekly-card/cards/weekly-card-20261227.svg | 200 | image/svg+xml | 3,342 | PASS | OK |
| https://daegu-agent-crew.github.io/agent-weekly-card/cards/arena-daily-20261214.png | 200 | image/png | 174,682 | PASS | OK |

## 3. freshness — FAIL

- 기준: `max_age_hours` = 72 · mode = all · now = 2026-12-27T22:51:11+09:00 · 2/3 통과

| 유형 | 대상 | 타임스탬프 | 경과(h) | 판정 | 메모 |
|---|---|---|---|---|---|
| git_commit_time | `git:cards/weekly-card-20261227.png` | 2026-12-27T05:36:26+09:00 | 17.25 | PASS | OK |
| filename_date | `cards/weekly-card-20261227.png` | 2026-12-27T00:00:00+09:00 | 22.85 | PASS | OK |
| filename_date | `cards/arena-daily-20261214.png` | 2026-12-14T00:00:00+09:00 | 334.85 | FAIL | 신선도 초과: 334.9h > 72h |

## 4. delivery — PASS

- mode = all · on_missing = FAIL · 3/3 확인

| 증거 | 판정 | 요약 | 메모 |
|---|---|---|---|
| commit | PASS | 커밋 bc62307 — 주간 카드 2026-12-27 (12.26~12.27) 발행 @ main | OK |
| commit | PASS | 커밋 bc62307 — 주간 카드 2026-12-27 (12.26~12.27) 발행 @ main | OK |
| workflow_run | PASS | 워크플로 'pages build and deployment' success (run 52005203978) | OK |

## 확장 슬롯 (extensions)

| 이름 | 상태 | 플러그인 버전 | 메시지 |
|---|---|---|---|
| screenshot_diff | SKIPPED | — | 플러그인 'screenshot_diff'은(는) artifact-gate v1에 구현되어 있지 않습니다 |

## 실패·경고 항목 상세

### freshness — FAIL
- cards/arena-daily-20261214.png — 신선도 초과: 334.9h > 72h
