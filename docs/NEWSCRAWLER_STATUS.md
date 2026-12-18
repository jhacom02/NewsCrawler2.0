# NewsCrawler 2.0 현황

최종 갱신: 2026-12-18

이 문서가 개발·검증 현황의 기준이다. 동작의 최종 근거는 코드, 설정, 그리고 아래 실행으로 다시 만들 수 있는 결과다. 문서에 적힌 수치만으로 성능을 개선했다고 보지 않는다.

상태 표기: `IMPLEMENTED` 코드 구현, `MOCK_VERIFIED` Mock 검증, `OFFLINE_VERIFIED` 저장 데이터 검증, `LIVE_VERIFIED` 외부 API·모델 검증, `NOT_RUN` 미실행, `DESIGN_ONLY` 설계만, `BLOCKED` 데이터 부족.

## 1. 목적과 설계 원칙

FICC 데스크가 당일 화제보다 발행·차환·유동성·규제·신용의 변화를 놓치지 않게 한다. 수집 건수를 늘리는 것이 목적이 아니다.

중복 탐지, 대표 기사 선정, 신규 정보 보호, 중요 기사 선정은 서로 다른 판단이다. 선정 품질을 이유로 중복 탐지 결과를 바꾸지 않는다. 정규화·대표 교체·정보 보호는 검증 전에는 Shadow다.

## 2. 현재 운영

2026-12-18 코드와 `.env`에서 확인한 값이다. 비밀키는 적지 않는다.

| 항목 | 값 | 상태 |
| --- | --- | --- |
| 프로필 | `legacy` | 운영 유지 |
| 스케줄러 | 작업 `\NewsCrawler2.0`, 매일 06:00, `run_daily.bat` | 작업은 유지. bat는 `tools/validation_daily.py`를 호출 |
| 결과 경로 | `output_json/`, `output_excel/` | 변경 없음 |
| 제목 | SequenceMatcher 0.8, Jaccard 0.6 | 유지 |
| 본문 | char n-gram 3–5, cosine 0.88, shadow 0.84, 이웃 10, 최소 300자 | 유지 |
| 모델 | `gpt-4o-mini` | 유지 |
| AI 한도 | 호출 40, 토큰 100000 | `.env` 값. 코드 기본 토큰 한도는 150000 |
| 운영 JSON | `query.json`, `noise_keyword.json`, `press.json`, `priority_press.json` | 수정하지 않음 |

실험(`--no-telegram`, `--dry-run`, `improved`)은 `--promote`가 없으면 날짜 루트로 승격하지 않는다. 이 규칙은 `common/run_context.py`에 있고 `MOCK_VERIFIED`다.

## 3. Phase

| Phase | 구현 | 이번 검증 |
| --- | --- | --- |
| 1 검색 상태, 페이지, URL, run 스냅샷 | IMPLEMENTED | 단위 테스트 MOCK_VERIFIED. 실 API와 과거 검색 건수 재현은 NOT_RUN |
| 2 쿼리 후보, 조건부 노이즈, 본문 상태, Shadow | IMPLEMENTED | 운영 쿼리·노이즈 파일은 유지. 저장본 검색어 집계는 OFFLINE_VERIFIED. 실검색은 NOT_RUN |
| 3 절대 중요도, 재분류, 미평가 자동 선정 금지 | IMPLEMENTED | 파서·선정 MOCK_VERIFIED. 모델 품질은 NOT_RUN |
| 4 요약·텔레그램 형식 | IMPLEMENTED | 분할 MOCK_VERIFIED. 실제 전송은 하지 않음 |
| 5 리뷰·오프라인 비교 | IMPLEMENTED | replay와 사람 라벨 집계 OFFLINE_VERIFIED. 화면 클릭은 NOT_RUN |
| 6 이슈 추적 | DESIGN_ONLY | 아래 12절. 코드 없음 |

구현 완료와 운영 전환은 다르다. 중복 탐지나 기사 선정이 좋아졌다는 결론은 내지 않는다.

## 4. 주요 변경과 근거

Phase 1–5에서 넣은 동작은 그대로다. 이번 후속 작업에서 추가로 바꾼 것은 다음이다.

