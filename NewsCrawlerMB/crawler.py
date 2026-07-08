import html
import json
import re
import time
from http.client import RemoteDisconnected
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

from config import CONFIG, Article, get_env

REMOVE_TAG = re.compile(r"<.*?>")


def load_query(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_press(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def crawl_news(query_dict: dict, press_allowlist: dict) -> list[Article]:
    client_id = get_env("NAVER_CLIENT_ID")
    client_secret = get_env("NAVER_CLIENT_SECRET")

    if not client_id or not client_secret:
        raise ValueError("NAVER_CLIENT_ID / NAVER_CLIENT_SECRET가 .env에 없습니다")

    articles: list[Article] = []
    display = CONFIG["naver_display"]
    start = CONFIG["naver_start"]
    end = CONFIG["naver_end"]
    sleep_sec = CONFIG["naver_sleep_sec"]

    print("================ Start crawling ================")
    print(f"Lookback: 최근 {CONFIG['lookback_hours']}시간")
    print()

    num = 0
    total = sum(len(queries) for queries in query_dict.values())

    for category, query_list in query_dict.items():
        print(f"========== [{category}] ==========")

        for query in query_list:
            num += 1
            encoded_query = quote(query)
            percent = num / total * 100
            print(f"[Query {num}] ({percent:.0f}%) {category} / {query}")

            for start_index in range(start, end + 1, display):
                api_url = (
                    "https://openapi.naver.com/v1/search/news.json"
                    f"?query={encoded_query}&display={display}&start={start_index}&sort=date"
                )

                req = Request(api_url)
                req.add_header("X-Naver-Client-Id", client_id)
                req.add_header("X-Naver-Client-Secret", client_secret)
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
                            article = _parse_item(item, category, query, press_allowlist)
                            if article:
                                articles.append(article)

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

    print(f"================ Crawling completed! ({len(articles)}건) ================")
    return articles


def _parse_item(
    item: dict,
    category: str,
    query: str,
    press_allowlist: dict,
) -> Article | None:
    raw_date = item.get("pubDate", "")

    try:
        from datetime import datetime

        dt = datetime.strptime(raw_date, "%a, %d %b %Y %H:%M:%S %z")
        pub_date = dt.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return None

    title = html.unescape(re.sub(REMOVE_TAG, "", item.get("title", "")))
    description = html.unescape(re.sub(REMOVE_TAG, "", item.get("description", "")))
    link = item.get("originallink") or item.get("link", "")

    domain = urlparse(link).netloc
    domain = re.sub(r"^(www\.)?", "", domain)

    if domain not in press_allowlist:
        return None

    return Article(
        category=category,
        title=title,
        press=press_allowlist[domain],
        press_domain=domain,
        link=link,
        description=description,
        pub_date=pub_date,
        query=query,
    )
