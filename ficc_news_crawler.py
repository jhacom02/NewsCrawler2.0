# -*- coding: utf-8 -*-

from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from http.client import RemoteDisconnected
from difflib import SequenceMatcher
import re
import os
import json
import html
from datetime import datetime, date, timedelta
import time
import pandas as pd
import unicodedata
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Border, Side, Font, PatternFill


PRESS_MAP_DIR = r"D:/Hannah/MyCodes/MyPractice/news_crawler"
OUTPUT_DIR = r"D:/Hannah/MyCodes/MyPractice/news_crawler/results"

os.makedirs(PRESS_MAP_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)

CLIENT_ID = os.getenv("NAVER_CLIENT_ID")
CLIENT_SECRET = os.getenv("NAVER_CLIENT_SECRET")

if not CLIENT_ID or not CLIENT_SECRET:
    raise ValueError("Cannot read the ENV file")


target_date = date.today() - timedelta(days=1)
target_weekday = target_date.weekday()

if target_weekday == 6:
    start_date = target_date - timedelta(days=2)
elif target_weekday == 5:
    start_date = target_date - timedelta(days=1)
else:
    start_date = target_date

end_date = target_date

display = 10
start = 1
end = 100
sleep_sec = 0.1

remove_tag = re.compile(r"<.*?>")

press_map_file = os.path.join(PRESS_MAP_DIR, "press_map_new.json")

if os.path.exists(press_map_file):
    with open(press_map_file, "r", encoding="utf-8") as f:
        press_map = json.load(f)
else:
    press_map = {}


# 중복 제거 기준값 (SEQ: 문자 배열 유사도 / JACCARD: 단어 겹침 비율)
SEQ_THRESHOLD = 0.86
JACCARD_THRESHOLD = 0.75


# 연합인포맥스 우선
PRESS_PRIORITY = {
    "연합인포맥스": 0,
    "연합뉴스": 1,
    "한국경제": 2,
    "매일경제": 3,
    "이데일리": 4,
    "머니투데이": 5,
    "서울경제": 6,
}


# 문자 유사도 계산 시 방향성 반대 제외
OPPOSITE_PAIRS = [
    ("상승", "하락"),
    ("오름", "내림"),
    ("강세", "약세"),
    ("급등", "급락"),
    ("확대", "축소"),
    ("인상", "인하"),
    ("상향", "하향"),
    ("매수", "매도"),
    ("개선", "악화"),
    ("둔화", "가속"),
    ("흑자", "적자"),
]


def get_press_rank(press_name: str) -> int:
    return PRESS_PRIORITY.get(press_name, 99)


def normalize_title(title: str) -> str:
    t = unicodedata.normalize("NFKC", title)
    t = re.sub(r"^\[[^\]]+\]\s*", "", t)
    t = re.sub(r"\([^)]+\)$", "", t)
    t = re.sub(r"\s+", " ", t)
    t = t.strip().lower()
    return t


def normalize_url(url: str) -> str:
    if not url:
        return ""

    parsed = urlparse(url)
    domain = re.sub(r"^(www\.)?", "", parsed.netloc)
    path = parsed.path.rstrip("/")

    return f"{domain}{path}"


def normalize_title_for_similarity(title: str) -> str:
    t = unicodedata.normalize("NFKC", title)
    t = html.unescape(t)
    t = re.sub(remove_tag, "", t)

    # 국가 약칭 정리
    t = t.replace("美", "미국")
    t = t.replace("中", "중국")
    t = t.replace("日", "일본")
    t = t.replace("韓", "한국")
    t = t.replace("英", "영국")

    # FICC 자주 쓰는 표현 정리
    t = t.replace("원/달러", "원달러")
    t = t.replace("달러/원", "달러원")
    t = t.replace("원·달러", "원달러")
    t = t.replace("국채금리", "국채 금리")
    t = t.replace("미 국채", "미국채")
    t = t.replace("신용스프레드", "신용 스프레드")

    # 제목 앞머리 제거
    t = re.sub(r"^\[[^\]]+\]\s*", "", t)

    # 속보/단독/종합/보도형 꼬리표 제거
    t = re.sub(r"\b(속보|단독|종합|1보|2보|3보)\b", "", t)

    # 괄호 안 표현 제거
    t = re.sub(r"\([^)]*\)", "", t)
    t = re.sub(r"\[[^\]]*\]", "", t)

    # 특수문자 정리
    t = re.sub(r"[\"'“”‘’…·ㆍ,.\-_/|:;!?]", " ", t)
    t = re.sub(r"\s+", " ", t)

    return t.strip().lower()