- `steps/body_dedupe.py`는 정규화 함수, 대표 선정 함수, trace를 받을 수 있다. 인자를 주지 않으면 기존 수식·임계값·`pick_representative`다. 저장 `05_body_deduped.json` 103일과 불일치 0건이라 기본 경로가 과거 결과와 같다.
- 직접 계산하지 않은 대표 연결은 trace에서 `uncomputed`이고 유사도는 비운다. 기사에 남기는 기존 기록값 0은 호환을 위해 유지했고, 저장 JSON은 수정하지 않았다.
- `kind=experiment`는 새 날짜여도 날짜 루트로 올리지 않는다.
- `tools/pipeline_benchmark.py`와 `tools/query_benchmark.py`가 저장본을 측정한다. 결과는 `tmp/`에만 쓴다.

## 5. 중복 제거 알고리즘

라이브 경로는 바꾸지 않았다.

- 제목: 정규화 완전 일치, 또는 SequenceMatcher 0.8, 또는 토큰 Jaccard 0.6. 반대 신호는 유사도 0.
- 본문: SHA256 exact → 같은 카테고리에서 char n-gram TF-IDF → 희소 벡터 cosine 상위 이웃 → 0.88이면 Union-Find.
- TF는 원시 횟수, IDF는 `log((1+n)/(1+df))+1`, 그다음 L2. feature는 `adler32 % n_features`이고 상한 16384. `min_df` 미만은 가중 0.
- 대표는 언론사 priority, 발행 시각, `search_order` 순이다.
- 0.84는 이 알고리즘의 threshold shadow다. D1–D3의 정규화·대표·정보 보호와 섞지 않는다.

이론 문서 `docs/NewsCrawler_doc_deep.md`는 sklearn `TfidfVectorizer`와 `NearestNeighbors`를 예시로 든다. 코드는 그 예시가 아니다. 이론 문서는 수정하지 않았고, 예시를 구현으로 바꾸지도 않았다.

수식 확인은 `MOCK_VERIFIED`다. 같은 단어 벡터의 IDF·L2는 손으로 계산한 값과 맞고, 동일 본문 cosine은 1이다. 이웃 수가 문서 쌍 전체를 덮으면 top-k와 전수 cosine의 쌍이 같다. Union-Find는 A-B, B-C를 한 성분으로 잇는다. 같은 입력을 두 번 실행하면 drop이 같다.

## 6. Legacy와 Improved

| | legacy 운영 | improved |
| --- | --- | --- |
| 검색 | `NAVER_DISPLAY/START/END`, 창보다 오래된 첫 항목에서 페이지 중단 | display 100, 창에 닿을 때까지 이동, 일시 오류 재시도 |
| URL | query 제거 | 추적 파라미터만 제거 |
| 노이즈 | `noise_keyword.json` 부분문자열 | `noise_rules.json`. IRS는 연합인포맥스이고 제목이 `IRS 금리`로 시작할 때만 |
| 평가 | 카테고리 안 상대 순위. 1건이면 API 없이 `not_evaluated` | 다섯 점수의 합. 1건도 평가. 미평가·실패는 선정하지 않음 |
| 점수 | 퍼센타일 + 언론사 가산 | `importance_score`. 언론사 가산은 동점 순위에만 |
| 선정 | `suitability=low`만 제외하고 Top N | 중요도 65 미만은 비우고 정원을 채우지 않음 |
| 요약 | 문장당 50자 | 2–3불릿. 원문에 없는 수치면 보내지 않음 |

improved의 모델 품질은 `NOT_RUN`이다.

## 7. Shadow

| 정책 | 라이브 drop을 바꾸는가 | 이번 결과 |
| --- | --- | --- |
| 0.84 threshold | 아니오. `drop_candidate`만 | OFFLINE_VERIFIED. D0보다 제거 2990건 추가, 해제 0건 |
| 개선 정규화 | 아니오. 해시·TF-IDF에 넣지 않음 | OFFLINE_VERIFIED. 넣으면 결과가 달라지고 비열등이 아니다 |
| Shadow 대표 | 아니오 | OFFLINE_VERIFIED. 같은 멤버 군집의 대표 변경 0건 |
| 신규 정보 보호 | 아니오 | OFFLINE_VERIFIED. 후보 774건, `drop`이 거짓이 된 건 0건 |

세 정책 모두 운영에 넣지 않는다.

## 8. 2026-12-17 진단 스냅샷

