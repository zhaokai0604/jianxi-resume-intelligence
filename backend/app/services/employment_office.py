"""Read bounded Office inputs and render editable conversation deliverables."""

import csv
import math
import re
from io import BytesIO, StringIO
from itertools import islice

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt
from pydantic import BaseModel, Field

from app.services.employment_documents import safe_text

ARTIFACTS = {
    "word": ("export_word", "docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "xlsx": ("export_xlsx", "xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "pptx": ("export_pptx", "pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
}
EXPORT_TOOLS = frozenset(item[0] for item in ARTIFACTS.values())
MAX_ROWS = 150
MAX_COLUMNS = 18
ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
CellValue = str | int | float | bool | None


class WorksheetData(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    columns: list[str] = Field(min_length=1, max_length=MAX_COLUMNS)
    rows: list[list[CellValue]] = Field(max_length=MAX_ROWS)


class SlideData(BaseModel):
    title: str = Field(min_length=1, max_length=48)
    points: list[str] = Field(min_length=1, max_length=5)


def office_text(value, limit):
    return ILLEGAL_XML.sub("", safe_text(value)).strip()[:limit]


def read_office(buffer, suffix):
    if suffix == ".csv":
        reader = csv.reader(StringIO(buffer.getvalue().decode("utf-8-sig")))
        rows = list(islice(reader, MAX_ROWS + 1))
        return "\n".join(" | ".join(row[:MAX_COLUMNS]) for row in rows[:MAX_ROWS]), (
            len(rows) > MAX_ROWS or any(len(row) > MAX_COLUMNS for row in rows)
        )
    if suffix == ".xlsx":
        book = load_workbook(buffer, read_only=True, data_only=True, keep_links=False)
        try:
            blocks, truncated = [], len(book.worksheets) > 5
            for sheet in book.worksheets[:5]:
                blocks.append(f"工作表：{sheet.title}")
                truncated |= (sheet.max_row or 0) > MAX_ROWS or (sheet.max_column or 0) > MAX_COLUMNS
                for index, row in enumerate(islice(sheet.iter_rows(max_col=MAX_COLUMNS, values_only=True), MAX_ROWS + 1)):
                    if index == MAX_ROWS:
                        truncated = True
                        break
                    line = " | ".join(str(value) if value is not None else "" for value in row).rstrip(" |")
                    if line:
                        blocks.append(line)
            return "\n".join(blocks), truncated
        finally:
            book.close()
    deck = Presentation(buffer)
    blocks = []
    for index, slide in enumerate(islice(deck.slides, 15), 1):
        blocks.append(f"第 {index} 页")
        blocks.extend(shape.text for shape in slide.shapes if shape.has_text_frame and shape.text.strip())
    return "\n".join(blocks), len(deck.slides) > 15


def prepare_sheets(sheets):
    cleaned = []
    for sheet in sheets:
        columns = [office_text(value, 45) for value in sheet.columns]
        if any(not label for label in columns) or any(len(row) > len(columns) for row in sheet.rows):
            return []
        rows = [[office_text(value, 240) if isinstance(value, str)
                 else None if isinstance(value, float) and not math.isfinite(value) else value
                 for value in row] for row in sheet.rows]
        cleaned.append({"name": office_text(sheet.name, 31) or "工作表", "columns": columns, "rows": rows})
    return cleaned


def prepare_slides(slides):
    cleaned = [{"title": office_text(slide.title, 48),
                "points": [office_text(point, 94) for point in slide.points]} for slide in slides]
    return cleaned if all(slide["title"] and all(slide["points"]) for slide in cleaned) else []


def render_xlsx(sheets, sources):
    book = Workbook()
    book.remove(book.active)
    tables = list(sheets)
    if sources:
        tables.append({"name": "参考来源", "columns": ["来源", "网址"],
                       "rows": [[item["title"], item["url"]] for item in sources]})
    for table in tables:
        name = re.sub(r"[\\/*?:\[\]]", " ", table["name"]).strip(" '") or "工作表"
        candidate, number = name[:31], 2
        while candidate.casefold() in {title.casefold() for title in book.sheetnames}:
            suffix = f" {number}"
            candidate = f"{name[:31 - len(suffix)]}{suffix}"
            number += 1
        sheet = book.create_sheet(candidate)
        sheet.sheet_view.showGridLines = False
        sheet.sheet_view.zoomScale = 95
        widths = [10] * len(table["columns"])
        for row_no, row in enumerate([table["columns"], *table["rows"]], 1):
            for number, value in enumerate(row, 1):
                cell = sheet.cell(row_no, number, value)
                if isinstance(value, str):
                    cell.data_type = "s"
                cell.alignment = Alignment(vertical="center", wrap_text=True)
                cell.fill = PatternFill("solid", fgColor="174B56" if row_no == 1 else ("EEF6F5" if row_no % 2 == 0 else "FFFFFF"))
                if row_no == 1:
                    cell.font = Font(name="Microsoft YaHei", bold=True, color="FFFFFF")
                else:
                    cell.font = Font(name="Microsoft YaHei", color="172B42")
                text = "" if value is None else str(value)
                widths[number - 1] = max(widths[number - 1], min(46, sum(2 if ord(ch) > 127 else 1 for ch in text) + 4))
            sheet.row_dimensions[row_no].height = 28 if row_no == 1 else min(88, max(
                25, 15 * max((math.ceil(len(str(value)) / 32) for value in row if value is not None), default=1)
            ))
        for number, width in enumerate(widths, 1):
            sheet.column_dimensions[get_column_letter(number)].width = width
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        sheet.print_title_rows = "1:1"
        sheet.page_setup.orientation = "landscape"
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def slide_text(slide, left, top, width, height, text, size, color, *, bold=False):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    box.text_frame.word_wrap = True
    box.text_frame.margin_left = 0
    box.text_frame.margin_right = 0
    box.text_frame.margin_top = 0
    box.text_frame.margin_bottom = 0
    box.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    run = box.text_frame.paragraphs[0].add_run()
    run.text = text
    run.font.name = "Microsoft YaHei"
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)
    return run


def slide_panel(slide, x, y, w, h, color, shape=MSO_SHAPE.RECTANGLE):
    panel = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    style = panel._element.find(qn("p:style"))
    if style is not None:
        panel._element.remove(style)
    panel.fill.solid()
    panel.fill.fore_color.rgb = RGBColor.from_string(color)
    panel.line.fill.background()
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        panel.adjustments[0] = 0.12
    return panel


def slide_positions(count):
    if count == 1:
        return [(0.84, 2.07, 11.66, 3.82)]
    groups = [1, 2, 2] if count == 5 else [2, 2] if count == 4 else [1, 2] if count == 3 else [2]
    height = (4.35 - 0.16 * (len(groups) - 1)) / len(groups)
    return [(0.84 + column * 5.93, 2.12 + row * (height + 0.16), 11.66 if columns == 1 else 5.73, height)
            for row, columns in enumerate(groups) for column in range(columns)]


def render_pptx(title, slides, sources):
    deck = Presentation()
    deck.slide_width = Inches(13.333)
    deck.slide_height = Inches(7.5)
    blank = deck.slide_layouts[6]
    cover = deck.slides.add_slide(blank)
    cover.background.fill.solid()
    cover.background.fill.fore_color.rgb = RGBColor.from_string("102F40")
    slide_panel(cover, 9.4, 0, 3.94, 7.5, "174B56")
    slide_panel(cover, 10.14, 1.1, 2.34, 2.34, "246B6D", MSO_SHAPE.OVAL)
    slide_panel(cover, 10.84, 3.81, 1.27, 1.27, "B9DFD4", MSO_SHAPE.OVAL)
    slide_panel(cover, 0.9, 1.94, 0.72, 0.08, "87CDBA")
    slide_text(cover, 0.9, 0.84, 7.9, 0.38, "职途智诊  /  小智", 14, "A5CFC8")
    slide_text(cover, 0.9, 2.24, 8.1, 3.25, title, 39 if len(title) <= 38 else 30, "FFFFFF", bold=True)
    for index, data in enumerate(slides, 1):
        slide = deck.slides.add_slide(blank)
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = RGBColor.from_string("F3F7F7")
        slide_panel(slide, 0.84, 0.64, 0.54, 0.075, "2F877E")
        slide_text(slide, 0.84, 0.87, 11.62, 0.91, data["title"], 30 if len(data["title"]) <= 28 else 24, "103449", bold=True)
        for card, (point, (x, y, w, h)) in enumerate(zip(data["points"], slide_positions(len(data["points"])))):
            slide_panel(slide, x, y, w, h, "E3F0EC" if card == 0 else "FFFFFF", MSO_SHAPE.ROUNDED_RECTANGLE)
            split = re.split(r"[:：]", point.replace("**", ""), maxsplit=1)
            inner_width = w - 0.52
            if len(split) == 2 and 1 <= len(split[0]) <= 13 and split[1].strip():
                slide_text(slide, x + 0.26, y + 0.12, inner_width, 0.28, split[0], 15, "17635E", bold=True)
                slide_text(slide, x + 0.26, y + 0.46, inner_width, h - 0.56, split[1].strip(),
                           16 if len(split[1]) > 58 or h < 1.5 else 18, "253C4A")
            else:
                slide_text(slide, x + 0.26, y + 0.12, inner_width, h - 0.24, point,
                           16 if len(point) > 58 or h < 1.5 else 20, "253C4A")
        slide_text(slide, 0.84, 6.85, 9, 0.3, "职途智诊", 11, "526E77")
        slide_text(slide, 11.85, 6.85, 0.65, 0.3, str(index + 1), 12, "526E77")
    for start in range(0, len(sources), 7):
        slide = deck.slides.add_slide(blank)
        slide_panel(slide, 0.84, 0.64, 0.54, 0.075, "2F877E")
        slide_text(slide, 0.84, 0.87, 11.6, 0.79, "参考来源", 28, "103449", bold=True)
        for index, item in enumerate(sources[start:start + 7]):
            slide_panel(slide, 0.84, 1.84 + index * 0.62, 11.66, 0.53, "E9F4F1", MSO_SHAPE.ROUNDED_RECTANGLE)
            run = slide_text(slide, 1.04, 1.86 + index * 0.62, 11.2, 0.47, item["title"][:90], 14, "185852")
            run.hyperlink.address = item["url"]
    buffer = BytesIO()
    deck.save(buffer)
    return buffer.getvalue()
