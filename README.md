# FICC News Crawler (NewsCrawlerMB)

증권사 FICC 트레이딩 데스크 관점에서 **중장기 트레이딩 재료**와 **비즈니스 인사이트**를 데일리 모니터링하는 뉴스 파이프라인입니다. 당장 화제가 된 뉴스만 추적하는 것이 아니라, 평소 조용한 이슈를 꾸준히 수집해 시장 화두로 부상했을 때 빠르게 대응할 수 있도록 설계했습니다.

---

## 프로젝트 구조

```
NewsCrawlerMB/
└── NewsCrawlerMB/                 # 앱 루트 (실행 cwd)
    ├── main.py                    # 진입점 (BLAS env + pipeline 호출)
    ├── run_daily.bat              # Windows 스케줄러용
    ├── requirements.txt
    ├── .env.example
    ├── config/
    │   ├── query.json             # 카테고리별 검색 키워드
    │   ├── press.json             # 허용 언론사 도메인
    │   ├── priority_press.json    # 언론사 가점
    │   └── noise_keyword.json     # 제목 노이즈 키워드
    ├── logs/
    │   └── log_YYYY-MM-DD.txt
    ├── results/
    │   └── YYYY-MM-DD/
    │       ├── 01_search_raw.json
    │       ├── 02_hard_filtered.json
    │       ├── 03_title_deduped.json
    │       ├── 04_article_text_saved.json
    │       ├── 05_body_deduped.json
    │       ├── 05_body_dedupe_shadow.json
    │       ├── dedupe_review.json
    │       ├── 06_ai_sorted.json
    │       ├── 07_scored.json
    │       ├── 08_bonus_scored.json
    │       ├── 09_top3_selected.json
    │       ├── selection_review.json
    │       ├── 10_ai_summarized.json
    │       ├── 11_telegram_payload.json
    │       └── ai_usage.json
    ├── tests/
    │   ├── test_formatter.py
    │   ├── test_scoring.py
    │   └── test_telegram.py
    └── news_crawler/
        ├── pipeline.py            # 11단계 오케스트레이션
        ├── settings.py            # .env 기반 실행 설정
        ├── models.py              # Article 데이터 모델
        ├── logger.py              # 단계별 로깅
        ├── storage.py             # results JSON 저장
        ├── prompts.py             # AI 정렬/요약 프롬프트
        ├── admin/                 # 로컬 품질 리뷰 HTML UI
        ├── eval/                  # review JSON 생성 · threshold sweep
        ├── ai/
        │   ├── client.py          # OpenAI 호출 + 일일 예산
        │   ├── sort.py            # Step 6 AI 정렬
        │   └── summary.py         # Step 10 AI 요약
        ├── steps/
        │   ├── search.py          # Step 1
        │   ├── hard_filter.py     # Step 2
        │   ├── dedupe.py          # Step 3 제목 중복 제거
        │   ├── body_fetcher.py    # Step 4
        │   ├── body_dedupe.py     # Step 5 live + shadow
        │   ├── scoring.py         # Step 7/8
        │   └── top_select.py      # Step 9
        └── output/
            ├── formatter.py       # Step 11 메시지 포맷
            └── telegram_sender.py # 텔레그램 전송
```

---

## 빠른 시작

### 1. 의존성 설치