아래 숫자는 그날 진단이 `logs/`와 `output_json/`을 집계한 값이다. 이번 replay가 다시 계산한 값이 아니다. 범위는 결과일 2026-07-15~2026-12-16이다. 이후 2026-12-17 폴더가 추가됐다.

- 로그 109개, 실행 블록 119. full 105, holiday_skip 9, zero_search 2, search_exception 1, started_no_steps 2.
- full 중앙값: 검색 512, 하드필터 180, 제목 중복 제거 162, 선정 21, 258초, 토큰 79669.
- AI 활성 7804건 중 low 2828, medium 2601, high 1651, not_evaluated 724.
- 선정 2036건 중 high 1313, medium 569, not_evaluated 109, low 45. low 45는 제외 규칙을 넣기 전 스냅샷이 섞인 것으로 진단이 적었다.
- 사람 라벨은 selection 42건이 모두 `important`, dedupe 97건(duplicate 69, not_duplicate 28).
- 검색 0건으로 기록된 실행은 2026-12-08, 2026-12-14. 원문 응답이 없어 재현은 BLOCKED.
- 2026-12-16은 오전에 텔레그램까지 간 실행과 오후 `--no-telegram` 실행이 있고, 디스크에 남은 날짜 루트는 오후 분이다.

진단이 적은 “검색 오류를 삼키고 0건으로 남긴다”는 그 시점의 코드 설명이다. 현재 `steps/search.py`는 `failed`, `partial`, `empty`를 구분한다. 그 구분의 실 API 확인은 NOT_RUN이다.

진단 CSV와 보고서 파일은 이 절과 사람 라벨의 원본(`output_json`의 review JSON)으로 옮긴 뒤 삭제했다. 운영 로그와 `output_json`은 삭제하지 않았다.

## 9. 오프라인 Replay

명령: `python tools/pipeline_benchmark.py --output-dir tmp/replay/full`

입력: `output_json/*/04_article_text_saved.json` 103일 전부. 제외 0일. 운영 파일 수정 시각 변경 0건. 외부 API는 호출하지 않았다.

D0는 현재 정규화·0.88·기존 대표다. D1은 정규화만 `normalize_body_shadow`로 바꾼다. D2는 D1 군집에 Shadow 대표만 바꾼다. D3는 D2 탐지를 유지하고 추가 수치가 있는 제거 기사를 보존 후보로만 표시한다. S084는 D0와 같은 top-k에서 임계값만 0.84다.

| 실험 | 유효 본문 | exact 제거 | TF-IDF 제거 | 후보 쌍 | 중복 그룹 | D0 대비 추가 제거 | D0 대비 추가 유지 | 대표 변경 | 정보 보호 후보 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| D0 | 9678 | 15 | 1791 | 44432 | 873 | 0 | 0 | 0 | 0 |
| D1 | 8157 | 52 | 1125 | 35811 | 641 | 2652 | 1760 | 0 | 0 |
| D2 | 8157 | 52 | 1125 | 35811 | 641 | 2652 | 1760 | 0 | 0 |
| D3 | 8157 | 52 | 1125 | 35811 | 641 | 2652 | 1760 | 0 | 774 |
| S084 | 9678 | 15 | 4781 | 44432 | 1116 | 2990 | 0 | 0 | 0 |

D0와 저장된 `05_body_deduped.json`의 본문 drop 사유는 103일 모두 일치했다. 재현은 OFFLINE_VERIFIED다.

D1은 유효 본문이 1521건 줄고, 제거 집합이 크게 바뀐다. 같은 멤버 군집 안에서 대표가 바뀐 경우는 0이다. 추가 제거 2652건을 본문 길이로 다시 갈랐다. Shadow 정규화 뒤 300자 미만이 된 기사는 2569건이고, 양쪽 본문이 모두 300자 이상인데 탐지 결과만 달라 추가로 제거된 기사는 83건이다. 추가 유지 1760건도 정규화로 300자를 회복한 1264건과, 양쪽이 유효한데 탐지에서 풀린 496건이다. 2569건은 중복을 더 찾은 결과가 아니다. 이 정규화를 라이브에 넣지 않는다. 구분 결과는 `tmp/dedupe_explain/normalization_vs_detection.json`이다. 알고리즘과 임계값은 바꾸지 않았고 103일 TF-IDF를 다시 돌리지 않았다.

