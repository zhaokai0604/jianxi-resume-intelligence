"""文档接入层：统一简历文件读取入口。"""

import re
from pathlib import Path

from app.services.parser import SECTION_PATTERNS, SECTION_PATTERNS_EN, parse_resume
from app.services.pipeline_utils import CORE_SECTION_KEYS, SECTION_DISPLAY_ORDER, label_for_section, normalize_sections
from app.services.structured_extract import extract_structured_profile

RESUME_TITLE = re.compile(r"^(?:个人|求职|应聘|中文|英文|我的)?简历$|^(?:resume|résumé|cv|curriculum vitae)$", re.I)
OTHER_DOCUMENT_TITLE = re.compile(
    r"(?:会议纪要|会议记录|实验报告|分析报告|工作报告|测试报告|调研报告|项目报告|报告|申请表|通知|"
    r"公告|邀请函|合同|协议|发票|报价单|岗位说明书|招聘简章|招聘启事|招聘公告|职位描述|"
    r"课程作业|毕业论文|推荐信|求职信|自荐信|计划书|策划案|策划书|策划方案|方案|说明书|成绩单|证书|学籍在线验证报告)$|"
    r"^(?:job description|meeting minutes|invoice|cover letter|transcript|project report)\b",
    re.I,
)
PLAN_HEADINGS = re.compile(
    r"^(?:[一二三四五六七八九十\d]+[、.．）)\s]+)?"
    r"(活动背景|活动目的|活动目标|活动时间|活动地点|活动对象|活动流程|活动内容|"
    r"活动预算|经费预算|人员分工|应急预案|主办单位|承办单位)(?=$|\s|[：:])"
)


def validate_resume_document(parsed: dict, sections: dict[str, list[str]]) -> None:
    lines = [line.strip() for line in str(parsed.get("raw_text") or "").splitlines() if line.strip()]
    if sum(character.isalnum() for line in lines for character in line) < 20:
        raise ValueError("正文提取不足，无法确认是否为简历。请上传有可选中文字的 PDF 或 DOCX。")
    headings = [re.sub(r"^[#\s]+|[：:\s]+$", "", line) for line in lines[:8]]
    first_resume_title = next((index for index, heading in enumerate(headings) if RESUME_TITLE.fullmatch(heading)), len(headings))
    section_titles = {alias.casefold() for aliases in (*SECTION_PATTERNS.values(), *SECTION_PATTERNS_EN.values())
                      for alias in aliases}
    other_title = any(heading.casefold() not in section_titles and OTHER_DOCUMENT_TITLE.search(heading) and len(heading) <= 55
                      for heading in headings[:first_resume_title][:5])
    plan_sections = {match.group(1) for line in lines if (match := PLAN_HEADINGS.match(line))}
    if other_title or (len(plan_sections) >= 3 and first_resume_title == len(headings)):
        raise ValueError("文件内容更像报告、通知、合同或其他文档，请上传个人求职简历。")
    groups = (
        bool(sections.get("education")),
        any(sections.get(key) for key in ("internship", "projects", "campus")),
        bool(sections.get("skills")),
    )
    contact = parsed.get("contact_entities") or {}
    identity = bool(parsed.get("name_hint") or contact.get("email") or contact.get("phone"))
    has_intent = bool(re.search(r"求职意向|应聘岗位|career objective|target position", "\n".join(lines[:12]), re.I))
    if any(groups) and (
        first_resume_title < len(headings)
        or (identity and (sum(groups) >= 2 or has_intent))
        or (sum(groups) >= 2 and has_intent)
        or all(groups)
    ):
        return
    raise ValueError("未识别到足够的简历结构。请确认文件包含个人信息或求职意向，以及教育、技能或实践经历。")


def ingest_resume(path: Path) -> dict:
    """解析简历并返回平台标准结构。"""
    parsed = parse_resume(path)
    sections = normalize_sections(parsed.get("sections", {}))
    validate_resume_document(parsed, sections)
    parsed["sections"] = sections
    warnings = parsed.get("parse_warnings") or parsed.get("warnings", [])
    quality = parsed.get("parse_quality", "medium")
    confidence_map = {"high": 0.9, "medium": 0.72, "low": 0.45}
    base_confidence = confidence_map.get(quality, 0.6)
    structured = extract_structured_profile(sections, parsed.get("raw_text") or "")
    keywords = _merge_keywords(parsed.get("detected_keywords") or [], structured)
    parsed["detected_keywords"] = keywords
    return {
        **parsed,
        "structured": structured,
        "entities": {
            "target_position": parsed.get("detected_target_position", ""),
            "keywords": keywords,
            "name": parsed.get("name_hint", ""),
            "structured": structured,
            **(parsed.get("contact_entities") or {}),
        },
        "blocks": _build_blocks(sections, quality, base_confidence, structured),
        "missing_sections": [key for key in CORE_SECTION_KEYS if not sections.get(key)],
        "warnings": warnings,
        "confidence": base_confidence,
    }


def _merge_keywords(base: list[str], structured: dict) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for item in list(base) + [str(s.get("canonical") or s.get("name") or "") for s in structured.get("skills") or []]:
        word = str(item or "").strip()
        if not word:
            continue
        key = word.lower()
        if key in seen:
            continue
        seen.add(key)
        merged.append(word)
    return merged[:40]


def _build_blocks(
    sections: dict[str, list[str]],
    quality: str,
    base_confidence: float,
    structured: dict | None = None,
) -> list[dict]:
    blocks: list[dict] = []
    structured = structured or {}
    ordered_keys = [key for key in SECTION_DISPLAY_ORDER if sections.get(key)]
    ordered_keys.extend(key for key in sections if key not in ordered_keys and sections.get(key))
    for key in ordered_keys:
        lines = sections.get(key) or []
        if not lines:
            continue
        confidence = _block_confidence(key, lines, quality, base_confidence, structured)
        preview = next((line.strip() for line in lines if str(line).strip()), "")
        blocks.append(
            {
                "section": key,
                "section_label": label_for_section(key),
                "lines": lines,
                "line_count": len(lines),
                "preview": preview[:120],
                "confidence": confidence,
                "confidence_label": _confidence_label(confidence),
                "structured_count": _structured_count(key, structured),
            }
        )
    return blocks


def _structured_count(section: str, structured: dict) -> int:
    if section == "education":
        return len(structured.get("education") or [])
    if section in {"internship", "projects", "campus"}:
        return len([item for item in structured.get("experience") or [] if item.get("section") == section])
    if section == "awards":
        return len(structured.get("awards") or [])
    if section == "skills":
        return len(structured.get("skills") or [])
    return 0


def _confidence_label(confidence: float) -> str:
    if confidence >= 0.85:
        return "识别较完整"
    if confidence >= 0.65:
        return "基本识别"
    return "识别偏弱"


def _block_confidence(
    section: str,
    lines: list[str],
    quality: str,
    base: float,
    structured: dict | None = None,
) -> float:
    if quality == "low":
        return round(min(base, 0.5), 2)
    line_bonus = min(0.08, len(lines) * 0.02)
    core_sections = {"internship", "projects", "education", "skills"}
    section_bonus = 0.05 if section in core_sections else 0.0
    struct_bonus = 0.04 if _structured_count(section, structured or {}) > 0 else 0.0
    return round(min(0.98, base + line_bonus + section_bonus + struct_bonus), 2)