```bash
cd NewsCrawlerMB\NewsCrawlerMB
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 2. 환경변수 설정

`.env.example`을 복사해 `.env`를 만들고 값을 입력합니다.

```bash
copy .env.example .env
```

필수 항목: `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET`, `OPENAI_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`

### 3. 실행

```bash
python main.py                  # 기본 실행 (텔레그램 전송)
python main.py --dry-run        # 메시지 콘솔 출력만
python main.py --no-telegram    # 텔레그램 전송 스킵
python main.py --from-step 5    # 04_article_text_saved.json 로드 후 Step 5부터 재개
```

---

## 파이프라인 (11단계)

`news_crawler.pipeline` (`main.py` 경유)이 아래 순서로 오케스트레이션합니다.

| Step | 모듈 | 설명 |
|------|------|------|
| 1 | `news_crawler.steps.search` | `config/query.json` 키워드로 네이버 뉴스 검색. description 미저장, 링크 1차 중복 제거 |
| 2 | `news_crawler.steps.hard_filter` | 허용 언론사, 노이즈 키워드, 빈 제목/링크, 광고·포토·영상 기사 제거 |
| 3 | `news_crawler.steps.dedupe` | 제목 기준 SequenceMatcher + Jaccard 중복 제거 |
| 4 | `news_crawler.steps.body_fetcher` | trafilatura 원문 추출 (`failed` / `low quality` 표시) |
| 5 | `news_crawler.steps.body_dedupe` | Live: SHA256 exact → TF-IDF 중복 drop → `05_body_deduped.json`. Shadow(병렬): 낮은 threshold 후보만 마킹 → `05_body_dedupe_shadow.json` + `dedupe_review.json` |
| 6 | `news_crawler.ai.sort` | 카테고리별 batch AI 정렬 (제목만 전달) |
| 7 | `news_crawler.steps.scoring` | 카테고리별 AI 순위를 **1~100 퍼센타일** `base_score`로 부여 (N과 무관) |
| 8 | `news_crawler.steps.scoring` | `priority_press`(1~5) × `PRIORITY_PRESS_BONUS_WEIGHT`(기본 3) → `bonus_score` 합산·재정렬. 동점은 `ai_rank`→`search_order` |
| 9 | `news_crawler.steps.top_select` | 카테고리별 Top 3 선정 (최대 21건) → `selection_review.json` |
| 10 | `news_crawler.ai.summary` | AI 3문장 요약 (실패 시 본문 첫 문장 최대 100자+`...` fallback 또는 `[]`) |
| 11 | `news_crawler.output.formatter` + `telegram_sender` | 텔레그램 메시지 생성 및 전송 |

### 설계 원칙

- **AI 호출은 Step 6, 10에서만** 발생합니다.
- AI 정렬: 카테고리당 최대 1회 batch 호출 (기사 1건이면 AI 미호출, rank=1)
- AI 요약: Top3 선정 후 최대 21건만, 기사당 1회 논리 호출 (`OPENAI_MAX_RETRIES` 내 429/5xx 백오프 재시도)
- OpenAI 요청 pacing: `OPENAI_MIN_INTERVAL_SEC` 간격 + `Retry-After`/exponential backoff. `insufficient_quota`는 재시도하지 않음
- 일일 AI 예산(최소 안전장치): `MAX_DAILY_AI_CALLS`(논리 요청 성공·최종 실패 1회당 1), `MAX_DAILY_AI_TOTAL_TOKENS`(성공 응답의 실제 usage만 합산). 중간 429 재시도는 CALLS에 미차감
- 쿼리/기사/AI 요청 실패가 전체 실행을 중단하지 않습니다.

---

## 로그 및 중간 결과

### 로그 (`logs/log_YYYY-MM-DD.txt`)

각 단계별로 입력/출력/제거/오류 건수와 주요 예외를 기록합니다. 콘솔에도 동일하게 출력됩니다.

### 결과 JSON (`results/YYYY-MM-DD/`)

단계별 스냅샷이 저장됩니다.

```text
01_search_raw.json
02_hard_filtered.json
03_title_deduped.json
04_article_text_saved.json
05_body_deduped.json
05_body_dedupe_shadow.json
dedupe_review.json
06_ai_sorted.json
07_scored.json
08_bonus_scored.json
09_top3_selected.json
selection_review.json
10_ai_summarized.json
11_telegram_payload.json
ai_usage.json
```

### Article 필드

```json
{
  "article_id": "A001",
  "date": "2026-07-10",
  "category": "채권/금리",
  "query": "KTB 금리",
  "title": "...",
  "press": "...",
  "source_domain": "...",
  "link": "...",
  "title_seq_score": null,
  "title_jacc_score": null,
  "body_seq_score": null,
  "body_jacc_score": null,
  "ai_rank": null,
  "base_score": null,
  "bonus_score": null,
  "final_score": null,
  "body": null,
  "ai_summary": [],
  "body_hash": null,
  "body_tfidf_score": null,
  "duplicate_of": null,
  "drop": false,
  "drop_reason": null,
  "drop_candidate": false,
  "drop_reason_candidate": null,
  "duplicate_of_candidate": null
}
```

---

## 품질 리뷰 (중복 제거 · 중요 선별)

매일 파이프라인이 `dedupe_review.json` / `selection_review.json`을 생성합니다.

### 관리자 페이지 활용 매뉴얼

로컬 HTML UI로 `dedupe_review.json` / `selection_review.json`을 비교·라벨·저장합니다.  
**실서비스(텔레그램)를 바꾸지 않습니다.** 사람이 표본을 보고 threshold·prompts·config를 고치기 위한 QA 도구입니다.

- 외부 공개·인증 없음 — 앱 루트 `results/`만 읽기·쓰기
- 전량 라벨 불필요 — 의심 표본 위주 (주 2회 정도 권장)
- 날짜마다 기사 집합이 다름 — 고정 학습 데이터셋이 아님

#### 1. 실행 · 종료

```bash
cd NewsCrawlerMB\NewsCrawlerMB
python -m news_crawler.admin
```

브라우저: **http://127.0.0.1:8787**  
포트 변경: `python -m news_crawler.admin --port 8790`  
종료: 터미널 `Ctrl+C`

전제: 해당 일자에 파이프라인이 한 번 이상 돌아 `results/YYYY-MM-DD/dedupe_review.json`, `selection_review.json`이 있어야 합니다.

#### 2. 화면 구성

| 영역 | 역할 |
|------|------|
| 날짜 | `results/` 하위 폴더 목록 (최신순). 날짜를 바꾸면 해당 일 JSON을 다시 로드 |
| **중복** 탭 | 본문 중복 제거 pair 검사 |
| **선별** 탭 | 카테고리별 Top3 + near-miss 검사 |
| **요약** 탭 | 저장된 라벨 기준 KPI |

라벨을 눌러도 디스크에 바로 쓰이지 않습니다. 각 탭의 **저장**을 눌러야 JSON에 반영됩니다.  
저장 후 **요약** 탭을 다시 열면 KPI가 갱신됩니다.

#### 3. 세션 진행 순서 (권장 15–30분)

1. 상단에서 **검사할 날짜** 선택 (보통 어제·오늘)  
2. **중복** 탭 → 아래 우선순위로 일부 pair 라벨 → **저장**  
3. **선별** 탭 → 카테고리마다 Top3·near-miss 훑기 → **저장**  
4. **요약** 탭 KPI 확인  
5. 메모해 둔 패턴이 있으면 **설정 1건만** 수정 (한 번에 여러 개 바꾸지 않음)  
6. 다음 파이프라인 실행 후 같은 방식으로 재확인  

전 pair를 다 찍을 필요 없습니다. 샘플 상한(대략 tfidf 80 + exact 20 + shadow 50)이어도, 애매한 것·점수 경계·shadow_only·이상 Top3만 보면 됩니다.

#### 4. 중복 탭 — 보는 법 · 찍는 법

각 카드:

| UI | 의미 |
|----|------|
| 왼쪽 **dropped** | 파이프라인이 **버린**(또는 shadow에서 버릴 후보로 잡은) 기사 |
| 오른쪽 **selected** | **남긴** 대표 기사 |
| `source` | `live_drop` = 실서비스에서 실제 drop / `shadow_only` = live는 통과·shadow만 후보 |
| `drop_reason` | `body_tfidf_duplicate` 또는 `body_exact_duplicate` |
| score | TF-IDF 유사도 (exact는 없을 수 있음) |
| body_preview · 원문 | 같은 뉴스인지 다른 인사이트인지 판단용 |

**라벨**

| 버튼 | 언제 | KPI 영향 |
|------|------|----------|
| `duplicate` | 사실상 같은 이야기 → drop이 맞음 | Precision 분자 ↑ |
| `not_duplicate` | 서로 다른 재료/인사이트인데 잘못 버림 (FP) | Precision ↓, FP ↑ |
| `unsure` | 판단 보류 | Precision 계산에서 제외 |
| memo | “금리 vs 수급이 다름” 등 짧은 이유 | — |

**무엇을 먼저 볼까**

1. score가 live threshold 근처인 `live_drop` (잘못 자를 위험이 큼)  
2. 제목은 비슷한데 preview 핵심이 다른 쌍 → FP 후보  
3. `shadow_only` — 진짜 중복이면 live가 **덜 버린** 것 → threshold 하향 검토  
4. `exact`는 보통 `duplicate`로 짧게 확인만

판단 기준(실무): 텔레그램에 **둘 다** 나가도 트레이더에게 새 정보가 있으면 `not_duplicate`, 한쪽만으로 충분하면 `duplicate`.

#### 5. 선별 탭 — 보는 법 · 찍는 법

카테고리마다:

- **Top (selected)** — 실제 Top3 (텔레그램 후보에 들어간 것)  
- **Near-miss** — 점수상 바로 아래 (최대 3) — “빠졌을 때 아쉬운지” 보는 칸  

카드 구성은 중복 탭과 같음: 메타(`#` · source · press · score) → 제목/언론사/id → 점수 박스 → **원문 미리보기** → 라벨 · memo.