D2의 대표 변경은 D1과 같은 멤버 집합 기준 0건이다. 저장 데이터에서는 priority와 발행 시각이 대표를 이미 갈라, 본문 유무와 `search_order`가 결과를 바꾸지 않았다.

D3 후보 774건의 `algorithm_drop`은 모두 true다. 근거 토큰은 금액 518건, 퍼센트 517건, bp 38건이 겹쳐 있다. 이 중 사람 중복 라벨이 붙은 후보는 19건이다. 774건은 신규 정보로 확정하지 않는다. 사람 라벨은 중복 여부만 말하고, 신규 정보 보호 가치와 다른 판단이다. 수요예측과 최종 발행, 검토와 확정을 문장 의미로 가른 분류는 NOT_RUN이다.

운영 오탐 3건은 모두 2026-07-15의 live_drop + not_duplicate다. 후보 A371, A492, A517의 대표는 A360이고 저장 유사도는 0.0이다. 같은 날 본문으로 군집을 다시 그었을 때 세 후보와 A360 사이에는 직접 계산된 유사도가 없다. 상태는 uncomputed다. 연결은 A371이 A420을 거쳐 A360에 닿고, A492와 A517은 A371과 A420을 거쳐 A360에 닿는다. 후보 본문은 삼성전자·SK하이닉스 단일종목 레버리지 ETF이고 대표 본문은 대출총량·주택금융 토론회다. 경로와 본문 앞부분은 `tmp/dedupe_explain/false_positive_paths.csv`다. 정보 보호 라벨은 비워 두었다. 임계값과 전이 결합은 바꾸지 않았다.

처리 시간은 D0 합 885.6초, D1 합 684.4초다. D2·D3·S084는 D0 또는 D1의 쌍을 다시 쓰지 않고 이어서 계산했다. tracemalloc 기준 하루 최대는 약 10.6MB, 중앙값은 약 5.9MB다. OS 전체 메모리는 재지 않았다.

바뀐 기사의 제목·본문 일부·유사도 상태는 `tmp/replay/full/dedupe_changed_cases.csv` 11814행이다. D2 행은 D1과 같은 제거 집합이다.

## 10. 테스트와 측정 범위

`python tests/run_tests.py`: 2026-12-18, 54 passed, 0 failed. 직전 44개를 유지하고 검증 기간 실행 순서, 승인 전 Legacy 유지, 수집 기간 고정, 실패 격리, 재시도 제한, 검색 시각 기록을 더했다. 기존 테스트를 지우거나 기준을 낮추지 않았다.

Mock으로 확인한 것: 텔레그램 분할이 네트워크를 호출하지 않음, 리뷰 라벨 저장이 다른 필드를 유지함, 라벨이 없으면 KPI가 NA, run id가 서로 다름, 실험이 날짜 루트로 승격되지 않음, 기존 `01_search_raw.json`이 유지됨, 체크포인트 로드가 파일을 바꾸지 않음, improved 예산 예약이 호출 전에 막힘, `--live`와 `--live-model`은 `--confirm-live` 없이 API를 호출하지 않음, 호출 한도에서 멈춤, `tmp/` 밖 결과 경로가 거부됨, 같은 URL이 두 검색어에 각각 남음, 블라인드 비교표에 프로필 이름이 없음, 55·65·75가 같은 점수를 다시 고름, 예산이 예약액보다 작으면 호출 0회와 미평가 건수를 기록함.

실측과 구분한다. 사람 라벨 precision은 OFFLINE_VERIFIED이고 모델 품질은 NOT_RUN이다.

사람 라벨 97쌍 중 live_drop은 duplicate 44, not_duplicate 3이다. 이 47쌍의 precision은 0.9362다. shadow_only 50쌍은 duplicate 25, not_duplicate 25이며 0.84 대역만 보여 준 표본이다. 모집단 Recall과 F1은 NA다. 저장 점수가 0인 라벨 쌍은 25개다. 그 0은 계산된 0과 미계산 전이를 구분하지 않으므로 원본을 고치지 않았다. 직접 점수가 있는 쌍은 72개다.

화면에서 라벨을 눌러 저장하는 검증은 NOT_RUN이다. 저장 함수는 MOCK_VERIFIED다.

## 11. 알려진 문제와 미검증

