import json
import re
from typing import Any

from app.services.ai_http import post_ai_json
from app.services.runtime_config import get_ai_runtime_config
from app.services.suggestion_engine import build_structured_suggestions
from app.core.env import is_production_like


def _enhance_production_with_evidence(result: dict[str, Any], config: dict[str, Any]) -> tuple[dict[str, Any], str]:
    from app.services.external_evidence import build_external_evidence

    evidence = build_external_evidence(result)
    prompt = (
        "你是职业院校就业指导老师。根据以下分类统计给出实习实训、项目经历、技能证书与岗位技能应用的建议。"
        "只输出 JSON 对象，包含 suggestions 字符串数组，最多四条。"
        "技能词命中不代表掌握或具备独立操作能力。未识别到的经历只作条件性建议。"
        "不编造数字、证书名称或认证等级，不断言学生具备某项能力。"
        "建议核实真实任务、本人分工与交付物；证书仅建议核对实际取得且与岗位相关的资质。\n"
        + json.dumps(evidence, ensure_ascii=False)
    )
    try:
        response = post_ai_json(
            config["api_url"],
            headers={"Authorization": f"Bearer {config['api_key']}", "Content-Type": "application/json"},
            payload={"model": config["model"], "messages": [{"role": "user", "content": prompt}],
                     "response_format": {"type": "json_object"}, "temperature": 0.3, "max_tokens": 600},
            timeout=35, attempts=1,
        )
        content = response.json()["choices"][0]["message"]["content"]
        incoming = _parse_deepseek_json(content).get("suggestions")
        if not isinstance(incoming, list) or not all(isinstance(item, str) for item in incoming):
            raise ValueError("invalid response")
        suggestions = [item.strip()[:300] for item in incoming[:4] if item.strip()]
        result["suggestions"] = _merge_unique_strings(result.get("suggestions") or [], suggestions, limit=16)
        preview = dict(result.get("rewrite_preview") or {})
        preview["external_suggestions"] = suggestions
        result["rewrite_preview"] = preview
        return result, "deepseek"
    except Exception:
        result["ai_fallback_reason"] = "外部 AI 调用失败，已保留本地诊断建议。"
        return result, "offline_fallback"


def enhance_with_deepseek(result: dict[str, Any], resume_text: str, enable_ai: bool) -> tuple[dict[str, Any], str]:
    """Enhance diagnosis and rewrite preview with a single model call."""
    from app.services.pipeline_utils import compact_evidence_pack

    ai_config = get_ai_runtime_config()
    if not enable_ai:
        return result, "core"
    if not ai_config["api_key"]:
        result["ai_fallback_reason"] = "未配置 DEEPSEEK_API_KEY，已自动使用规则诊断与规则改写。"
        return result, "offline_fallback"
    if is_production_like():
        return _enhance_production_with_evidence(result, ai_config)

    target_position = (result.get("target_position") or "").strip()
    target_source = result.get("target_position_source", "generic")
    source_label = {
        "manual": "手动输入岗位",
        "selected": "点选推荐岗位",
        "detected": "简历识别岗位",
        "generic": "通用建议",
    }.get(target_source, "通用建议")

    evidence_pack = compact_evidence_pack(result, resume_text)
    offline_diagnosis = result.get("diagnosis") or []
    offline_suggestions = result.get("suggestions") or []
    base_rewrite = result.get("rewrite_preview") if isinstance(result.get("rewrite_preview"), dict) else {}
    rewrite_samples = [
        {
            "section": item.get("section", ""),
            "original": item.get("original", ""),
            "suggested": item.get("suggested", ""),
            "focus": item.get("focus", ""),
        }
        for item in (base_rewrite.get("items") or [])[:5]
        if isinstance(item, dict)
    ]

    prompt = (
        "You are a Chinese resume optimization expert for university students. "
        "Return JSON only, no Markdown. Improve both diagnosis and rewrite output in one response.\n"
        "Required JSON fields:\n"
        "- diagnosis: string[] of concrete problems.\n"
        "- suggestions: string[] of executable changes.\n"
        "- structured: array of objects with problem/evidence/impact/direction/example.\n"
        "- rewrite_preview: object with summary and items. items must contain section/original/suggested/focus.\n"
        "Rules:\n"
        "1. Write all user-facing content in Simplified Chinese.\n"
        "2. Cite concrete resume evidence. Do not invent metrics; use __ only for internship/project duty lines when data is missing.\n"
        "3. Do NOT demand quantification for education, awards/honors, or skill specialty lists.\n"
        "4. Merge and sharpen the offline findings instead of repeating them verbatim.\n"
        "5. Rewrite items must be complete resume-ready sentences, not abstract advice.\n"
        "6. If parse_quality is low, only give file/format advice and do not invent experience.\n\n"
        f"Target position: {target_position or 'none'}\n"
        f"Target source: {source_label}\n"
        f"Evidence pack: {json.dumps(evidence_pack, ensure_ascii=False)}\n"
        f"Offline diagnosis: {json.dumps(offline_diagnosis[:6], ensure_ascii=False)}\n"
        f"Offline suggestions: {json.dumps(offline_suggestions[:6], ensure_ascii=False)}\n"
        f"Rule rewrite base: {json.dumps(rewrite_samples, ensure_ascii=False)}\n"
        f"Resume excerpt: {resume_text[:1800]}\n"
    )
    try:
        response = post_ai_json(
            ai_config["api_url"],
            headers={"Authorization": f"Bearer {ai_config['api_key']}", "Content-Type": "application/json"},
            payload={
                "model": ai_config["model"],
                "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_object"},
                "temperature": 0.32,
                "max_tokens": 1800,
            },
            timeout=35,
            attempts=2,
        )
        content = response.json()["choices"][0]["message"]["content"]
    except Exception as exc:
        result["ai_fallback_reason"] = f"DeepSeek 调用失败，已自动使用规则诊断与规则改写：{exc}"
        return result, "offline_fallback"

    try:
        enhanced = _parse_deepseek_json(content)
    except json.JSONDecodeError:
        result["ai_fallback_reason"] = "DeepSeek 返回内容不是有效 JSON，已自动使用规则诊断与规则改写。"
        return result, "offline_fallback"

    result["diagnosis"] = _merge_unique_strings(offline_diagnosis, enhanced.get("diagnosis"))
    result["suggestions"] = _merge_unique_strings(offline_suggestions, enhanced.get("suggestions"))

    ai_structured = enhanced.get("structured")
    if isinstance(ai_structured, list) and ai_structured:
        offline_structured = result.get("structured_suggestions") or []
        result["structured_suggestions"] = _merge_structured(offline_structured, ai_structured)
    elif not result.get("structured_suggestions"):
        result["structured_suggestions"] = build_structured_suggestions(
            result.get("scores", {}),
            result.get("sections", {}),
            result.get("match_result", {}),
            result.get("parse_quality", "medium"),
            result.get("evidence", {}),
        )

    rewrite_preview = _normalize_rewrite_preview(
        enhanced.get("rewrite_preview") or enhanced.get("rewrite"),
        base_rewrite,
        target_position,
    )
    if rewrite_preview:
        from app.services.optimized_resume import attach_optimized_resume

        skill_hints = []
        skill_graph = result.get("skill_graph") if isinstance(result.get("skill_graph"), dict) else {}
        skill_hints = skill_graph.get("hints") or []
        sections = result.get("sections") if isinstance(result.get("sections"), dict) else {}
        result["rewrite_preview"] = attach_optimized_resume(
            rewrite_preview,
            sections,
            skill_hints=skill_hints,
        )

    return result, "deepseek"