**라벨 (3가지, Top3·near-miss 공통)**

| 버튼 | Top3에서 | Near-miss에서 |
|------|----------|---------------|
| `important` | Top3에 올라온 것이 맞음 / 중요 | Top3에 올렸어야 함 (누락) |
| `not_important` | Top3 노이즈 (빼는 편이 나음) | 떨어져도 됨 · 관심 밖 |
| `unsure` | 판단 보류 (KPI 분모 제외) | 판단 보류 (KPI 분모 제외) |

*(구 `must_read`/`ok`/`missed` → `important`, `skip` → `not_important`로 로드 시 합쳐집니다.)*

**카테고리별 체크리스트 (짧게)**

1. Top3 세 줄만 읽고: 데스크 관점에 쓸 만한가?  
2. 하나라도 “왜 이게 올라왔지?” → `not_important` + memo  
3. near-miss에 더 중요한 기사가 있으면 → `important`  
4. 전 카테고리 전수보다, **이상해 보이는 카테고리·그날 이슈 있는 축** 우선  

#### 6. 요약 탭 — KPI 읽는 법

| KPI | 보는 포인트 | 목표 감각 |
|-----|-------------|-----------|
| Precision | live drop이 맞았는지 | ≥ 90% |
| FP (`not_duplicate`) | 잘못된 삭제 | 최소화 |
| Top3 important rate | selected 중 `important / (important + not_important)` | 높게 유지 |
| Top3 not_important | 노이즈 | 줄이기 |
| Miss rate | near-miss 중 `important / (important + not_important)` | 줄이기 |