- legacy URL은 query를 버려 `idxno`가 다른 기사가 한 키가 될 수 있다. 저장된 충돌 건수는 진단 당시 미확인이고 이번에도 재현하지 않았다.
- 저장된 `01_search_raw.json`은 검색어 사이 URL 중복을 먼저 지운 결과다. 하루 안에서 같은 링크가 두 검색어에 남은 경우는 0건이다. 실검색 비교는 그 제거 전에 검색어별로 기록한다. 도구는 준비됐고 실 API는 NOT_RUN이다.
- legacy는 기사가 1건이면 평가 없이 선정될 수 있다.
- `BOILERPLATE_PATTERN`은 라이브 정규화에 남아 있다. D1로 바꾸면 위 표처럼 탐지가 달라진다.
- 여섯 언론사 본문 실패의 실시간 원인은 NOT_RUN이다. 우회 코드는 없다.
- 중요도 55·65·75 비교 도구는 같은 improved 점수를 다시 고르도록 준비됐다. 실제 모델 점수는 NOT_RUN이다. 운영·코드 기본은 65다.
- 관리자 화면 클릭은 NOT_RUN이다.

## 12. Phase 6

DESIGN_ONLY. 구현하지 않았다.

같은 `article_key`는 같은 기사다. 발행 주체·상품·만기·이벤트와 본문 수치가 이어질 때만 theme 후보다. 제목 유사도나 본문 cosine만으로 theme을 확정하지 않는다. 중복 판정과 이슈 연결은 별도다. 테마 저장소, 주간 배치, 주간 텔레그램은 사람 평가 전에 만들지 않는다.

## 13. 운영 전환 전에 남은 것

1. D1 정규화는 유효 본문과 제거 집합을 바꾸므로 라이브에 넣지 않는다.
2. D2는 이 저장본에서 대표를 바꾸지 않았다. 본문 수집에 실패한 대표가 섞인 새 표본이 생기기 전에는 교체 근거가 없다.
3. D3 후보 774건에 대한 사람 판정이 없다. 탐지 drop은 유지한다.
4. 검색 파일럿과 모델 파일럿은 14절 명령으로 실행할 수 있다. 둘 다 이번 단계에서 실 API를 호출하지 않았다. `--promote`, 프로필 전환, 스케줄러 변경, 텔레그램 발송은 하지 않는다.
5. 검색어 실호출은 과거 0건 응답을 재현하지 못한다. 새 수집 창에서 검색어별 결과를 비교한다.
6. 파일럿에서 legacy 대비 중요 기사 누락이 늘거나, 불필요 기사가 늘거나, 수치·요약이 틀리면 improved를 운영으로 바꾸지 않는다. 검색 파일럿에서 고유 기사가 늘어도 날짜 창과 하드필터 뒤 건수를 같이 본다. 그 전에는 운영 프로필을 legacy로 둔다.

## 14. Benchmark 실행과 비용

저장본만 다시 보려면:

```bash
python tools/pipeline_benchmark.py --output-dir tmp/replay/full
python tools/query_benchmark.py --output-dir tmp/query_benchmark/full
```

검색 파일럿은 `--confirm-live`가 있을 때만 NAVER를 호출한다. 이번 작업에서는 실행하지 않았다. 운영 `query.json`과 `noise_keyword.json`은 수정하지 않는다. 같은 URL은 검색어마다 따로 남는다. 한 페이지는 display 10이다. 호출은 `--max-calls`에서 멈추고 300을 넘기면 시작하지 않는다.

```bash
python tools/query_benchmark.py --live --confirm-live --max-calls 8 --pages 1 --output-dir tmp/query_benchmark_live/pilot
```

비교 검색어 8개, 예상 호출 8회, 페이지 1. 대상은 `국고채 금리`, `국채선물 저평가`, `달러원`, `달러-원 NDF`, `IRS 금리`, `은행 외화조달`, `배출권 경매`, `금융권 AI 보안`이다. 결과의 `api_total`, 반환 수, 기간 내 수, 검색어 내부 중복, 검색어 간 고유 기여, legacy·improved 하드필터 후 건수, 페이지 소진, 정상 0건·API 오류·파싱 오류를 구분한다. IRS 검색 자체는 남기고, 연합인포맥스 IRS 데일리 시황만 하드필터 열에서 제외된다. 추가 페이지는 필요한 검색어만 `--only "검색어" --pages 2 --max-calls 2`로 다시 실행한다.

