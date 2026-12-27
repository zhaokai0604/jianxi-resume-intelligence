"""Conversation-scoped documents and downloadable Word output."""

import base64
import binascii
import re
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import pdfplumber
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from app.services.report import _new_docx

DOCUMENT_LIMIT = 3 * 1024 * 1024
DOCUMENT_COUNT = 3
PRIVATE_PATTERN = re.compile(
    r"[\w.%-]+@[\w.-]+\.[a-zA-Z]{2,}|(?<!\d)(?:1[3-9]\d[ -]?\d{4}[ -]?\d{4}|\d{17}[0-9Xx])(?!\d)"
    r"|(?:姓名|身份证号|住址|联系方式)[：:]\s*[^\n，。；、]{1,80}"
)


def safe_text(text):
    return PRIVATE_PATTERN.sub("[已去除个人信息]", str(text))


def conversation_documents(context):
    if "documents" in context:
        return context["documents"]
    return [context["document"]] if context.get("document") else []


def read_attachment(filename, encoded):
    suffix = Path(filename).suffix.lower()
    if suffix not in {".docx", ".pdf", ".txt", ".md", ".xlsx", ".csv", ".pptx"}:
        raise ValueError("请上传 Word、PDF、TXT、Markdown、Excel、CSV 或 PowerPoint。")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("附件编码无效。") from exc
    if not data or len(data) > DOCUMENT_LIMIT:
        raise ValueError("附件须在 3 MB 以内。")
    buffer = BytesIO(data)
    page_limit_reached = False
    try:
        if suffix in {".docx", ".xlsx", ".pptx"}:
            with ZipFile(buffer) as archive:
                if sum(item.file_size for item in archive.infolist()) > 20 * 1024 * 1024:
                    raise ValueError("Office 文件解压后体积过大。")
        if suffix in {".xlsx", ".csv", ".pptx"}:
            from app.services.employment_office import read_office

            text, page_limit_reached = read_office(buffer, suffix)
        elif suffix == ".docx":
            doc = Document(buffer)
            paragraphs = [paragraph.text for paragraph in doc.paragraphs]
            paragraphs.extend(" | ".join(cell.text for cell in row.cells) for table in doc.tables for row in table.rows)
            for section in doc.sections:
                paragraphs.extend(p.text for p in section.header.paragraphs)
                paragraphs.extend(p.text for p in section.footer.paragraphs)
                paragraphs.extend(" | ".join(c.text for c in r.cells) for t in section.header.tables for r in t.rows)
                paragraphs.extend(" | ".join(c.text for c in r.cells) for t in section.footer.tables for r in t.rows)
            text = "\n".join(line for line in paragraphs if line and line.strip())
            if len(text.strip()) < 40:
                xml_lines = [
                    elem.text.strip()
                    for elem in doc.part.element.iter()
                    if elem.tag.endswith("}t") and elem.text and elem.text.strip()
                ]
                text = "\n".join(dict.fromkeys(xml_lines))
        elif suffix == ".pdf":
            with pdfplumber.open(buffer) as pdf:
                page_limit_reached = len(pdf.pages) > 15
                text = "\n".join(page.extract_text() or "" for page in pdf.pages[:15])
            if len(text.strip()) < 30:
                try:
                    import numpy as np
                    from paddleocr import PaddleOCR

                    from app.services.parser import _get_ocr_engine

                    ocr = _get_ocr_engine(PaddleOCR)
                    if ocr is not None:
                        buffer.seek(0)
                        ocr_chunks = []
                        with pdfplumber.open(buffer) as pdf:
                            for page in pdf.pages[:10]:
                                image = page.to_image(resolution=180).original
                                for page_res in ocr.ocr(np.array(image), cls=True) or []:
                                    for line in page_res or []:
                                        if len(line) >= 2 and line[1] and str(line[1][0]).strip():
                                            ocr_chunks.append(str(line[1][0]).strip())
                        if ocr_chunks:
                            text = "\n".join(ocr_chunks)
                except Exception:
                    pass
        else:
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("gb18030")
    except (BadZipFile, UnicodeError, ValueError, KeyError, OSError) as exc:
        raise ValueError("读取文档失败，请检查文件格式或另存为标准文档。") from exc
    except Exception as exc:
        raise ValueError("文档无法解析，请尝试另存为 Word 或 TXT。") from exc
    text = safe_text(text.replace("\x00", "")).strip()
    if not text:
        raise ValueError("文档没有可读文本，请上传可选中文字的版本。")
    return {"filename": str(re.split(r"[/\\]", filename)[-1])[:120],
            "text": text[:8000], "truncated": len(text) > 8000 or page_limit_reached}


