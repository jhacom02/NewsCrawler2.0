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
    │       ├── ...
    │       ├── 11_telegram_payload.json
    │       └── ai_usage.json
    ├── tests/
    │   ├── test_formatter.py
    │   └── test_telegram.py
    └── news_crawler/
        ├── pipeline.py            # 11단계 오케스트레이션
        ├── settings.py            # .env 기반 실행 설정
        ├── models.py              # Article 데이터 모델
        ├── logger.py              # 단계별 로깅
        ├── storage.py             # results JSON 저장
        ├── prompts.py             # AI 정렬/요약 프롬프트
        ├── ai/
        │   ├── client.py          # OpenAI 호출 + 일일 예산
        │   ├── sort.py            # Step 6 AI 정렬
        │   └── summary.py         # Step 10 AI 요약
        ├── steps/
        │   ├── search.py          # Step 1
        │   ├── hard_filter.py     # Step 2
        │   ├── dedupe.py          # Step 3 제목 중복 제거
        │   ├── body_fetcher.py    # Step 4
        │   ├── body_dedupe.py     # Step 5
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
| 5 | `news_crawler.steps.body_dedupe` | SHA256 exact hash → char n-gram TF-IDF + NearestNeighbors 중복 제거 |
| 6 | `news_crawler.ai.sort` | 카테고리별 batch AI 정렬 (제목만 전달) |
| 7 | `news_crawler.steps.scoring` | AI rank 역순 기본 점수 부여 |
| 8 | `news_crawler.steps.scoring` | priority press 가점 합산 및 재정렬 |
| 9 | `news_crawler.steps.top_select` | 카테고리별 Top 3 선정 (최대 21건) |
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
06_ai_sorted.json
07_scored.json
08_bonus_scored.json
09_top3_selected.json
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
  "drop_reason": null
}
```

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

2026-07-10 05:00 | FICC NewsCrawler 자동 전송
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
| `priority_press.json` | 도메인별 가점 (1~5) |
| `noise_keyword.json` | 제목 노이즈 키워드 |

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
