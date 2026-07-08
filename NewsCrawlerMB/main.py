from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from http.client import RemoteDisconnected
from datetime import datetime
import re
import os
import json
import html
import time
import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Border, Side, Font, PatternFill
from time import sleep

from dedupe import *


# 매일 오전 5:00 FICC 뉴스 크롤링 실행
def crawl(query_dict):
    datas = []

    print("================ Start crawling ================")
    print(f"Target Date : {start_date} ~ {end_date}")
    print()

    num = 0
    total = 0

    for _, query_list in query_dict.items():
        total += len(query_list)

    for category, query_list in query_dict.items():
        print(f"========== [{category}] ==========")

        for query in query_list:
            num += 1
            encoded_query = quote(query)
            percent = num / total * 100

            print(f"[Query {num}] ({percent:.0f}%) {category} / {query}")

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

                            if domain not in press:
                                continue

                            press_name = press[domain]
                            norm_title = normalize_title(title)

                            datas.append([
                                category,
                                pub_date,
                                title,
                                press_name,
                                link,
                                norm_title,
                                query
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

    print("================ Crawling completed! ================")
    return datas


def style_worksheet(ws):
    ws.column_dimensions["A"].width = 17
    ws.column_dimensions["B"].width = 70
    ws.column_dimensions["C"].width = 17
    ws.column_dimensions["D"].width = 70
    ws.column_dimensions["E"].width = 17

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

    columns = ["Category", "Date", "Title", "Press", "Link", "NormTitle", "Query"]
    web_df = pd.DataFrame(crawling_results, columns=columns)

    if web_df.empty:
        print("No news saved")
        return

    web_df, stats = process_articles(web_df)

    after_cnt = stats["after"]

    with pd.ExcelWriter(file_path, engine="openpyxl") as writer:
        for category in query_dict.keys():
            category_df = web_df[web_df["Category"] == category].copy()

            save_df = category_df[["Date", "Title", "Press", "Link", "Query"]]

            if save_df.empty:
                save_df = pd.DataFrame(columns=["Date", "Title", "Press", "Link", "Query"])

            sheet_name = category[:31]
            save_df.to_excel(writer, sheet_name=sheet_name, index=False)

    wb = load_workbook(file_path)

    for ws in wb.worksheets:
        style_worksheet(ws)

    wb.save(file_path)

    print()
    print(f"File: {file_name}")
    print(f"Total: {after_cnt}건")
    for category in query_dict.keys():
        cnt = len(web_df[web_df["Category"] == category])
        print(f"- {category}: {cnt}건")
    print(f"Removed: {stats['removed']}건")
    print()

    sleep(2)
    os.startfile(file_path)


crawling_results = crawl(query)

makefile(crawling_results, query)
