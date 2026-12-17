"""构造仅含固定词表与分类标志的外部 AI 输入。"""

from typing import Any

_SKILLS = ("Python", "Java", "SQL", "MySQL", "PLC", "CAD", "Linux", "Git", "Excel", "Postman", "焊接", "电气", "设备调试", "数据分析", "功能测试")
_SECTIONS = ("education", "internship", "projects", "campus", "skills", "awards")


def build_external_evidence(result: dict[str, Any]) -> dict[str, Any]:
    """不返回原句、姓名、单位、联系方式或用户输入的岗位文本。"""
    sections = result.get("sections")
    if not isinstance(sections, dict):
        sections = {}
    text = "\n".join(
        str(line) for key in ("internship", "projects", "campus", "skills", "awards")
        for line in (sections.get(key) if isinstance(sections.get(key), list) else [])
    ).casefold()
    quality = result.get("parse_quality")
    return {
        "parse_quality": quality if quality in ("low", "medium", "high") else "unknown",
        "sections_present": {key: bool(sections.get(key)) for key in _SECTIONS},
        "recognized_skill_terms": [skill for skill in _SKILLS if skill.casefold() in text],
    }
