# 🛡️ artifact-gate 검수 영수증 — ai-agent-news

| 항목 | 값 |
|---|---|
| 판정 | **PASS** |
| 제목 | ai-agent-news — 매일의 AI (뉴스·그림책 아카이브) |
| 저장소 | `Daegu-Agent-Crew/ai-agent-news` |
| 공개 URL | https://daegu-agent-crew.github.io/ai-agent-news/archive.html |
| 유형 | B |
| 검수 시각 | 2026-12-27T22:51:15+09:00 |
| 게이트 | artifact-gate v1.0.0 · receipt schema v1.0 |
| 요약 | 4칸 중 PASS 4 · WARN 0 · FAIL 0 · 1486ms |

## 4칸 판정

| 칸 | 판정 | 요약 |
|---|---|---|
| files (파일 존재·크기) | **PASS** | 7/7 항목 통과 (파일 98개, 438,631B) |
| url (공개 URL) | **PASS** | 5/5 URL 통과 |
| freshness (신선도) | **PASS** | 3/3 소스 신선 (≤ 26h, 최장 22.9h) |
| delivery (전달 흔적) | **PASS** | 전달 증거 4/4 확인 (all) |

## 1. files — PASS

- 기준 루트: `.` · 항목 7/7 통과 · 파일 98개 · 438,631B

| 경로 | 종류 | 판정 | 바이트 | 메모 |
|---|---|---|---|---|
| `README.md` | 파일 | PASS | 2,830 | OK |
| `index.html` | 파일 | PASS | 724 | OK |
| `archive.html` | 파일 | PASS | 2,789 | OK |
| `context/records/2026-12-27-medical-advice-resistance.md` | 파일 | PASS | 3,237 | OK |
| `context/records/2026-12-27-things-mcp-beta.md` | 파일 | PASS | 3,294 | OK |
| `context/briefings/2026-12-27.md` | 파일 | PASS | 4,602 | OK |
| `context/records/2026-12-*.md` | glob (일치 92개 / 최소 10) | PASS | 421,155 | OK |

## 2. url — PASS

- 타임아웃 20s · 재시도 0 · 5/5 통과

| URL | HTTP | Content-Type | 바이트 | 판정 | 메모 |
|---|---|---|---|---|---|
| https://daegu-agent-crew.github.io/ai-agent-news/archive.html | 200 | text/html; charset=utf-8 | 2,789 | PASS | OK |
| https://daegu-agent-crew.github.io/ai-agent-news/index.html | 200 | text/html; charset=utf-8 | 724 | PASS | OK |
| https://daegu-agent-crew.github.io/ai-agent-news/archive-data.json | 200 | application/json; charset=utf-8 | 508,126 | PASS | OK |
| https://daegu-agent-crew.github.io/ai-agent-news/assets/news-digest-2026-12-27.png | 200 | image/png | 3,098,608 | PASS | OK |
| https://daegu-agent-crew.github.io/ai-agent-news/assets/future-digest-2026-12-27.png | 200 | image/png | 3,285,624 | PASS | OK |

## 3. freshness — PASS

- 기준: `max_age_hours` = 26 · mode = all · now = 2026-12-27T22:51:15+09:00 · 3/3 통과

| 유형 | 대상 | 타임스탬프 | 경과(h) | 판정 | 메모 |
|---|---|---|---|---|---|
| json_timestamp | `https://daegu-agent-crew.github.io/ai-agent-news/archive-data.json#/updatedAt` | 2026-12-27T12:50:18+00:00 | 1.02 | PASS | OK |
| filename_date | `context/records/2026-12-27-things-mcp-beta.md` | 2026-12-27T00:00:00+09:00 | 22.85 | PASS | OK |
| text_date | `context/briefings/2026-12-27.md` | 2026-12-27T21:49:00+09:00 | 1.04 | PASS | OK |

## 4. delivery — PASS

- mode = all · on_missing = FAIL · 4/4 확인

| 증거 | 판정 | 요약 | 메모 |
|---|---|---|---|
| commit | PASS | 커밋 1366b38 — docs: archive December 27 evening briefing @ main | OK |
| workflow_run | PASS | 워크플로 'Publish news and picture books' success (run 52111015688) | OK |
| remote_url | PASS | 원격 URL 200 (508,126B) — https://daegu-agent-crew.github.io/ai-agent-news/archive-data.json | OK |
| remote_url | PASS | 원격 URL 200 (4,602B) — https://raw.githubusercontent.com/Daegu-Agent-Crew/ai-agent-news/main/context/briefings/2026-12-27.md | OK |

## 확장 슬롯 (extensions)

| 이름 | 상태 | 플러그인 버전 | 메시지 |
|---|---|---|---|
| rubric_score | SKIPPED | — | 플러그인 'rubric_score'은(는) artifact-gate v1에 구현되어 있지 않습니다 |

## 실패·경고 항목 상세

- 없음 (4칸 모두 통과)