def token_jaccard(a: str, b: str) -> float:
    a_tokens = set(a.split())
    b_tokens = set(b.split())

    if not a_tokens or not b_tokens:
        return 0.0

    return len(a_tokens & b_tokens) / len(a_tokens | b_tokens)


def has_opposite_signal(a: str, b: str) -> bool:
    for x, y in OPPOSITE_PAIRS:
        a_has_x = x in a
        a_has_y = y in a
        b_has_x = x in b
        b_has_y = y in b

        if a_has_x and not a_has_y and b_has_y and not b_has_x:
            return True

        if a_has_y and not a_has_x and b_has_x and not b_has_y:
            return True

    return False


def is_similar_title(title_a: str, title_b: str) -> bool:
    a = normalize_title_for_similarity(title_a)
    b = normalize_title_for_similarity(title_b)

    if not a or not b:
        return False

    if a == b:
        return True
    
    # 방향성 반대 추적
    if has_opposite_signal(a, b):
        return False

    seq_score = SequenceMatcher(None, a, b).ratio()
    jaccard_score = token_jaccard(a, b)

    return seq_score >= SEQ_THRESHOLD or jaccard_score >= JACCARD_THRESHOLD


def crawl(query_dict):
    datas = []

    print("Crawling is started ...")
    print(f"Target Date : {start_date} ~ {end_date}")
    print()

    num = 0

    for category, query_list in query_dict.items():
        print(f"========== [{category}] ==========")

        for query in query_list:
            num += 1
            encoded_query = quote(query)

            print(f"[Query {num}] {category} / {query}")

            for start_index in range(start, end + 1, display):
                url = (
                    "https://openapi.naver.com/v1/search/news.json"
                    f"?query={encoded_query}&display={display}&start={start_index}&sort=date"
                )

                req = Request(url)
                req.add_header("X-Naver-Client-Id", CLIENT_ID)
                req.add_header("X-Naver-Client-Secret", CLIENT_SECRET)
                req.add_header("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
                req.add_header("Connection", "close")

                try:
                    with urlopen(req, timeout=10) as resp:
                        if resp.status != 200:
                            body = resp.read()
                            try:
                                print(" [Error]", resp.status, body.decode("utf-8"))
                            except Exception:
                                print(" [Error]", resp.status, body)
                            break

                        data = json.loads(resp.read().decode("utf-8"))
                        items = data.get("items", [])

                        if not items:
                            break

                        for item in items:
                            raw_date = item.get("pubDate", "")

                            try:
                                dt = datetime.strptime(raw_date, "%a, %d %b %Y %H:%M:%S %z")
                                pub_date = dt.strftime("%Y-%m-%d %H:%M")
                            except ValueError:
                                continue

                            if not (start_date <= dt.date() <= end_date):
                                continue

                            title = html.unescape(re.sub(remove_tag, "", item.get("title", "")))
                            link = item.get("originallink") or item.get("link", "")

                            domain = urlparse(link).netloc
                            domain = re.sub(r"^(www\.)?", "", domain)

                            if domain not in press_map:
                                continue

                            press_name = press_map[domain]
                            norm_title = normalize_title(title)

                            datas.append([
                                category,
                                pub_date,
                                title,
                                press_name,
                                link,
                                norm_title
                            ])

                except RemoteDisconnected as e:
                    print(f"RemoteDisconnected: {e}")
                    break

                except HTTPError as e:
                    err = e.read()
                    try:
                        print("HTTPError:", e.code, e.reason, err.decode("utf-8"))
                    except Exception:
                        print("HTTPError:", e.code, e.reason, err)
                    break

                except URLError as e:
                    print("URLError:", e.reason)
                    break

                time.sleep(sleep_sec)

        print(f" - {category} crawling done")
        print()

    print("Crawling is done successfully!")
    return datas


# 연합인포맥스 우선 + 제목 유사도 + 단어 겹침 비율 + opposite pair 반영
def dedupe_articles(web_df: pd.DataFrame) -> pd.DataFrame:
    if web_df.empty:
        return web_df

    df = web_df.copy()

    df["_PressRank"] = df["Press"].apply(get_press_rank)
    df["_PubDay"] = df["Date"].str[:10]
    df["_NormUrl"] = df["Link"].apply(normalize_url)

    df["_UrlDedupKey"] = df["_NormUrl"]
    empty_url_mask = df["_UrlDedupKey"].eq("")
    df.loc[empty_url_mask, "_UrlDedupKey"] = "EMPTY_URL_" + df.loc[empty_url_mask].index.astype(str)

    # 연합인포맥스 우선
    df = df.sort_values(
        by=["_PressRank", "Date"],
        ascending=[True, False]
    ).reset_index(drop=True)

    # URL 중복 제거
    df = df.drop_duplicates(subset=["_UrlDedupKey"], keep="first").reset_index(drop=True)

    kept_indices = []

    # 날짜별로 제목 유사도 중복 제거
    for pub_day, day_df in df.groupby("_PubDay", sort=False):
        day_df = day_df.sort_values(
            by=["_PressRank", "Date"],
            ascending=[True, False]
        )

        day_kept_indices = []

        for idx, row in day_df.iterrows():
            is_duplicate = False

            for kept_idx in day_kept_indices:
                kept_row = df.loc[kept_idx]

                if is_similar_title(row["Title"], kept_row["Title"]):
                    is_duplicate = True
                    break

            if not is_duplicate:
                day_kept_indices.append(idx)
                kept_indices.append(idx)

    result_df = df.loc[kept_indices].copy()

    result_df = result_df.drop(
        columns=["_PressRank", "_PubDay", "_NormUrl", "_UrlDedupKey"],
        errors="ignore"
    )

    result_df = (
        result_df
        .sort_values(by="Date", ascending=False)
        .reset_index(drop=True)
    )

    return result_df


def style_worksheet(ws):
    ws.column_dimensions["A"].width = 17
    ws.column_dimensions["B"].width = 70
    ws.column_dimensions["C"].width = 17
    ws.column_dimensions["D"].width = 70

    center_align = Alignment(horizontal="center", vertical="center", wrap_text=False)
    thin_border = Border(
        left=Side(style="thin"),
        right=Side(style="thin"),
        top=Side(style="thin"),
        bottom=Side(style="thin"),
    )
    header_fill = PatternFill(fill_type="solid", fgColor="D9D9D9")
    normal_font = Font(color="000000")
    bold_font = Font(bold=True, color="000000")

    for row in ws.iter_rows():
        for cell in row:
            cell.alignment = center_align
            cell.border = thin_border
            cell.font = normal_font

    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = bold_font

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def makefile(crawling_results, query_dict):
    file_name = f"[{end_date}] FICC_News.xlsx"
    file_path = os.path.join(OUTPUT_DIR, file_name)

    columns = ["Category", "Date", "Title", "Press", "Link", "NormTitle"]
    web_df = pd.DataFrame(crawling_results, columns=columns)

    if web_df.empty:
        print("No news saved")
        return

    before_cnt = len(web_df)

    web_df = dedupe_articles(web_df)

    after_cnt = len(web_df)

    with pd.ExcelWriter(file_path, engine="openpyxl") as writer:
        for category in query_dict.keys():
            category_df = web_df[web_df["Category"] == category].copy()

            save_df = category_df[["Date", "Title", "Press", "Link"]]

            if save_df.empty:
                save_df = pd.DataFrame(columns=["Date", "Title", "Press", "Link"])

            sheet_name = category[:31]
            save_df.to_excel(writer, sheet_name=sheet_name, index=False)

    wb = load_workbook(file_path)

    for ws in wb.worksheets:
        style_worksheet(ws)

    wb.save(file_path)

    print()
    print(f"======== 총 {after_cnt}건 저장 ========")
    print(f"File name: {file_name}")
    print(f"Removed duplicates: {before_cnt - after_cnt}건")
    print(f"Count by categories: ")

    for category in query_dict.keys():
        cnt = len(web_df[web_df["Category"] == category])
        print(f"- {category}: {cnt}건")


fixed_query = {
    "Rates": [
        "국고채 입찰", "국고채 수급", "국채선물",
        "장기물 수요", "초장기채", "국채 바이백",
        "통안채 입찰", "통안채 발행",
        "금리 커브", "커브 스티프닝", "커브 플래트닝",
        "IRS 금리", "IRS 스프레드", "스왑레이트",
        "스왑베이시스", "CD-KTB", "KTB 선물"
    ],

    "FX": [
        "FX 스왑", "외환 스왑", "스왑포인트",
        "달러 조달", "외화 유동성", "외화채 발행",
        "달러채 발행", "김치본드", "사무라이본드",
        "환헤지", "선물환", "NDF",
        "외환당국", "외환시장 안정", "국민연금 환헤지",
        "달러 매수", "달러 매도"
    ],

    "Commodities": [
        "원유 도입단가", "LNG 도입가격", "LNG 현물가격",
        "정제마진", "석유제품 마진", "전력도매가격",
        "SMP", "전기요금", "가스요금",
        "유류세", "원자재 헤지", "원자재 파생상품",
        "구리 재고", "비철금속", "곡물가격",
        "해상운임", "BDI"
    ],

    "Alternative_Assets": [
        "대체투자", "해외 부동산 펀드", "부동산 펀드",
        "인프라 펀드", "리츠", "공모 리츠",
        "NPL", "부실채권", "대출채권 매각",
        "브릿지론", "메자닌", "사모대출",
        "PDF", "사모펀드 유동성", "펀드 환매",
        "해외 대체투자 손실", "대체투자 평가손실"
    ],

    "Credit_Issuance": [
        "회사채 수요예측", "회사채 미매각", "회사채 차환",
        "회사채 발행", "공모채 발행", "사모채 발행",
        "은행채 발행", "여전채 발행", "카드채 발행",
        "캐피탈채 발행", "공사채 발행", "특수채 발행",
        "외화채 발행", "ESG채권 발행", "녹색채권 발행",
        "신종자본증권", "후순위채", "조건부자본증권",
        "크레딧 스프레드", "민평금리", "발행금리"
    ],

    "Money_Market": [
        "레포 금리", "REPO 금리", "RP 금리",
        "레포펀드", "담보채권", "담보 부족",
        "CP 발행", "CP 금리", "전자단기사채",
        "ABCP 차환", "ABCP 발행", "PF ABCP",
        "MMF 자금", "MMF 설정액", "단기자금시장",
        "증권사 유동성", "비은행 유동성", "콜금리",
        "KOFR", "CD 발행", "CD 금리"
    ],

    "BOK_Risk": [
        "가계대출 증가", "주택담보대출 증가", "전세대출",
        "DSR 규제", "스트레스 DSR", "은행 가계대출",
        "수도권 집값", "아파트 매매가격", "전세가격",
        "부동산 PF", "PF 구조조정", "PF 정상화",
        "저축은행 연체율", "새마을금고 연체율",
        "비은행 연체율", "자영업자 대출",
        "금융불균형", "레버리지 투자"
    ]
}


crawling_results = crawl(fixed_query)
makefile(crawling_results, fixed_query)
