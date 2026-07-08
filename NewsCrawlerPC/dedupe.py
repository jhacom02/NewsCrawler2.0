from difflib import SequenceMatcher
from dotenv import load_dotenv
from datetime import date, timedelta
import unicodedata
import os
import json
import re
from urllib.parse import urlparse
import html
import pandas as pd


load_dotenv()

JSON_DIR = os.getenv("JSON_DIR")
OUTPUT_DIR = os.getenv("OUTPUT_DIR")

CLIENT_ID = os.getenv("NAVER_CLIENT_ID")
CLIENT_SECRET = os.getenv("NAVER_CLIENT_SECRET")


query = json.load(open(os.path.join(JSON_DIR, "query.json"), "r", encoding="utf-8"))
press = json.load(open(os.path.join(JSON_DIR, "press.json"), "r", encoding="utf-8"))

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


# 중복 제거 기준값 (SEQ: 문자 배열 유사도 / JACCARD: 단어 겹침 비율)
SEQ_THRESHOLD = 0.8
JACCARD_THRESHOLD = 0.6


# 연합인포맥스 우선
PRESS_PRIORITY = {
    "연합인포맥스": 0,
    "한국경제": 1,
    "매일경제": 2,
    "이데일리": 3,
    "머니투데이": 4,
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


# 제목에 포함되면 제외할 키워드 목록
EXCLUDE_KEYWORDS: list[str] = [
    "칼럼",
    "사설",
    "브리핑",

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
    t = t.replace("미국채", "미 국채")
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
    
    if has_opposite_signal(a, b):
        return False

    seq_score = SequenceMatcher(None, a, b).ratio()
    jaccard_score = token_jaccard(a, b)

    return seq_score >= SEQ_THRESHOLD or jaccard_score >= JACCARD_THRESHOLD


def title_has_exclude_keyword(title: str, keywords: list[str]) -> bool:
    if not title or not keywords:
        return False

    for keyword in keywords:
        if keyword and keyword in title:
            return True

    return False


def filter_by_keywords(
    web_df: pd.DataFrame,
    keywords: list[str] | None = None,
) -> pd.DataFrame:
    """제목에 제외 키워드가 포함된 뉴스 행을 삭제한다."""
    if web_df.empty:
        return web_df

    target_keywords = keywords if keywords is not None else EXCLUDE_KEYWORDS
    if not target_keywords:
        return web_df

    df = web_df.copy()
    exclude_mask = df["Title"].apply(
        lambda title: title_has_exclude_keyword(str(title), target_keywords)
    )

    return df.loc[~exclude_mask].reset_index(drop=True)


# 연합인포맥스 우선 + 제목 유사도 + 단어 겹침 비율 + opposite pair 반영
def dedupe_articles(web_df: pd.DataFrame) -> pd.DataFrame:
    if web_df.empty:
        return web_df

    df = web_df.copy()

    df["_PressRank"] = df["Press"].apply(get_press_rank)
    df["_NormUrl"] = df["Link"].apply(normalize_url)

    df["_UrlDedupKey"] = df["_NormUrl"]
    empty_url_mask = df["_UrlDedupKey"].eq("")
    df.loc[empty_url_mask, "_UrlDedupKey"] = "EMPTY_URL_" + df.loc[empty_url_mask].index.astype(str)

    df = df.sort_values(
        by=["_PressRank", "Date"],
        ascending=[True, False]
    ).reset_index(drop=True)

    df = df.drop_duplicates(subset=["_UrlDedupKey"], keep="first").reset_index(drop=True)

    kept_indices = []

    for idx, row in df.iterrows():
        is_duplicate = False

        for kept_idx in kept_indices:
            kept_row = df.loc[kept_idx]

            if is_similar_title(row["Title"], kept_row["Title"]):
                is_duplicate = True
                break

        if not is_duplicate:
            kept_indices.append(idx)

    result_df = df.loc[kept_indices].copy()

    result_df = result_df.drop(
        columns=["_PressRank", "_NormUrl", "_UrlDedupKey"],
        errors="ignore"
    )

    result_df = (
        result_df
        .sort_values(by="Date", ascending=False)
        .reset_index(drop=True)
    )

    return result_df


def process_articles(web_df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """키워드 제외 후 중복 제거를 순서대로 적용한다."""
    before_cnt = len(web_df)

    filtered_df = filter_by_keywords(web_df)

    result_df = dedupe_articles(filtered_df)
    after_cnt = len(result_df)

    stats = {
        "before": before_cnt,
        "removed": before_cnt - after_cnt,
        "after": after_cnt,
    }

    return result_df, stats
