# FICC News Crawler (NewsCrawler2.0)

증권사 FICC 트레이딩 데스크 관점에서 **중장기 트레이딩 재료**와 **비즈니스 인사이트**를 데일리 모니터링하는 뉴스 파이프라인입니다. 당장 화제가 된 뉴스만 추적하는 것이 아니라, 평소 조용한 이슈를 꾸준히 수집해 시장 화두로 부상했을 때 빠르게 대응할 수 있도록 설계했습니다.

---

## 프로젝트 구조

```
NewsCrawler2.0/                          # 레포 루트이자 실행 cwd
├── main.py
├── run_daily.bat
├── requirements.txt
├── .env                               # gitignore
├── .env.example
├── .gitignore
├── .cursorignore
├── README.md
├── config/
│   ├── query.json                     # gitignore
│   ├── query.json.example
│   ├── query_candidates.json          # 미검증 후보
│   ├── press.json                     # gitignore
│   ├── press.json.example
│   ├── priority_press.json            # gitignore
│   ├── priority_press.json.example
│   ├── noise_keyword.json             # gitignore. legacy
│   ├── noise_keyword.json.example
│   └── noise_rules.json               # improved
├── common/                            # models, settings, dates, storage, run_context, url_identity
├── steps/                             # search, filter, dedupe, AI, scoring, telegram
├── tools/                             # query_benchmark.py, pipeline_benchmark.py
├── tests/                             # run_tests.py, test_improvement.py, test_followup.py
├── admin/
│   ├── admin/                         # index.html, admin.js, admin.css
│   ├── eval/                          # dedupe_review, selection_review, kpi, sweep
│   ├── telegram_admin/                # 구독자 관리
│   └── tests/
├── docs/
│   ├── NEWSCRAWLER_STATUS.md          # 개발·검증 현황의 기준 문서
│   ├── NewsCrawler_doc_deep.md
│   └── NewCrawler_doc_light.md
├── logs/                              # gitignore. log_{search_date}.txt
├── output_json/YYYY-MM-DD/            # gitignore. runs/{run_id}/ 포함
├── output_excel/                      # gitignore
└── tmp/                               # gitignore. replay와 검색어 비교 결과
```

경로 기본값(코드): env 미설정 시 `results/`, `output/`.  
`.env.example`·권장 운영 경로는 **`output_json/`**, **`output_excel/`** 입니다. Admin·리뷰 JSON도 `RESULTS_DIR`(보통 `output_json/`)을 봅니다.

---

## 빠른 시작

### 1. 의존성 설치

```bash
cd D:\Hannah\MyCodes\MyGit\NewsCrawler2.0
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

네이버 검색은 **NAVER API HUB**(네이버 클라우드) Client ID/Secret을 사용합니다. `.env` 변수명은 그대로 두고, 코드가 `X-NCP-APIGW-API-KEY-ID` / `X-NCP-APIGW-API-KEY` 헤더로 호출합니다.

### 3. 실행

```bash
python main.py                              # legacy. 텔레그램 전송 + Excel
python main.py --dry-run                    # 메시지 콘솔 출력만
python main.py --no-telegram                # 텔레그램 전송 스킵
python main.py --no-excel                   # Excel 저장 스킵
python main.py --from-step 5                # 04_article_text_saved.json 로드 후 Step 5부터
python main.py --profile improved --no-telegram --no-excel
python main.py --promote                    # 같은 날짜의 기존 날짜 루트 결과를 이 실행으로 교체
```

### 4. 윈도우 스케줄러 등록

1. `Win + R` → `taskschd.msc` 입력 → 확인
2. 오른쪽 메뉴에서 **기본 작업 만들기** 클릭
3. **이름** 입력
   - 예: `NewsCrawler`
   - (선택) **설명** 입력
4. **트리거** 선택
   - **매일** 선택
   - 시작 시간: 원하는 시각 (예: `06:00`)
5. **동작** 선택
   - **프로그램 시작** 선택
6. **프로그램/스크립트** 입력
   - `run_daily.bat`의 전체 경로
   - 예: `D:\Hannah\MyCodes\MyGit\NewsCrawler2.0\run_daily.bat`
7. **시작 위치(선택 사항)** 입력(가능하면 채우기)
   - `run_daily.bat`이 있는 폴더
   - 예: `D:\Hannah\MyCodes\MyGit\NewsCrawler2.0`
8. 마지막 **마침**

등록 확인: 작업 스케줄러 라이브러리에서 해당 작업 우클릭 → **실행**으로 즉시 테스트할 수 있습니다.

### 5. 텔레그램 구독

1. 봇 링크(`https://t.me/FICCNewsBot`) 전달
2. `/start` 입력
3. 다음날부터 메시지 수신