def _merge_unique_strings(base: list[str], incoming: Any, limit: int = 12) -> list[str]:
    merged = list(base) if isinstance(base, list) else []
    if isinstance(incoming, list):
        for item in incoming:
            text = str(item).strip()
            if text and text not in merged:
                merged.append(text)
    return merged[:limit]


def _merge_structured(base: list[dict[str, str]], incoming: list[Any], limit: int = 10) -> list[dict[str, str]]:
    merged = [item for item in base if isinstance(item, dict)]
    seen = {item.get("problem", "") for item in merged}
    for item in incoming:
        if not isinstance(item, dict):
            continue
        problem = str(item.get("problem", "")).strip()
        if not problem or problem in seen:
            continue
        seen.add(problem)
        merged.append(
            {
                "problem": problem,
                "evidence": str(item.get("evidence", "")),
                "impact": str(item.get("impact", "")),
                "direction": str(item.get("direction", "")),
                "example": str(item.get("example", "")),
            }
        )
        if len(merged) >= limit:
            break
    return merged


def _normalize_rewrite_preview(incoming: Any, fallback: dict[str, Any], target_position: str) -> dict[str, Any]:
    if not isinstance(incoming, dict):
        return fallback if isinstance(fallback, dict) else {}
    items: list[dict[str, str]] = []
    for item in incoming.get("items") or []:
        if not isinstance(item, dict):
            continue
        original = str(item.get("original", "")).strip()
        suggested = str(item.get("suggested", "")).strip()
        if not original or not suggested or original == suggested:
            continue
        items.append(
            {
                "section": str(item.get("section", "经历")).strip() or "经历",
                "original": original,
                "suggested": suggested,
                "focus": str(item.get("focus", "AI 深度改写")).strip() or "AI 深度改写",
            }
        )
        if len(items) >= 8:
            break
    if not items:
        return fallback if isinstance(fallback, dict) else {}
    return {
        "summary": str(incoming.get("summary") or f"AI 围绕「{target_position or '目标岗位'}」生成 {len(items)} 条改写参考。"),
        "items": items,
        "target_position": str(incoming.get("target_position") or target_position or ""),
        "mode": "deepseek",
    }


def _parse_deepseek_json(content: str) -> dict[str, Any]:
    cleaned = content.strip()
    fence_match = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, re.S)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    cleaned = cleaned.replace("\ufeff", "").strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start >= 0 and end > start:
            candidate = cleaned[start : end + 1]
            candidate = re.sub(r",\s*([}\]])", r"\1", candidate)
            return json.loads(candidate)
        raise
