"""Conversation-scoped documents and downloadable Word output."""

import base64
import binascii
from io import BytesIO
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile

import pdfplumber
from docx import Document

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
            text = "\n".join(paragraphs)
        elif suffix == ".pdf":
            with pdfplumber.open(buffer) as pdf:
                page_limit_reached = len(pdf.pages) > 15
                text = "\n".join(page.extract_text() or "" for page in pdf.pages[:15])
        else:
            text = data.decode("utf-8-sig")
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
    doc = _new_docx("职途智诊 · 就业助手")
    doc.add_heading(title, level=0)
    for line in body.splitlines():
        line = line.strip()
        if line.startswith(("-", "•")):
            doc.add_paragraph(line.lstrip("-• "), style="List Bullet")
        elif line.startswith("#"):
            doc.add_heading(line.lstrip("# "), level=1)
        elif line:
            doc.add_paragraph(line)
    if sources:
        doc.add_heading("参考来源", level=1)
        for source in sources:
            doc.add_paragraph(f"{source['title']}\n{source['url']}")
    result = BytesIO()
    doc.save(result)
    return result.getvalue()
