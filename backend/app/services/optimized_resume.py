"""基于初稿生成完整优化稿（非整句建议列表）。"""

from __future__ import annotations

import re
from typing import Any

from app.services.resume_comparison import comparison_rows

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


def _polish_fact_sentence(line: str, section: str) -> str:
    """按已有事实调整表达顺序和技能层级，不补造职责、工具或结果。"""
    text = line.strip().rstrip("。；; ")
    if section in {"internship", "projects", "campus", "others"}:
        text = re.sub(r"^(?:本人|我)(?=负责|参与|协助|使用|完成|担任)", "", text)
        text = re.sub(r"^(负责|参与|协助|完成)了", r"\1", text)
        patterns = (
            (r"^使用(.+?)完成(.+?)[，,]参与(.+)$", r"参与\3，使用\1完成\2"),
            (r"^参与(.+?)开发[，,]负责(.+)$", r"在\1开发过程中承担\2工作"),
            (r"^参与(.+?)[，,]负责(.+)$", r"在\1中负责\2"),
            (r"^对(.+?)进行检查[，,]发现问题后反馈给组员$", r"检查\1，将发现的问题反馈给小组成员"),
            (r"^协助小组完成(.+)$", r"与小组协作完成\1"),
            (r"^担任(.+?)[，,]协助老师开展(.+?)工作$", r"\1，配合教师开展\2工作"),
            (r"^参加(.+?)及(.+)$", r"参与\1与\2"),
        )
        for pattern, replacement in patterns:
            if re.search(pattern, text):
                text = re.sub(pattern, replacement, text)
                break
    elif section == "skills":
        patterns = (
            (r"^熟悉(.+?)基础语法[，,]能够(.+)$", r"\1基础语法：可\2"),
            (r"^熟悉(.+?)数据库[，,]掌握(.+)$", r"\1 数据库：掌握\2"),
            (r"^了解(.+?常用命令)[，,]接触过(.+?)等工具$", r"\1：了解；\2：有接触经验"),
            (r"^了解(.+?)基本流程[，,]能够进行(.+)$", r"\1：了解基本流程，可进行\2"),
        )
        for pattern, replacement in patterns:
            if re.search(pattern, text):
                text = re.sub(pattern, replacement, text)
                break
    elif section == "awards":
        text = re.sub(r"^获(.+?)(?:荣誉|称号)[，,]取得(.+?)$", r"\1；\2", text)
    return text + ("。" if text and line.rstrip().endswith("。") else "")


_CERTIFICATE_RE = re.compile(r"职业资格|职业技能等级|技能等级|资格证|技能证|计算机[一二三四1234]级|电工证|焊工证|证书", re.I)


def build_vocational_guidance(sections: dict[str, list[str]]) -> list[dict[str, str]]:
    """根据已识别栏目提示可核实的职业实践证据。"""
    all_text = "\n".join(str(line) for lines in sections.values() if isinstance(lines, list) for line in lines)
    categories = (
        ("实习实训", bool(sections.get("internship")),
         "围绕岗位任务写明实习单位或实训场景、本人分工、使用的设备或工具、操作过程和实际交付。",
         "如参加过企业实习、岗位实训或生产性实训，可补充场景、本人任务和交付物；尚未参加可先规划相关实践。"),
        ("项目经历", bool(sections.get("projects")),
         "写清项目解决的问题、本人负责的模块、操作方法和验收结果；有记录时补充任务量或耗时。",
         "如做过课程设计、技能竞赛或校企项目，可选与目标岗位相关的项目，写清本人任务和成果。"),
        ("技能证书", bool(_CERTIFICATE_RE.search(all_text)),
         "核对证书全称、等级、发证机构及取得时间，说明与岗位技能的关系。",
         "如已取得岗位相关职业资格或技能等级证书，可补充证书全称、等级、机构和时间；未取得可列为学习计划。"),
        ("岗位技能应用", bool(sections.get("skills")),
         "将技能与真实实训或项目任务对应，说明使用工具完成了什么，保持熟练程度与实际一致。",
         "如掌握岗位相关工具或操作技能，可补充使用场景、完成任务及熟练程度。"),
    )
    return [{"section": title, "advice": present if found else missing}
            for title, found, present, missing in categories]


def _meaningful_change(original: str, proposed: str) -> bool:
    """忽略项目符号、空格和标点，避免把排版变化列为语句改写。"""
    def content(value: str) -> str:
        return re.sub(r"[\s\W_]+", "", value, flags=re.UNICODE).casefold()

    return bool(content(proposed)) and content(original) != content(proposed)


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
    job_description: str = "",
    skill_hints: list[dict[str, Any]] | None = None,
    summary: str = "",
    mode: str = "offline_star",
) -> dict[str, Any]:
    optimized = {
        key: [str(line) for line in (value or []) if str(line).strip()]
        for key, value in sections.items()
        if isinstance(value, list) and not str(key).startswith("_")
    }
    diffs = comparison_rows(optimized, _SECTION_LABELS, target_position, job_description)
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

    for key, lines in list(optimized.items()):
        new_lines: list[str] = []
        for line in lines:
            normalized = re.sub(r"\s+", " ", line.strip())
            cleaned = _resume_sentence(normalized, key)
            if not cleaned:
                continue
            polished = _polish_fact_sentence(cleaned, key)
            suggested = polished if _meaningful_change(normalized, polished) else replacements.get(normalized, polished)
            if not _meaningful_change(normalized, suggested):
                suggested = polished
            new_lines.append(suggested)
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

    rewrite_count = sum(item["change_type"] in {"rewrite", "remove"} for item in diffs)
    question_count = sum(item["change_type"] == "question" for item in diffs)
    return {
        "title": f"{target_position or '简历'}优化稿" if target_position else "简历优化稿",
        "target_position": target_position,
        "summary": f"{rewrite_count} 处可修改，{question_count} 处待核实。",
        "mode": mode,
        "sections": optimized,
        "document_text": "\n".join(document_lines).strip(),
        "diffs": diffs,
        "vocational_guidance": build_vocational_guidance(optimized),
        "change_count": rewrite_count,
        "question_count": question_count,
    }


def attach_optimized_resume(
    rewrite_preview: dict[str, Any],
    sections: dict[str, list[str]],
    *,
    skill_hints: list[dict[str, Any]] | None = None,
    target_position: str | None = None,
    job_description: str = "",
) -> dict[str, Any]:
    preview = dict(rewrite_preview or {})
    target = str(preview.get("target_position") or "") if target_position is None else target_position
    if target_position is not None:
        preview["target_position"] = target
    optimized = build_optimized_resume(
        sections,
        preview.get("items") or [],
        target_position="" if target == "目标岗位" else target,
        job_description=job_description,
        skill_hints=skill_hints,
        summary=str(preview.get("summary") or ""),
        mode=str(preview.get("mode") or "offline_star"),
    )
    preview["optimized_resume"] = optimized
    return preview


def record_rewrite_preview(
    sections: dict[str, Any], preview: dict[str, Any], target_position: str, job_description: str,
) -> dict[str, Any]:
    basis = sections.get("_evaluation_basis")
    description = (basis.get("description") if isinstance(basis, dict) else "") or job_description
    return attach_optimized_resume(preview, sections, target_position=target_position, job_description=description)
