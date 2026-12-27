"""构造仅含固定词表与分类标志的外部 AI 输入。"""

from typing import Any

_SKILLS = (
    "Python", "Java", "JavaScript", "TypeScript", "C++", "C#", "Vue", "React", "SpringBoot",
    "HTML", "CSS", "SQL", "MySQL", "Redis", "Docker", "Linux", "Git",
    "PLC", "CAD", "AutoCAD", "SolidWorks", "万用表", "示波器", "焊接", "电气", "设备调试", "点检",
    "Excel", "Word", "PPT", "WPS", "Office", "数据分析", "Power BI", "SPSS",
    "Postman", "功能测试", "接口测试", "自动化测试", "回归测试",
    "Photoshop", "Premiere", "剪映", "Canva", "秀米", "新媒体运营", "短视频", "直播运营", "电商运营", "选品",
    "会计", "财务", "用友", "金蝶", "ERP", "纳税申报", "护理", "临床", "急救",
    "英语四级", "英语六级", "普通话", "计算机二级", "电工证", "焊工证", "初级会计",
)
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
    section_counts = {
        key: len([line for line in (sections.get(key) or []) if isinstance(line, str) and line.strip()])
        if isinstance(sections.get(key), list) else 0
        for key in _SECTIONS
    }
    return {
        "parse_quality": quality if quality in ("low", "medium", "high") else "unknown",
        "sections_present": {key: section_counts[key] > 0 for key in _SECTIONS},
        "section_counts": section_counts,
        "missing_sections": [key for key in ("education", "internship", "projects", "skills") if not section_counts[key]],
        "recognized_skill_terms": [skill for skill in _SKILLS if skill.casefold() in text],
    }