구독자 정보는 `admin/telegram_admin/subscribers/telegram_subscribers.json`에 저장됩니다.

### 6. 텔레그램 구독자 관리 CLI

```bash
python -m admin.telegram_admin --list              # 구독자 목록
python -m admin.telegram_admin --disable <chat_id>  # 비활성화 (메시지 수신 중단)
python -m admin.telegram_admin --enable <chat_id>   # 재활성화
python -m admin.telegram_admin --remove <chat_id>   # 삭제
python -m admin.telegram_admin --dump               # JSON 원본 출력
```

비활성화된 구독자가 다시 `/start`를 보내도 자동으로 재활성화되지 않습니다. `--enable`로만 복원할 수 있습니다.

---

## 파이프라인

`main.py`가 아래 순서로 오케스트레이션합니다.

수집 창은 **발행일** 기준입니다. 영업일이면 전일 하루입니다. 실행일이 토요일·일요일·공휴일(대체공휴일·선거일 포함, `holidays` 한국 달력)이면 검색·전송 없이 종료 코드 0으로 끝납니다. 쉬는 날 다음 영업일에는 직전 영업일부터 어제까지입니다. 앞에 쉬는 날이 k일이면 (k+1)일입니다. 예: 월요일은 금–일, 2026-10-06(개천절 연휴 다음)은 10/2–10/5. 달력에 없는 임시공휴일은 영업일로 봅니다.

| Step | 모듈 | 설명 |
|------|------|------|
| 1 | `steps.search` | Naver 검색 + `pubDate` 수집 창 필터 (`Article.date` = 발행일시) |
| 2 | `steps.hard_filter` | 허용 언론사, 노이즈, 빈 제목/링크 제거 |
| 3 | `steps.title_dedupe` | 제목 SequenceMatcher + Jaccard. 대표는 `priority` → 최신 `date` → `search_order` |
| 4 | `steps.body_fetch` | 원문 추출. 일반은 requests+trafilatura. `chosun.com` / `biz.chosun.com` / `biz.sbs.co.kr`는 별도 경로 |
| 5 | `steps.body_dedupe` | SHA256 exact → TF-IDF (+ shadow / `dedupe_review.json`). 대표는 title과 동일 picker |
| — | `steps.excel_export` | 생존 기사 카테고리별 Excel (`OUTPUT_DIR`, 예: `output_excel/`) |
| 6 | `steps.ai_sort` | legacy: 카테고리별 상대 순위와 `suitability`. improved: 절대 중요도 |
| 7–8 | `steps.scoring` | legacy: base_score + 언론사 가산. improved: `importance_score`를 final로 사용 |
| 9 | `steps.top_select` | legacy: `suitability=low` 제외 후 카테고리 Top N. improved: 중요도 기준, 정원 미충원 |
| 10 | `steps.ai_summary` | AI 요약. legacy는 문장당 50자 절단 |
| 11 | `steps.telegram_*` | 텔레그램 페이로드·전송 |