모델 파일럿은 `--live-model --confirm-live`가 있을 때만 OpenAI를 호출한다. 승인 없는 실행은 종료 코드 2다. 이번 작업에서는 실호출하지 않았다. 표본은 본문이 있는 important 라벨 기사 4건이고, 두 프로필이 같은 본문과 같은 시점을 본다. 선정 여부와 요약은 그 4건에서 따로 기록한다. 요약 호출은 고른 기사만이 아니라 같은 4건에 한다. 검색 결과와 선정 결과는 서로 다른 명령으로 잰다.

```bash
python tools/pipeline_benchmark.py --live-model --confirm-live --sample-size 4 --budget-tokens 12000 --max-calls 8 --output-dir tmp/model_benchmark/pilot
```

프로필당 호출 상한 8회, 토큰 예산 12000. 4건이면 정렬 1회와 요약 4회로 프로필당 5회, 양쪽 10회가 예상 호출이다. 양쪽 합계 상한은 16회, 토큰 24000이다. 호출 전 입력 추정은 500+기사수×400이고, 여기에 요약 예약 8000을 더해 예산을 넘으면 그 프로필은 호출하지 않고 미평가 건수를 남긴다. 이 추정은 실측 토큰이 아니다. 운영 한도 100000과 호출 40은 바꾸지 않는다. 55·65·75는 같은 improved 점수로 다시 고른다. 부정 라벨이 0건이므로 선정 Precision·Recall은 NA다. `blind_review.csv`에는 프로필 이름이 없다. `threshold_reuse.csv`는 improved 쪽 글자만 적고, `blind_key.json`은 글자와 프로필을 잇는다. 둘 다 블라인드 리뷰 뒤에 연다. 텔레그램, 스케줄러, `--promote`는 이 명령에 없다.

저장 `ai_usage.json` 103일: 호출 2747, 입력 토큰 7485825, 출력 토큰 372391, 합계 7858216. 최대일은 2026-11-15의 100610으로, 운영 한도 100000을 610 넘는다. 한 호출의 응답이 검사 뒤에 기록되면 한도가 이 정도로 넘을 수 있다. 한도를 올리지 않았다. 달러 비용은 가격표를 적용하지 않아 NOT_RUN이다.

운영 improved는 정렬 전에 요약용 8000토큰을 예약한다. 운영 legacy는 그 예약을 하지 않는다. 모델 파일럿은 두 프로필 모두 호출 전에 입력 추정과 요약 예약을 검사한다. 같은 후보의 실측 비용 차이는 NOT_RUN이다.

검색어 저장본은 67개 쿼리, 51059건이다. `api_total`, 페이지 소진, 정상 0건, API 오류는 원문이 없어 NA다. 날짜를 합치면 링크가 겹치는 쿼리 쌍이 20개고, 가장 많은 쌍은 `달러 조달`과 `외화 유동성` 25건이다. 하루 안의 공유 링크는 0건이다.

## 15. 변경 이력

- 2026-12-17: 저장 데이터 진단. 수치의 범위는 8절.
- 2026-12-18: Phase 1–5 구현, Phase 6은 설계만. 운영은 legacy.
- 2026-12-18: 103일 D0–D3·S084 replay, 사람 라벨 집계, benchmark를 저장본 측정으로 바꿈, 실험 실행의 날짜 루트 승격을 막음. 모델·검색 실호출은 하지 않음.
- 2026-12-18: D1 추가 제거를 길이 부족 2569건과 탐지 차이 83건으로 구분. 운영 오탐 3건은 직접 유사도 없는 전이 결합으로 확인. 검색·모델 파일럿은 승인 명령과 별도 예산으로 준비. 실 API는 호출하지 않음.
- 2026-12-18: 2026-12-21~2026-12-31 영업일에 Legacy 다음 Improved를 같은 수집 기간으로 실행하도록 준비. Improved 실호출은 승인 파일 뒤에만 시작. 파일럿과 승인 파일은 아직 없음.
- 2026-12-18: 매일 실행이 끝난 뒤 `_GoogleDrive\NewsCrawler2.0`으로 단방향 로컬 복사를 추가. 클라우드 업로드 완료는 확인하지 않음.

## 16. 실증 검증 기간

검증 실행일은 2026-12-21, 22, 23, 24, 28, 29, 30, 31이다. 12-25는 기독탄신일, 12-26과 12-27은 주말이라 기존 휴일 규칙으로 둘 다 실행하지 않는다. 8일보다 줄면 종료 분석에 그 날짜를 적는다.