라벨이 거의 없으면 KPI는 `-`에 가깝습니다. **며칠치·수십 건 이상** 쌓인 뒤 추세를 보는 편이 안전합니다.  
한 숫자만으로 threshold를 급격히 바꾸지 말고, memo에 남은 **반복 패턴**과 함께 봅니다.

#### 7. 라벨 → 설정 반영 (주 1회, 1건만)

| Admin에서 본 패턴 | 손댈 곳 | 확인 방법 |
|------------------|---------|-----------|
| `not_duplicate` 반복 (FP) | `.env` `BODY_TFIDF_COSINE_THRESHOLD` **상향** (예 0.88→0.90) | 다음날 live_drop 줄고 FP 감소하는지 |
| `shadow_only`가 진짜 `duplicate` 많음 | live threshold **하향** 검토 | `python -m news_crawler.eval.sweep`으로 drop 건수 비교 |
| Top3 `not_important` 많음 | `prompts.py` 정렬 기준, `priority_press.json` | 선별 탭 noise 감소 |
| 우선 언론사가 Top3에 잘 안 오름 | `.env` `PRIORITY_PRESS_BONUS_WEIGHT` 상향 (기본 3) | Infomax 등 final 상승 |
| near-miss `important` 많음 | `query.json`, 가점·프롬프트 | 누락 감소·Top3 교체 여부 |
| exact만 문제 | 보통 threshold 아님 — 본문 정규화/수집 이슈 점검 | — |

**Threshold sweep (필요할 때만)**

```bash
python -m news_crawler.eval.sweep --thresholds 0.84,0.86,0.88,0.90
# 결과: results/<date>/dedupe_sweep.json
```

`04_article_text_saved.json`에 여러 threshold를 대입해 drop 건수만 비교합니다. 매일 돌리지 않습니다.

#### 8. 주간 루프 (운영 리듬)

```text
매일  : 파이프라인 → review JSON 자동 생성 (Admin 불필요)
수·금 : Admin 15–30분 라벨 · 저장 · 요약 KPI 메모
주 1회: 패턴 1건 → .env 또는 prompts/config 수정 → 다음 며칠 관찰
```

같은 날짜 JSON을 파이프라인이 다시 만들어도, 이미 저장한 `human_label`/`memo`는 pair·기사 키로 **유지**됩니다.  
날짜를 바꿔 가며 보면서, 과거 날짜 라벨은 그대로 두는 것이 일반적입니다.

#### 9. 자주 하는 실수

| 실수 | 대응 |
|------|------|
| 라벨만 누르고 저장 안 함 | 탭마다 **저장** 필수 |
| 요약만 보고 설정 3개 동시 변경 | **1건만** 바꿔야 원인 추적 가능 |
| 전량 라벨하려고 함 | 표본·경계·이상치만 |
| `unsure`를 많이 쌓고 Precision만 봄 | unsure는 분모 제외 — 판단 가능 건을 `duplicate`/`not_duplicate`로 |
| Admin이 텔레그램을 고친다고 오해 | Admin은 JSON 라벨만. 전송은 live Top3 경로 |