표의 기본 동작은 `PIPELINE_PROFILE=legacy`다. improved 차이는 아래 [실행 프로필](#실행-프로필)에 있다.

### Step 4. 본문 수집 (`body_fetch`)

기본 흐름: `requests.get` → HTML 검증 → `trafilatura.extract` → 공백 정규화.  
본문이 `MIN_BODY_LENGTH_FOR_DEDUPE` 미만이면 `low quality`, 실패 시 `failed: {원인}` (단순 `failed`만 쓰지 않음).

**특수 도메인** (`chosun.com`, `biz.chosun.com`, `biz.sbs.co.kr`만; `it.chosun.com` 등 다른 서브도메인은 일반 경로):

| 대상 | 이유 | 수집·추출 |
|------|------|-----------|
| 조선일보 · 조선비즈 | HTML은 오지만 본문이 Arc Fusion JS(`Fusion.globalContent`)에만 있음 | 브라우저형 UA·Referer·세션·재시도로 HTML 수집 → trafilatura 실패 시 Fusion `content_elements` fallback |
| SBS Biz | SPA 셸만 내려와 본문 없음 | 동일 헤더로 요청 후 `/amp/article/{id}` AMP 페이지 fallback → trafilatura |

실패 원인 예: `접근 차단(403)`, `빈 응답`, `보안 확인 페이지`, `요청 시간 초과`, `본문 추출 실패`, `본문 추출 실패(Fusion)`.  
`body_dedupe` / AI 요약은 `failed` 및 `failed:` 접두를 동일하게 무효 본문으로 처리한다.

### 설계 원칙

- **AI 호출은 Step 6, 10에서만** 발생합니다.
- AI 정렬: 카테고리당 최대 1회 batch 호출 (기사 1건이면 AI 미호출, `ai_rank=1`, `suitability=not_evaluated`)
- AI 정렬 입력: 제목 + 검색 쿼리 + 본문 preview(최대 400자, 한도 초과 시 preview만 균등 축소; article_id 누락 없음)
- AI 요약: Top3 선정 후 최대 21건만, 기사당 1회 논리 호출 (`OPENAI_MAX_RETRIES` 내 429/5xx 백오프 재시도)
- OpenAI 요청 pacing: `OPENAI_MIN_INTERVAL_SEC` 간격 + `Retry-After`/exponential backoff. `insufficient_quota`는 재시도하지 않음
- 일일 AI 예산(최소 안전장치): `MAX_DAILY_AI_CALLS`(논리 요청 성공·최종 실패 1회당 1), `MAX_DAILY_AI_TOTAL_TOKENS`(성공 응답의 실제 usage만 합산). 중간 429 재시도는 CALLS에 미차감
- 검색 전체가 `failed`이면 이후 단계로 가지 않는다. 일부 쿼리만 실패한 `partial`은 날짜 루트를 덮지 않고, 기본값은 텔레그램을 보내지 않는다.
- AI 정렬·요약의 개별 실패는 그 기사를 `not_evaluated` 또는 fallback으로 남기고 파이프라인을 계속한다.

---

## 로그 및 중간 결과

### 로그 (`logs/log_{search_date}.txt`)

파일명의 날짜는 **실행 달력이 아니라** `SEARCH_DATE`(미설정 시 수집 창 `end_date` 라벨)입니다.  
예: 7/16 06:00에 전일(7/15)을 수집하면 `log_2026-07-15.txt`에 append됩니다.  
토·일·공휴일 스킵은 `logs/log_{실행일}.txt`에 한 줄 남깁니다.  
각 단계별로 입력/출력/제거/오류 건수와 주요 예외를 기록하며, 콘솔에도 동일하게 출력됩니다.

### 결과 JSON (`RESULTS_DIR` / `{search_date}/`, 예: `output_json/YYYY-MM-DD/`)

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
search_diagnostics.json
run_manifest.json
```

같은 날짜를 다시 실행하면 단계 JSON은 `runs/{run_id}/`에 저장한다. 이미 승격된 날짜 루트 파일은 `--promote` 없이 덮어쓰지 않는다. improved 실행은 여기에 `body_fetch_stats.json`, `dedupe_policy_shadow.json`을 추가할 수 있다.

### Excel (`OUTPUT_DIR`, 예: `output_excel/`)

본문 중복 제거 직후 생존 기사를 카테고리별 시트로 저장합니다.

- 파일명: `[{search_date}] FICC_News.xlsx`

### Article 필드

```json
{
  "article_id": "A001",
  "date": "2026-07-10 14:30",
  "category": "금리",
  "query": "KTB 금리",
  "title": "...",
  "press": "...",
  "source_domain": "...",
  "link": "...",
  "search_order": 0,
  "title_seq_score": null,
  "title_jacc_score": null,
  "body_seq_score": null,
  "body_jacc_score": null,
  "ai_rank": null,
  "suitability": "not_evaluated",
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

이후 실행은 위 필드에 더해 `canonical_url`, `article_key`, `matched_queries`, `primary_category`, `body_status`, `clean_body`, `importance_score`, `evaluation_status`를 둘 수 있다. 예전 JSON에 이 키가 없어도 로드된다. `category`와 `query`는 처음 검색된 값이다.

---

## 품질 리뷰 (중복 제거 · 중요 선별)

매일 파이프라인이 `dedupe_review.json` / `selection_review.json`을 생성·갱신합니다.

- **Step 5** (body dedupe 직후): `dedupe_review.json` 재생성
- **Step 9** (Top N 선별 직후): `selection_review.json` 재생성
- 파이프라인이 같은 날짜 폴더(`output_json/YYYY-MM-DD/` 등 `RESULTS_DIR`)에 이미 review JSON이 있으면, **pair·기사 키가 같을 때 `human_label` / `human_suitability`(Selection) 또는 `memo`(Duplicate)만 이어 붙입니다.** 나머지 필드(제목, score, AI `suitability` 등)는 최신 실행 결과로 덮어씁니다.
- Admin UI는 디스크의 JSON을 읽습니다. **브라우저를 새로고침하거나 날짜를 다시 선택**해야 화면에 반영됩니다. Admin 서버를 켠 채로 파이프라인을 돌려도 자동 polling은 없습니다.

### Suitability 운영 원칙

**현재 운영**

- legacy Top N은 `final_score` 순이다. `suitability=low`만 후보에서 빼며, 남은 기사가 3건 미만이어도 low로 채우지 않는다.
- AI `suitability`는 **카테고리 적합성만** 나타낸다 (high/medium/low). legacy에서 FICC 중요도는 `rank`/`base_score`에 반영한다.
- scoring의 base·bonus 계산에는 suitability를 쓰지 않는다.
- 사람 판정: Selection에서 importance(`human_label`)와 `human_suitability`를 분리 기록한다. `human_suitability`도 적합성만 본다. `watch`, `wrong_category`는 추가 라벨이다.
- legacy에서 기사 1건·AI 실패·파싱 누락은 `suitability=not_evaluated`이고 Top N 후보에 남는다. improved는 이 기사를 선정하지 않는다.

**데이터 축적 후**

- **Selection - Importance**: Top3 important rate, Miss rate(near-miss Important 비율)로 선별 품질을 본다.
- **Selection - Suitability**: Top3 high rate, AI·사람 suitability 일치율, 전체 후보 AI 분포를 본다.
- threshold 시뮬(Passed High Only / High & Medium)의 평균 통과 수·Empty·Less-than-3 카테고리 수는 **`08_bonus_scored.json` 전체 후보**로 사후 계산한다 (review의 Top3+near-miss만 쓰면 왜곡됨).
- 충분한 표본과 일관된 성능이 확인된 뒤에만 soft threshold를 검토한다.

**향후 soft threshold 예시 (미적용)**

- 적합 기사 3개 이상: 적합 기사 중 Top3
- 적합 기사 1–2개: 적합 우선 후 기존 순위로 fallback
- 적합 기사 0개: 기존 상대 순위 Top3 + 내부 저품질 기록

### 관리자 페이지 활용 매뉴얼

로컬 HTML UI(`admin/admin/`)로 `dedupe_review.json` / `selection_review.json`을 비교·라벨·저장합니다.  
**실서비스(텔레그램)를 바꾸지 않습니다.** 사람이 표본을 보고 threshold·prompts·config를 고치기 위한 QA 도구입니다.

- 외부 공개·인증 없음 — `RESULTS_DIR`(예: `output_json/`)만 읽기·쓰기
- 전량 라벨 불필요 — 의심 표본 위주 (주 2회 정도 권장)
- 날짜마다 기사 집합이 다름 — 고정 학습 데이터셋이 아님

#### 1. 실행 · 종료

Admin 정적 파일은 `admin/admin/`에 있습니다 (`index.html`, `admin.js`, `admin.css`, `kpi_descriptions.json`).  
브라우저 URL `/static/...`은 이 폴더를 가리킵니다.

```bash
cd D:\Hannah\MyCodes\MyGit\NewsCrawler2.0
python -m admin.admin
```

브라우저: **http://localhost:8787**  
포트 변경: `python -m admin.admin --port 8790`  
종료: 터미널 `Ctrl+C`

전제: 해당 일자에 파이프라인이 한 번 이상 돌아 `output_json/YYYY-MM-DD/dedupe_review.json`, `selection_review.json`이 있어야 합니다.

#### 2. 화면 구성

| 영역 | 역할 |
|------|------|
| 날짜 | `RESULTS_DIR` 하위 폴더 목록 (최신순). 바꾸면 해당 일 JSON 재로드 |
| **Duplicate** | 본문 중복 제거 pair 검수 |
| **Selection** | 카테고리별 Top3 + near-miss(최대 6) 검수 (importance + human suitability) |
| **KPI Summary** | Deduplication · Selection - Importance · Selection - Suitability |
| **Save** | 활성 탭 라벨을 JSON에 저장 |

라벨을 눌러도 디스크에 바로 쓰이지 않습니다. 헤더 **Save**(또는 `Ctrl+Enter`)로 저장해야 JSON에 반영됩니다.  
저장 후 **KPI Summary**를 다시 열면 KPI가 갱신됩니다.

**필터** (Duplicate / Selection 공통)

- chip: `Category` / `Source` / `Review status` — 현재 선택값 표시 (`All` 또는 값 / `N selected`)
- chip의 **×**: 해당 축만 초기화 · **Reset filters**: 전부 초기화
- `Review status` 내부 key는 `labels` (저장값: `duplicate` / `not_labeled` 등). UI만 Review status
- 상태줄 예: `34 / 97 reviewed · 11 showing · 3 unsaved` (필터·미저장 시에만 showing / unsaved)

**키보드** (select 포커스가 아닐 때)

| 키 | 동작 |
|----|------|
| `T` / `F` / `U` | Duplicate: 중복 판정 / Selection: importance 판정 후 suitability 단계로 |
| `H` / `M` / `L` | Selection만: human suitability (high/medium/low) |
| `Enter` | 다음 보이는 카드로 이동 |
| `Ctrl+Enter` | Save 후 다음 카드로 이동 |
| `Esc` | 열린 필터 popover 닫기 |

카드(섹션)를 클릭하면 연한 초록 테두리로 포커스가 표시됩니다. Selection은 importance → suitability 순으로 판정합니다. Review status의 `not_labeled`는 importance **또는** suitability 중 하나라도 비어 있으면 해당합니다.

#### 3. 세션 진행 순서 (권장 15–30분)

1. 상단에서 **검사할 날짜** 선택  
2. **Duplicate** → 필터로 표본 줄이기 → `T`/`F`/`U` 또는 버튼으로 판정 → **Save**  
3. **Selection** → 카테고리 펼쳐 Top3·near-miss 훑기 → **Save**  
4. **KPI Summary** 확인  
5. 패턴이 있으면 **설정 1건만** 수정  
6. 다음 파이프라인 실행 후 재확인  

전 pair를 다 찍을 필요 없습니다. 샘플 상한(대략 tfidf 80 + exact 20 + shadow 50)이어도, 애매한 것·점수 경계·shadow_only·이상 Top3만 보면 됩니다.

#### 4. Duplicate 탭 — 보는 법 · 찍는 법

각 카드 (좌우):

| UI | 의미 |
|----|------|
| 왼쪽 **selected** | **남긴** 대표 기사 |
| 오른쪽 **dropped** | 파이프라인이 **버린**(또는 shadow 후보) 기사 |
| `source` | `live_drop` = 실서비스 drop / `shadow_only` = live 통과·shadow만 후보 |
| `drop_reason` | `body_tfidf_duplicate` 또는 `body_exact_duplicate` |
| score | TF-IDF 유사도 (exact는 없을 수 있음) |

**판정 버튼** (화면 표시 → 저장값)

| 표시 (키) | 저장값 | 언제 | KPI |
|-----------|--------|------|-----|
| Duplicate (`T`) | `duplicate` | 같은 이야기 → drop이 맞음 | Precision ↑ |
| Not duplicate (`F`) | `not_duplicate` | 다른 재료인데 잘못 버림 (FP) | Precision ↓ |
| Unsure (`U`) | `unsure` | 보류 | Precision 분모 제외 |

memo는 보조(한 줄). 거의 안 써도 됩니다.

**무엇을 먼저 볼까**

1. score가 live threshold 근처인 `live_drop`  
2. 제목은 비슷한데 preview 핵심이 다른 쌍 → FP 후보  
3. `shadow_only` — 진짜 중복이면 live threshold 하향 검토  
4. `exact`는 보통 `duplicate`로 짧게 확인

판단 기준: 텔레그램에 **둘 다** 나가도 새 정보가 있으면 `not_duplicate`, 한쪽만으로 충분하면 `duplicate`.

#### 5. Selection 탭 — 보는 법 · 찍는 법

카테고리 헤더의 **세모(▾)** 로 본문을 접거나 펼칩니다.

- **Top (selected)** — 실제 Top3  
- **Near-miss** — 점수상 바로 아래 (최대 3)

**판정** (표시 → 저장값)

| 표시 (키) | 저장값 | Top3에서 | Near-miss에서 |
|-----------|--------|----------|---------------|
| Important (`T`) | `important` | Top3가 맞음 | Top3에 올렸어야 함 |
| Not important (`F`) | `not_important` | Top3 노이즈 | 제외해도 됨 |
| Unsure (`U`) | `unsure` | 보류 | 보류 |
| High (`H`) | `human_suitability=high` | 카테고리 중심 주제 일치 | 동일 |
| Medium (`M`) | `human_suitability=medium` | 관련·간접 | 동일 |
| Low (`L`) | `human_suitability=low` | 중심 주제 불일치 | 동일 |

카드 메타에 AI `suitability`와 `base_score`/`bonus_score`/`final_score`가 표시됩니다. Selection memo는 사용하지 않습니다.

*(구 `must_read`/`ok`/`missed` → `important`, `skip` → `not_important`로 로드 시 합쳐집니다.)*

#### 6. KPI Summary — 읽는 법

KPI는 저장된 라벨만 반영합니다. 하단 **KPI Description**(회색 이탤릭)을 누르면 지표명·산식·설명이 표로 펼쳐집니다 (`admin/admin/kpi_descriptions.json`).

| 섹션 | KPI | 보는 포인트 | 목표 감각 |
|------|-----|-------------|-----------|
| Deduplication | Precision | Duplicate / (Duplicate + Not duplicate) | ≥ 90% |
| | False positive rate | Not duplicate / (Duplicate + Not duplicate) | 최소화 |
| | Deduplication Labeled → Duplicate / Not duplicate / Unsure | 라벨 표본 규모 | 꾸준히 축적 |
| Selection - Importance | Top3 important rate | Top3 Important / (Important + Not important) | 높게 유지 |
| | Miss rate | Near-miss Important / (Important + Not important) | 줄이기 |
| | Importance / Near-miss Labeled | Top3·near-miss 중요도 라벨 분포 | — |
| Selection - Suitability | Top3 high rate | Top3 중 AI suitability=`high` 비율 | 추세 관찰 |
| | AI-Human Agreement | AI·사람 suitability 모두 있는 표본의 일치율 | 표본 쌓인 뒤 |
| | Suitability Labeled / High / Medium / Low | 사람 라벨 수 + 전체 후보 AI 분포 (`08_bonus_scored`) | — |
| | Suitability Threshold Simulation | High Only · High & Medium: Average Passed / Empty Category / Less Than 3 Category (개수) | soft threshold 검토 전 참고 |

값이 없거나 0이면 UI는 `-`로 통일합니다. **며칠치·수십 건** 쌓인 뒤 추세를 보는 편이 안전합니다.  
한 숫자만으로 threshold를 급격히 바꾸지 마세요.

#### 7. 라벨 → 설정 반영 (주 1회, 1건만)

| Admin에서 본 패턴 | 손댈 곳 | 확인 방법 |
|------------------|---------|-----------|
| `not_duplicate` 반복 (FP) | `.env` `BODY_TFIDF_COSINE_THRESHOLD` **상향** (예 0.88→0.90) | 다음날 live_drop 줄고 FP 감소하는지 |
| `shadow_only`가 진짜 `duplicate` 많음 | live threshold **하향** 검토 | `python -m admin.eval.sweep`으로 drop 건수 비교 |
| Top3 `not_important` 많음 | `steps/ai_prompts.py` 정렬 기준, `priority_press.json` | 선별 탭 noise 감소 |
| 우선 언론사가 Top3에 잘 안 오름 | `.env` `PRIORITY_PRESS_BONUS_WEIGHT` 상향 (기본 3) | Infomax 등 final 상승 |
| near-miss `important` 많음 | `query.json`, 가점·프롬프트 | 누락 감소·Top3 교체 여부 |
| exact만 문제 | 보통 threshold 아님 — 본문 정규화/수집 이슈 점검 | — |

**Threshold sweep (필요할 때만)**

```bash
python -m admin.eval.sweep --thresholds 0.84,0.86,0.88,0.90
# 결과: output_json/<date>/dedupe_sweep.json  (RESULTS_DIR)
```

`04_article_text_saved.json`에 여러 threshold를 대입해 drop 건수만 비교합니다. 매일 돌리지 않습니다.

#### 8. 주간 루프 (운영 리듬)

```text
매일  : 파이프라인 → review JSON 자동 생성 (Admin 불필요)
수·금 : Admin 15–30분 판정 · Save · KPI Summary 확인
주 1회: 패턴 1건 → .env 또는 prompts/config 수정 → 다음 며칠 관찰
```

같은 날짜 JSON을 파이프라인이 다시 만들어도, 이미 저장한 `human_label`/`human_suitability`/`memo`는 pair·기사 키로 **유지**됩니다.  
날짜를 바꿔 가며 보면서, 과거 날짜 라벨은 그대로 두는 것이 일반적입니다.

#### 9. 자주 하는 실수

| 실수 | 대응 |
|------|------|
| 라벨만 누르고 Save 안 함 | 헤더 **Save** 또는 `Ctrl+Enter` |
| 요약만 보고 설정 3개 동시 변경 | **1건만** 바꿔야 원인 추적 가능 |
| 전량 라벨하려고 함 | 표본·경계·이상치만 |
| `unsure`를 많이 쌓고 Precision만 봄 | unsure는 분모 제외 — 판단 가능 건을 Duplicate / Not duplicate로 |
| Admin이 텔레그램을 고친다고 오해 | Admin은 JSON 라벨만. 전송은 live Top3 경로 |
| 파이프라인 재실행 후 Admin 화면이 그대로 | `RESULTS_DIR` JSON은 갱신됨 — 브라우저 **새로고침** 또는 날짜 재선택 |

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

2026-07-10 06:00 | NewsCrawler 자동 전송
```

- 전체 4,000자 초과 시 **카테고리 단위**로 분할 전송
- 1통: 헤더+본문+푸터. 2통 이상: 첫 메시지에만 헤더, 마지막 메시지에만 푸터
- `ai_summary`가 `[]`인 기사는 제목과 링크만 출력
- 기사가 없는 카테고리는 `[카테고리]` 헤더만 출력
- 푸터 시각은 **전송 시점**의 현재 시각(`HH:MM`)

---

## 실행 프로필

기본값은 `PIPELINE_PROFILE=legacy`다. 스케줄러와 운영 `.env`는 자동으로 바뀌지 않는다. 개선 경로는 그 실행에서만 켠다.

```bash
python main.py --profile improved --no-telegram --no-excel
python main.py --profile legacy
```

`legacy`는 기존 검색 페이지 중단, URL query 제거, 노이즈 부분문자열, 퍼센타일 점수, 언론사 가산, 요약 50자 절단을 유지한다. `improved`는 아래를 쓴다.

- 검색 오류와 정상 0건을 구분한다. 일시적 429·5xx·네트워크 오류만 재시도한다. 인증 오류는 쿼리 전체를 이어서 치지 않는다.
- `display=100`에서 시작해 수집 창보다 최신인 페이지만 있으면 다음 `start`로 간다. `start`는 페이지 번호가 아니라 1부터의 기사 위치다. 한도는 `NAVER_QUERY_MAX_RESULTS`(기본 1000)와 API start 1000이다.
- 기사 식별 query는 남기고 `utm_*` 같은 추적 값만 뺀다. 같은 기사의 다른 검색어는 `matched_queries`에 누적된다. 기존 `category`/`query`는 처음 발견된 검색 정보다. AI가 고른 분류는 `primary_category`다.
- 같은 날짜 재실행은 `output_json/YYYY-MM-DD/runs/{run_id}/`에 저장한다. 이미 승격된 날짜 루트는 `--promote` 없이 덮어쓰지 않는다. 검색이 `failed`면 이후 단계를 진행하지 않는다. `partial`은 기본값으로 텔레그램을 보내지 않는다 (`SEND_PARTIAL_TELEGRAM`).
- 노이즈는 `config/noise_rules.json`이다. IRS 데일리 시황은 연합인포맥스 제목 접두 `IRS 금리`만 제거한다. `마감`·`시황`처럼 넓은 단어는 Shadow로만 표시한다. 운영 `noise_keyword.json`은 legacy용으로 그대로 둔다.
- 신규 검색어는 `config/query_candidates.json` 후보이며 운영 `query.json`을 바꾸지 않는다. 비교 도구는 `python tools/query_benchmark.py`다. `--live`를 줘도 이 도구는 API를 호출하지 않고 종료한다.
- AI 평가는 다섯 점수의 합을 코드에서 `importance_score`로 계산한다. 1건이어도 평가한다. 미평가·실패·low·본문 없음·50점대 미만(기본 65점)은 선정하지 않고 정원을 채우지 않는다. 언론사 가산은 동점 순서에만 쓴다.
- 요약은 2~3불릿, 불릿당 `SUMMARY_BULLET_MAX_CHARS`(기본 90)다. 50자 절단은 improved에서 하지 않는다. 원문에 없는 금액·금리·bp가 있으면 그 요약은 전송하지 않는다.
- 중복 판정 수식과 임계값(제목 0.8/0.6, 본문 0.88/0.84)은 유지한다. 정규화 개선, 대표 기사 교체, 신규 정보 보호는 Shadow다.
- `--no-telegram`, `--dry-run`, improved 실행은 실험이다. `--promote`가 없으면 날짜 루트로 승격하지 않는다.

개발·검증 현황은 `docs/NEWSCRAWLER_STATUS.md`가 기준이다. 이론 문서 `docs/NewsCrawler_doc_deep.md`와 `docs/NewCrawler_doc_light.md`는 구현과 달라도 수정하지 않는다. 롤백은 `--profile legacy` 또는 환경 변수 제거다.

## 설정

### `.env` — 실행 설정

threshold, 경로, API 키, AI 토큰 제한 등 모든 숫자/경로 설정은 `.env`에서 관리합니다. 전체 목록은 `.env.example`을 참고하세요.

주요 경로 변수:

| 변수 | `.env.example` 예시 | 코드 기본(미설정 시) |
|------|---------------------|----------------------|
| `RESULTS_DIR` | `...\output_json` | `results/` |
| `OUTPUT_DIR` | `...\output_excel` | `output/` |
| `LOGS_DIR` | `...\logs` | `logs/` |
| `CONFIG_DIR` | `...\config` | `config/` |

### `config/*.json` — 비즈니스 설정

| 파일 | 용도 |
|------|------|
| `query.json` | 카테고리별 검색 키워드 (비공개. `query.json.example` 참고) |
| `press.json` | 허용 언론사 도메인 → 언론사명 (비공개. `press.json.example` 참고) |
| `priority_press.json` | 도메인별 가점 **등급** 1~10 (비공개. `priority_press.json.example` 참고). 실제 `bonus_score` = 등급 × `PRIORITY_PRESS_BONUS_WEIGHT` |
| `noise_keyword.json` | legacy 제목 노이즈 키워드 (비공개. `noise_keyword.json.example` 참고) |
| `noise_rules.json` | improved 노이즈. 즉시 제거, 언론사·제목 조건, Shadow 넓은 키워드 |
| `query_candidates.json` | 검증 전 검색어 후보. 운영 `query.json`을 대체하지 않음 |

### 스코어링 (Step 7–8)

legacy:

- **base_score**: 카테고리 내 AI 순위를 `round(100 × (N−idx) / N)`으로 **1~100** 정규화. 기사 수 N과 무관.
- **bonus_score**: `priority_press` × weight (저장·Admin에 보이는 값).
- **final_score**: base + bonus. 정렬은 `(-final, -bonus, ai_rank, search_order)`.
- 정수 퍼센타일로 **base/final이 같아도** 순서는 `ai_rank`→`search_order`로 결정적이다.
- Top N에서 suitability는 `low` 제외에만 쓴다.

improved에서는 `final_score`가 다섯 점수를 합한 `importance_score`다. 언론사 가산은 이 점수에 더하지 않고, 같은 점수일 때의 순서에만 쓴다. 선정 최소 점수는 `IMPORTANCE_MIN_SCORE`(기본 65)다.

### `steps/ai_prompts.py` — AI 프롬프트

FICC 트레이더 관점의 중장기 재료성·비즈니스 인사이트를 우선하도록 작성되어 있으며, JSON 스키마·출력 규칙·금지 규칙·fallback 정책이 코드와 연동됩니다. legacy AI 정렬은 요청 카테고리 문자열을 그대로 쓰는 **단일 rankings 블록**만 허용하며, 각 item은 `article_id`, `rank`, `suitability`를 반환합니다. improved 프롬프트는 `steps/ai_prompts_improved.py`에 있고, 주 카테고리와 다섯 점수를 반환한다. 총점은 모델 출력을 그대로 쓰지 않고 코드에서 합산한다.

---

## Windows 작업 스케줄러

1. **작업 스케줄러** → **기본 작업 만들기**
2. 이름: `FICC News Telegram`
3. 트리거: 매일 오전 06:00 (토·일·공휴일에는 수집 없이 종료)
4. 동작: `run_daily.bat` 실행
5. 시작 위치: `D:\Hannah\MyCodes\MyGit\NewsCrawler2.0`

로그는 `logs/log_{search_date}.txt`에 자동 저장됩니다.

---

## 테스트

`main.py`가 있는 앱 루트에서:

```bash
python tests/run_tests.py
python -m pytest admin/tests/test_formatter.py -q   # 메시지 포맷 확인
python -m pytest admin/tests/test_scoring.py -q     # 퍼센타일 base · priority weight
python -m pytest admin/tests/test_ai_sort.py -q     # suitability · preview budget
python -m pytest admin/tests/test_selection_suitability.py -q
python main.py --dry-run                                  # 전체 파이프라인 (전송 없음)
python -m pytest admin/tests/test_telegram.py -q    # 텔레그램 1통 테스트
```

---

## 장애 대응

| 증상 | 확인 위치 |
|------|----------|
| 단계별 처리 건수 | `logs/log_{search_date}.txt` |
| 중간 데이터 | `output_json/YYYY-MM-DD/*.json` (`RESULTS_DIR`) |
| AI 사용량 | `output_json/YYYY-MM-DD/ai_usage.json` |
| Excel | `output_excel/[{search_date}] FICC_News.xlsx` (`OUTPUT_DIR`) |
| AI `http_429` / rate limit | 로그 `[AI] retryable http_429`·`Retry-After` sleep 후 회복 여부. 지속 시 `OPENAI_MIN_INTERVAL_SEC` 상향 |
| AI `quota_exceeded` | `ai_usage.json` error + OpenAI 계정 잔액/티어 (코드 재시도로 해결 불가) |
| 텔레그램 실패 | 로그 + `logs/telegram_failed_*.txt` |
| AI 요약 fallback | 로그 (`AI summary fallback`) |
| 검색 0건 | 로그의 검색 상태가 `empty`인지 `failed`인지 구분. `search_diagnostics.json`의 `error_type` 확인. 정상 0건이면 `query.json`과 수집 창 확인 |
| 조선/조선비즈/SBS Biz 본문 실패 | `04_*.json`의 `body`가 `failed: …`인지 확인. Fusion/AMP fallback은 `steps/body_fetch.py` |

참고: OpenAI API usage 확인 (https://platform.openai.com/settings/organization/usage)