같은 수집 기간 비교와 같은 후보 비교는 다른 실험이다. 자동 실행은 두 프로필이 각자 검색한다. 모델 파일럿은 저장해 둔 같은 기사 4건을 비교한다.

스케줄 작업 `\NewsCrawler2.0`은 그대로다. 매일 06:00, 계정 `HANNAH\user`, 시작 위치 `NewsCrawler2.0`, 반복 없음, 실행 파일 `run_daily.bat`이다. bat는 `.venv\Scripts\python.exe tools\validation_daily.py`를 호출한다. 작업의 배터리 중지와 72시간 제한은 기존 값이며 바꾸지 않았다.

승인 파일 `output_json/_validation/live_comparison_approved.json`이 없으면 검증 기간에도 Legacy만 실행한다. 오늘 `--plan` 결과는 Legacy만 실행이다.

```bash
python tools/validation_daily.py --approve-live
```

승인 뒤 영업일 순서:

1. 수집 창을 `output_json/_validation/{실행일}.json`에 한 번 적고 두 프로필이 그 날짜를 쓴다.
2. Legacy는 기존 경로로 실행하고 텔레그램을 보낸다.
3. Improved는 `--profile improved --no-telegram --no-excel`에 해당하는 인자로 이어서 실행한다. `--promote`는 쓰지 않는다. dry-run이 아니다.
4. 한 프로필이 실패해도 다른 프로필의 저장 파일을 지우거나 날짜 루트를 덮어쓰지 않는다.
5. 같은 날 이미 시작했거나 끝난 프로필은 다시 실행하지 않는다. `--retry-failed`만 실패 프로필을 한 번 더 실행한다.
6. 2027-01-01부터는 Improved를 시작하지 않고 Legacy만 남긴다.

12-21의 수집 창은 12-18~12-20이다. 12-28의 수집 창은 12-24~12-27이다. 나머지 실행일은 전일 하루다. 이 창은 실행 시각을 비슷하게 맞춘 것이 아니라 같은 시작일·종료일이다. 검색어별 첫 요청 시각은 `search_diagnostics.json`의 `requested_at`에 남는다. 검증 실행은 검색어 간 중복 제거 전 링크를 `in_window_links`에 남긴다.

저장 위치:

- Legacy 결과 `output_json/{search_date}/`, 로그 `logs/log_{search_date}.txt`, Excel `output_excel/`
- Improved 결과 `output_json/validation_improved/{search_date}/runs/{run_id}/`
- Improved 로그 `logs/improved/log_{search_date}.txt`
- Improved 텔레그램 문안 `11_telegram_payload.json`. 네트워크 발송은 하지 않는다.
- 실행 manifest의 `fingerprint`에 코드 리비전, 모델, 프롬프트 해시, Threshold, 토큰 한도가 있다.

프로필별 설정 상한은 호출 40회, 토큰 100000이다. 하루 두 프로필의 설정 상한을 더하면 호출 80회, 토큰 200000이다. 이것은 설정 한도이며 실제 사용량의 최대값이 아니다. 2026-11-15 Legacy 기록은 100610으로 한도를 610 넘긴 적이 있다. 운영 한도는 올리지 않았다. 파일럿 예산 12000토큰·8호출은 이 정규 실행 예산과 별도다.

NAVER는 두 프로필이 같은 키를 차례로 쓴다. 운영 검색어는 7개 카테고리, 59개다. Improved의 코드 상한은 실행당 2000요청이고 Legacy 코드에는 요청 상한이 없다. 계정 일일 허용량은 저장소에 없어 여기서 수치로 정하지 않는다. 달러 비용도 가격표를 적용하지 않아 계산하지 않았다.

D1~D3, S084, 검색어, 모델, 프롬프트, Threshold, 선정 규칙, 토큰 한도는 검증 기간 동안 바꾸지 않는다. Phase 6은 구현하지 않는다. 운영 프로필 기본값은 legacy다.

종료 후 집계 파일 6개의 재료는 위 체크포인트에 있다. `profile_comparison.csv`, `article_comparison.csv`, `query_comparison.csv`, `review_cases.csv`, `review_manifest.json`은 이번 단계에서 만들지 않는다. 선정·미선정·한쪽만 수집·필터 제외는 단계 JSON의 `drop`과 `09_top3_selected.json`으로 구분한다. 사람 라벨은 운영 날짜 루트의 review JSON에 남고 Improved 결과가 그 파일을 덮어쓰지 않는다.

