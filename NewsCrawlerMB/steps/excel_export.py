from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.worksheet import Worksheet

from common.logger import PipelineLogger
from common.models import Article, active_articles
from common.settings import Settings


def _sheet_name(category: str) -> str:
    cleaned = (
        category.replace("\\", "-")
        .replace("/", "-")
        .replace("*", "-")
        .replace("?", "-")
        .replace(":", "-")
        .replace("[", "(")
        .replace("]", ")")
    )
    return cleaned[:31] or "Sheet"


def _style_worksheet(ws: Worksheet) -> None:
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


def export_excel(
    articles: list[Article],
    category_order: list[str],
    settings: Settings,
    logger: PipelineLogger,
    *,
    auto_open: bool = True,
) -> Path | None:
    """body_dedupe 생존 기사를 카테고리별 시트로 Excel 저장한다."""
    active = active_articles(articles)
    output_dir = settings.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    end_label = settings.collect_end_date
    file_name = f"[{end_label}] FICC_News.xlsx"
    file_path = output_dir / file_name

    rows = [
        {
            "Category": a.category,
            "Date": a.date,
            "Title": a.title,
            "Press": a.press,
            "Link": a.link,
            "Query": a.query,
        }
        for a in active
    ]
    web_df = pd.DataFrame(rows, columns=["Category", "Date", "Title", "Press", "Link", "Query"])

    if web_df.empty:
        logger.info("[Excel] 저장할 기사가 없습니다")
        with pd.ExcelWriter(file_path, engine="openpyxl") as writer:
            for category in category_order:
                save_df = pd.DataFrame(columns=["Date", "Title", "Press", "Link", "Query"])
                save_df.to_excel(writer, sheet_name=_sheet_name(category), index=False)
    else:
        with pd.ExcelWriter(file_path, engine="openpyxl") as writer:
            for category in category_order:
                category_df = web_df[web_df["Category"] == category].copy()
                save_df = category_df[["Date", "Title", "Press", "Link", "Query"]]
                if save_df.empty:
                    save_df = pd.DataFrame(columns=["Date", "Title", "Press", "Link", "Query"])
                save_df.to_excel(writer, sheet_name=_sheet_name(category), index=False)

    wb = load_workbook(file_path)
    for ws in wb.worksheets:
        _style_worksheet(ws)
    wb.save(file_path)

    logger.info(f"[Excel] 저장: {file_path} (총 {len(active)}건)")
    for category in category_order:
        cnt = len(web_df[web_df["Category"] == category]) if not web_df.empty else 0
        logger.info(f"  - {category}: {cnt}건")

    should_open = auto_open and settings.excel_auto_open
    if should_open and os.name == "nt" and file_path.exists():
        try:
            os.startfile(str(file_path))  # type: ignore[attr-defined]
        except OSError as exc:
            logger.error(f"[Excel] 파일 자동 열기 실패: {exc}")

    return file_path