def render_word(title, body, sources=()):
    doc = _new_docx(title)
    section = doc.sections[0]
    section.left_margin = section.right_margin = Inches(0.85)
    for name, size, color in (("Normal", 11, "253C4A"), ("Title", 27, "103449"),
                              ("Heading 1", 16, "15535B"), ("Heading 2", 13, "224B60"),
                              ("List Bullet", 11, "253C4A"), ("List Number", 11, "253C4A")):
        style = doc.styles[name]
        style.font.name = "Microsoft YaHei"
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string(color)
        style.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "Microsoft YaHei")
        style.paragraph_format.space_after = Pt(7)
        style.paragraph_format.line_spacing = 1.33
    header = section.header.paragraphs[0].add_run("职途智诊  /  小智")
    header.font.size = Pt(9)
    header.font.color.rgb = RGBColor.from_string("4C6A77")
    doc.add_heading(title, level=0)
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    index = 0
    while index < len(lines):
        line = lines[index]
        heading = re.match(r"^(#{1,6})\s+(.+)", line)
        if index == 0 and heading and heading[2].strip("* ") == title:
            index += 1
            continue
        if line.startswith("|") and index + 1 < len(lines) and re.fullmatch(r"[|:\- ]+", lines[index + 1]):
            rows = [line.strip("|").split("|")]
            index += 2
            while index < len(lines) and lines[index].startswith("|"):
                rows.append(lines[index].strip("|").split("|"))
                index += 1
            columns = min(len(rows[0]), 8)
            table = doc.add_table(rows=0, cols=columns)
            table.style = "Light Shading Accent 1"
            for number, row in enumerate(rows):
                record = table.add_row()
                if number == 0:
                    record._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
                for cell, content in zip(record.cells, row):
                    word_inline(cell.paragraphs[0], content.strip())
            continue
        bullet = re.match(r"^[-•*]\s+(.+)", line)
        numbered = re.match(r"^\d+[.、)]\s*(.+)", line)
        if heading:
            word_inline(doc.add_heading(level=min(2, len(heading[1]))), heading[2])
        elif bullet or numbered:
            word_inline(doc.add_paragraph(style="List Bullet" if bullet else "List Number"), (bullet or numbered)[1])
        else:
            word_inline(doc.add_paragraph(), line)
        index += 1
    if sources:
        doc.add_heading("参考来源", level=1)
        for source in sources:
            paragraph = doc.add_paragraph()
            paragraph.add_run(source["title"]).bold = True
            url = paragraph.add_run("\n" + source["url"])
            url.font.color.rgb = RGBColor.from_string("276878")
            url.font.size = Pt(9)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    word_page = OxmlElement("w:fldSimple")
    word_page.set(qn("w:instr"), "PAGE")
    footer._p.append(word_page)
    result = BytesIO()
    doc.save(result)
    return result.getvalue()


def word_inline(paragraph, text):
    for piece in re.split(r"(\*\*[^*]+\*\*)", text):
        if piece:
            bold = piece.startswith("**") and piece.endswith("**")
            paragraph.add_run(piece[2:-2] if bold else piece).bold = bold