파일럿은 아직 실 API로 실행하지 않았다. 자동 실행을 허용하기 전에 아래를 먼저 실행할 수 있다.

```bash
python tools/query_benchmark.py --live --confirm-live --max-calls 8 --pages 1 --output-dir tmp/query_benchmark_live/pilot
python tools/pipeline_benchmark.py --live-model --confirm-live --sample-size 4 --budget-tokens 12000 --max-calls 8 --output-dir tmp/model_benchmark/pilot
```

검색 파일럿은 NAVER 8회, 검색어당 1페이지다. 모델 파일럿은 같은 본문 4건, 프로필당 예상 5회·상한 8회·12000토큰, 전체 예상 10회·상한 16회·24000토큰이다. 이 명령은 승인 없이 실행하지 않았고 Mock 통과와 실호출 성공은 다르다.

## 17. Google Drive 로컬 복사

원본 `D:\Hannah\MyCodes\MyGit\NewsCrawler2.0`을 `D:\Hannah\MyCodes\MyGit\_GoogleDrive\NewsCrawler2.0`으로만 복사한다. 방향은 원본에서 대상이다. 대상 파일을 원본으로 되돌리지 않고, 원본은 수정하거나 삭제하지 않는다. `/MIR`과 `/PURGE`는 쓰지 않는다. 클라우드 업로드가 끝났는지는 이 스크립트가 확인하지 않는다.

`run_daily.bat`는 Legacy와 Improved를 끝낸 뒤 `sync_google_drive.ps1`을 호출한다. 한 프로필이 실패해도 그 시점의 로그와 결과를 복사한다. 복사 실패는 경고만 남기고 크롤러 종료 코드와 텔레그램 발송을 바꾸지 않는다.

수동 실행:

```powershell
powershell.exe -NoProfile -File ".\sync_google_drive.ps1"
```

`tmp` 아래의 추가 결과만 더 복사할 때는 `-ExtraTmp tmp\replay\full`처럼 넘긴다. `tmp` 전체는 복사하지 않는다.

복사 대상은 `common`, `steps`, `admin`, `tools`, `tests`, `docs`, `config`, `logs`, `output_json`, `output_excel`, 루트의 소스·설정 예제·실행 스크립트, 그리고 있을 때만 `tmp\final_review`다. 종료 후 비교 파일 6개 중 `docs\NEWSCRAWLER_STATUS.md`는 복사됐다. 나머지 5개 파일은 아직 없으며, 루트나 `docs`나 `tmp\final_review`에 생기면 같은 스크립트가 복사한다.

제외 대상은 `.env`, `.git`, `.venv`, `venv`, `__pycache__`, `.pytest_cache`, `node_modules`, IDE 캐시, `admin\telegram_admin\subscribers`, `*.tmp`다. junction과 symbolic link는 따라가지 않는다. 같은 복사가 이미 실행 중이면 두 번째 실행은 건너뛴다.

2026-12-18 최초 로컬 복사 결과: 실패 없음. `output_json` 1541개 파일은 다시 비교했을 때 추가 복사 0건이다. `common\settings.py`는 복사됐다. 비밀값으로 복사하지 않은 파일은 `logs\log_2026-11-30.txt` 하나이고 사유는 `telegram_bot`이다. 구독자 목록 디렉터리는 복사하지 않았다. `.env`, `.git`, `.venv`는 대상에 없다. 복사 도중 대상에만 보였던 `output_json\2026-10-18\desktop.ini`는 스크립트가 삭제하지 않았고, 마지막 검사의 추가 파일은 0건이다. 원본의 수정 시각은 복사 전후가 같았다. MyGit의 다른 프로젝트는 복사하지 않았다.

대상의 `_GoogleDrive` 쪽에 Drive 앱의 `.tmp.driveupload`가 보였다. 웹에서 폴더가 보이는지와 업로드가 끝났는지는 따로 확인해야 한다.

이전의 진행·계획·구현·검증 문서와 `THEME_TRACKING_DESIGN.md`, `docs/DEDUPE_IMPLEMENTATION_NOTES.md`의 내용은 이 파일로 옮긴 뒤 삭제했다.
