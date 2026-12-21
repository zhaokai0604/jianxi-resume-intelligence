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
        sheet = book.create_sheet(name[:31])
        widths = [10] * len(table["columns"])
        for row_no, row in enumerate([table["columns"], *table["rows"]], 1):
            for number, value in enumerate(row, 1):
                cell = sheet.cell(row_no, number, value)
                if isinstance(value, str):
                    cell.data_type = "s"
                cell.alignment = Alignment(vertical="center", wrap_text=True)
                cell.fill = PatternFill("solid", fgColor="244A73" if row_no == 1 else ("EDF4FC" if row_no % 2 == 0 else "FFFFFF"))
                if row_no == 1:
                    cell.font = Font(name="Microsoft YaHei", bold=True, color="FFFFFF")
                else:
                    cell.font = Font(name="Microsoft YaHei", color="172B42")
                text = str(value or "")
                widths[number - 1] = max(widths[number - 1], min(46, sum(2 if ord(ch) > 127 else 1 for ch in text) + 4))
            sheet.row_dimensions[row_no].height = 26 if row_no == 1 else 30
        for number, width in enumerate(widths, 1):
            sheet.column_dimensions[get_column_letter(number)].width = width
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def slide_text(slide, left, top, width, height, text, size, color, *, bold=False):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    box.text_frame.word_wrap = True
    box.text_frame.margin_left = 0
    box.text_frame.margin_right = 0
    run = box.text_frame.paragraphs[0].add_run()
    run.text = text
    run.font.name = "Microsoft YaHei"
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)
    return run


def render_pptx(title, slides, sources):
    deck = Presentation()
    deck.slide_width = Inches(13.333)
    deck.slide_height = Inches(7.5)
    blank = deck.slide_layouts[6]
    cover = deck.slides.add_slide(blank)
    cover.background.fill.solid()
    cover.background.fill.fore_color.rgb = RGBColor.from_string("142B47")
    slide_text(cover, 0.9, 2.25, 11.5, 2.6, title, 36, "FFFFFF", bold=True)
    slide_text(cover, 0.9, 6.58, 9.0, 0.4, "职途智诊", 15, "BAD7FF")
    for index, data in enumerate(slides, 1):
        slide = deck.slides.add_slide(blank)
        bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.14))
        bar.fill.solid()
        bar.fill.fore_color.rgb = RGBColor.from_string("2469AD")
        bar.line.fill.background()
        slide_text(slide, 0.8, 0.65, 11.7, 1.0, data["title"], 28, "172B42", bold=True)
        for item, point in enumerate(data["points"]):
            slide_text(slide, 0.95, 1.88 + item * 0.9, 11.35, 0.85, "•  " + point, 18, "294663")
        slide_text(slide, 11.85, 6.88, 0.7, 0.3, str(index + 1), 12, "52677C")
    for start in range(0, len(sources), 7):
        slide = deck.slides.add_slide(blank)
        slide_text(slide, 0.8, 0.65, 11.7, 1, "参考来源", 28, "172B42", bold=True)
        for index, item in enumerate(sources[start:start + 7]):
            run = slide_text(slide, 0.9, 1.8 + index * 0.66, 11.4, 0.64, item["title"][:90], 15, "245C9F")
            run.hyperlink.address = item["url"]
    buffer = BytesIO()
    deck.save(buffer)
    return buffer.getvalue()
