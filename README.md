# FICC News Crawler (NewsCrawlerMB)

네이버 뉴스 API로 FICC 관련 뉴스를 수집하고, 중요 기사를 선별·AI 요약한 뒤 **텔레그램**으로 전송하는 자동화 도구입니다.

---

## 프로젝트 구조

```
NewsCrawlerMB/
└── NewsCrawlerMB/
    ├── main.py                  # 파이프라인 진입점 (CLI)
    ├── config.py                # 중앙 설정
    ├── crawler.py               # 네이버 API 크롤링
    ├── filter.py                # lookback, 중복 제거
    ├── scorer.py                # 중요도 점수, Top N 선별
    ├── summarizer.py            # OpenAI 100자 요약
    ├── formatter.py             # 텔레그램 메시지 포맷
    ├── telegram_sender.py       # 텔레그램 Bot API 전송
    ├── test_telegram.py         # 텔레그램 전송 테스트
    ├── test_formatter.py        # 포맷터 테스트
    ├── run_daily.bat            # Windows 스케줄러용 배치
    ├── requirements.txt
    ├── .env.example
    ├── json/
    │   ├── query.json           # 카테고리별 검색 키워드
    │   └── press.json           # 언론사 도메인 화이트리스트
    └── logs/
        ├── run_YYYYMMDD.log
        └── telegram_failed_YYYYMMDD_HHMMSS.txt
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

`.env.example`을 복사해 프로젝트 루트에 `.env`를 만들고 값을 입력합니다.

```env
NAVER_CLIENT_ID=your_client_id
NAVER_CLIENT_SECRET=your_client_secret
JSON_DIR=C:\path\to\NewsCrawlerMB\NewsCrawlerMB\json

OPENAI_API_KEY=your_openai_key

TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_CHAT_ID=your_chat_id
```

`JSON_DIR`을 비워 두면 프로젝트 루트의 `json/` 폴더를 자동으로 사용합니다.

### 3. 실행

```bash
python main.py                  # 기본: 텔레그램 전송
python main.py --dry-run        # 메시지 콘솔 출력만
python main.py --no-telegram    # 텔레그램 전송 없이 실행 (로그만)
```

---

## 텔레그램 봇 설정

### 1. 봇 생성

1. 텔레그램에서 [@BotFather](https://t.me/BotFather) 검색
2. `/newbot` 입력 후 봇 이름·username 설정
3. 발급된 **Bot Token**을 `TELEGRAM_BOT_TOKEN`에 저장

### 2. Chat ID 확인

1. 생성한 봇과 대화를 시작 (`/start` 전송)
2. 브라우저에서 아래 URL 접속:

```
https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates
```

3. 응답 JSON의 `message.chat.id` 값을 `TELEGRAM_CHAT_ID`에 저장

4. 생성 완료: FICCNewsCrawler

### 3. 전송 테스트

```bash
python test_telegram.py
```

---

## 파이프라인

```
크롤링 → 26시간 필터 → 점수 계산 → 중복 제거
  → 카테고리당 Top 3 (min_score 55) → 전체 21건 상한
  → OpenAI 100자 요약 → 메시지 포맷 → 텔레그램 2통 전송
```

### 메시지 템플릿

```
[YYYY-MM-DD] FICC 뉴스

[채권/금리]
https://news.einfomax.co.kr/news/articleView.html?idxno=4423971
미·이란 군사 충돌 격화에 코스피 4.5% 폭락…매도 사이드카 발동
- 요약: 초장기 금리 상승에 커브 스티프닝 압력 확대, 장기물 수급 부담 부각
```

- plain text 전송 (`parse_mode` 미사용)
- 3500자 기준 분할, 최대 2통
- 기사 block 단위로 분할 (중간 절단 방지)

---

## Windows 작업 스케줄러 등록

1. **작업 스케줄러** 실행 → **기본 작업 만들기**
2. 이름: `FICC News Telegram`
3. 트리거: **매일** 오전 **05:00**
4. 동작: **프로그램 시작**
   - 프로그램: `C:\path\to\NewsCrawlerMB\NewsCrawlerMB\run_daily.bat`
   - 시작 위치: `C:\path\to\NewsCrawlerMB\NewsCrawlerMB`
5. 완료

로그는 `logs/run_YYYYMMDD.log`에 저장됩니다.

---

## 테스트

```bash
python test_formatter.py        # 포맷터 결과 확인
python main.py --dry-run        # 전체 파이프라인 (전송 없음)
python test_telegram.py         # 텔레그램 1통 테스트 전송
```

---

## 장애 대응

| 증상 | 확인 위치 |
|------|----------|
| 배치 실행 실패 | `logs/run_YYYYMMDD.log` |
| 텔레그램 전송 실패 | 콘솔 로그 + `logs/telegram_failed_*.txt` |
| 요약 실패 | description fallback 자동 적용 (콘솔 로그) |
| 기사 0건 | NAVER API 키, lookback 26시간, press.json 확인 |

---

## 설정 (`config.py`)

| 키 | 기본값 | 설명 |
|----|--------|------|
| `lookback_hours` | 26 | 수집 시간 범위 |
| `category_max_items` | 3 | 카테고리당 최대 기사 |
| `total_max_items` | 21 | 전체 최대 기사 |
| `min_score` | 55 | 최소 중요도 점수 |
| `summary_max_chars` | 100 | AI 요약 글자 수 |
| `telegram_max_chars` | 3500 | 메시지 분할 기준 |
| `telegram_max_messages` | 2 | 최대 전송 통수 |
