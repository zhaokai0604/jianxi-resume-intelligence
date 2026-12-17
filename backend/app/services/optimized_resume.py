"""基于初稿生成完整优化稿（非整句建议列表）。"""

from __future__ import annotations

import re
from typing import Any

_SECTION_LABELS = {
    "basic_info": "基本信息",
    "education": "教育经历",
    "internship": "实习经历",
    "projects": "项目经历",
    "campus": "校园实践",
    "skills": "技能特长",
    "awards": "荣誉奖项",
    "summary": "自我评价/求职意向",
    "others": "其他",
}

_ACADEMIC_DETAIL = re.compile(
    r"^(?:[\s•·\-]*)(?:学分|绩点|GPA|平均成绩|平均分|学业成绩|专业排名|课程成绩|成绩单|成绩|排名)(?:\s*[:：]|\s+\d|\d|$)",
    re.I,
)
_ACADEMIC_SUFFIX = re.compile(
    r"(?:[，,；;|｜]\s*|\s{2,})(?:学分|绩点|GPA|平均成绩|平均分|学业成绩|专业排名|课程成绩|成绩)\s*[:：]?[^，,；;|｜]*",
    re.I,
)
_GENERIC_SUMMARY = re.compile(r"沟通能力很强|工作态度良好|性格开朗|吃苦耐劳|责任心强|学习能力强|综合素质良好")
_ADVICE_TEXT = re.compile(r"待补充|建议|可补充|请填写|实际场景|勿编造|__|问题定义→|覆盖岗位关键词")


def _resume_sentence(line: str, section: str) -> str:
    """整理已有事实，保留任务、工具和结果的原始含义。"""
    line = re.sub(r"^[\s•●▪\-]+", "", str(line)).strip()
    if section == "education":
        line = _ACADEMIC_SUFFIX.sub("", line).strip(" ，,；;|｜")
        if _ACADEMIC_DETAIL.search(line):
            return ""
    if section == "summary" and _GENERIC_SUMMARY.search(line):
        return ""
    if section in {"internship", "projects", "campus"}:
        line = re.sub(r"^(?:本人|我)(?=负责|参与|协助|使用|完成)", "", line)
        line = re.sub(r"^(负责|参与|协助|完成)了", r"\1", line)
        line = re.sub(r"^(?:主要工作|工作内容|项目职责|岗位职责|实践内容)\s*[:：]\s*", "", line)
        line = re.sub(r"\s*([，。；：])\s*", r"\1", line)
    return line


def build_optimized_resume(
    sections: dict[str, list[str]],
    rewrite_items: list[dict[str, Any]],
    *,
    target_position: str = "",
    skill_hints: list[dict[str, Any]] | None = None,
    summary: str = "",
    mode: str = "offline_star",
) -> dict[str, Any]:
    optimized = {
        key: [str(line) for line in (value or []) if str(line).strip()]
        for key, value in sections.items()
        if isinstance(value, list) and not str(key).startswith("_")
    }
    replacements: dict[str, str] = {}
    for item in rewrite_items or []:
        if not isinstance(item, dict):
            continue
        original = re.sub(r"\s+", " ", str(item.get("original") or "").strip())
        suggested = str(item.get("suggested") or "").strip()
        if not original or not suggested:
            continue
        # 禁止用编造职责覆盖链接/联系方式行
        if re.search(r"https?://|www\.|shoturl\.|个人作品|现居|身高|邮箱|手机|电话", original, re.I):
            continue
        if original.startswith("（待补充"):
            # 附加提示，不当替换键
            continue
        if not _ADVICE_TEXT.search(suggested):
            replacements[original] = suggested

    diffs: list[dict[str, str]] = []
    for key, lines in list(optimized.items()):
        new_lines: list[str] = []
        for line in lines:
            normalized = re.sub(r"\s+", " ", line.strip())
            cleaned = _resume_sentence(normalized, key)
            if not cleaned:
                if key == "summary" and _GENERIC_SUMMARY.search(normalized):
                    diffs.append({
                        "section": _SECTION_LABELS[key],
                        "section_key": key,
                        "original": normalized,
                        "optimized": "删除空泛评价，优先在实习或项目经历中写清本人承担的任务与协作结果。",
                        "change_type": "remove",
                    })
                continue
            suggested = replacements.get(normalized, cleaned)
            if key not in {"internship", "projects", "campus", "summary"}:
                suggested = cleaned
            if suggested != normalized:
                new_lines.append(suggested)
                diffs.append(
                    {
                        "section": _SECTION_LABELS.get(key, key),
                        "section_key": key,
                        "original": normalized,
                        "optimized": suggested,
                        "change_type": "rewrite",
                    }
                )
            else:
                new_lines.append(cleaned)
        optimized[key] = new_lines

    ordered_keys = [
        "basic_info",
        "education",
        "internship",
        "projects",
        "campus",
        "skills",
        "awards",
        "summary",
        "others",
    ]
    document_lines: list[str] = []
    if target_position:
        document_lines.append(f"目标岗位：{target_position}")
        document_lines.append("")
    for key in ordered_keys:
        lines = optimized.get(key) or []
        if not lines:
            continue
        document_lines.append(_SECTION_LABELS.get(key, key))
        document_lines.extend(lines)
        document_lines.append("")

    for key, lines in optimized.items():
        if key in ordered_keys or not lines:
            continue
        document_lines.append(_SECTION_LABELS.get(key, key))
        document_lines.extend(lines)
        document_lines.append("")

    return {
        "title": f"{target_position or '简历'}优化稿" if target_position else "简历优化稿",
        "target_position": target_position,
        "summary": f"已整理简历正文，共 {len(diffs)} 处语句调整。逐句改动见文末对照表。",
        "mode": mode,
        "sections": optimized,
        "document_text": "\n".join(document_lines).strip(),
        "diffs": diffs,
        "change_count": len(diffs),
    }


def attach_optimized_resume(
    rewrite_preview: dict[str, Any],
    sections: dict[str, list[str]],
    *,
    skill_hints: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    preview = dict(rewrite_preview or {})
    optimized = build_optimized_resume(
        sections,
        preview.get("items") or [],
        target_position=str(preview.get("target_position") or ""),
        skill_hints=skill_hints,
        summary=str(preview.get("summary") or ""),
        mode=str(preview.get("mode") or "offline_star"),
    )
    preview["optimized_resume"] = optimized
    return preview