관련 env: `BODY_TFIDF_COSINE_THRESHOLD`, `BODY_DEDUPE_SHADOW_ENABLED`, `BODY_DEDUPE_SHADOW_THRESHOLD` (`.env.example` 참고).

---

## 텔레그램 메시지 형식

```text
[2026-07-10] FICC 인사이트

[채권/금리]

1. 제목
- 핵심 1
- 핵심 2
- 핵심 3
(링크)

...

2026-07-10 05:00 | NewsCrawler 자동 전송
```

- 전체 4,000자 초과 시 **카테고리 단위**로 분할 전송
- 1통: 헤더+본문+푸터. 2통 이상: 첫 메시지에만 헤더, 마지막 메시지에만 푸터
- `ai_summary`가 `[]`인 기사는 제목과 링크만 출력
- 기사가 없는 카테고리는 `[카테고리]` 헤더만 출력

---

## 설정

### `.env` — 실행 설정

threshold, 경로, API 키, AI 토큰 제한 등 모든 숫자/경로 설정은 `.env`에서 관리합니다. 전체 목록은 `.env.example`을 참고하세요.

### `config/*.json` — 비즈니스 설정

| 파일 | 용도 |
|------|------|
| `query.json` | 카테고리별 검색 키워드 |
| `press.json` | 허용 언론사 도메인 → 언론사명 |
| `priority_press.json` | 도메인별 가점 **등급** (1~5). 실제 `bonus_score` = 등급 × `PRIORITY_PRESS_BONUS_WEIGHT`(기본 3 → 인포맥스 +15) |
| `noise_keyword.json` | 제목 노이즈 키워드 |

### 스코어링 (Step 7–8)

- **base_score**: 카테고리 내 AI 순위를 `round(100 × (N−idx) / N)`으로 **1~100** 정규화. 기사 수 N과 무관.
- **bonus_score**: `priority_press` × weight (저장·Admin에 보이는 값).
- **final_score**: base + bonus. 정렬은 `(-final, -bonus, ai_rank, search_order)`.
- 정수 퍼센타일로 **base/final이 같아도** 순서는 `ai_rank`→`search_order`로 결정적 (랜덤 아님).

### `news_crawler/prompts.py` — AI 프롬프트

FICC 트레이더 관점의 중장기 재료성·비즈니스 인사이트를 우선하도록 작성되어 있으며, JSON 스키마·출력 규칙·금지 규칙·fallback 정책이 코드와 연동됩니다. AI 정렬은 요청 카테고리 문자열을 그대로 쓰는 **단일 rankings 블록**만 허용하며, 임의 하위 분류는 금지합니다.

---

## Windows 작업 스케줄러

1. **작업 스케줄러** → **기본 작업 만들기**
2. 이름: `FICC News Telegram`
3. 트리거: 매일 오전 05:00
4. 동작: `run_daily.bat` 실행
5. 시작 위치: `NewsCrawlerMB\NewsCrawlerMB`

로그는 `logs/log_YYYY-MM-DD.txt`에 자동 저장됩니다.

---

## 테스트

```bash
python tests/test_formatter.py    # 메시지 포맷 확인
python tests/test_scoring.py      # 퍼센타일 base · priority weight
python main.py --dry-run          # 전체 파이프라인 (전송 없음)
python tests/test_telegram.py     # 텔레그램 1통 테스트
```

---

## 장애 대응

| 증상 | 확인 위치 |
|------|----------|
| 단계별 처리 건수 | `logs/log_YYYY-MM-DD.txt` |
| 중간 데이터 | `results/YYYY-MM-DD/*.json` |
| AI 사용량 | `results/YYYY-MM-DD/ai_usage.json` |
| AI `http_429` / rate limit | 로그 `[AI] retryable http_429`·`Retry-After` sleep 후 회복 여부. 지속 시 `OPENAI_MIN_INTERVAL_SEC` 상향 |
| AI `quota_exceeded` | `ai_usage.json` error + OpenAI 계정 잔액/티어 (코드 재시도로 해결 불가) |
| 텔레그램 실패 | 로그 + `logs/telegram_failed_*.txt` |
| AI 요약 fallback | 로그 (`AI summary fallback`) |
| 검색 0건 | NAVER API 키, `query.json` 확인 |

참고: OpenAI API usage 확인 (https://platform.openai.com/settings/organization/usage)