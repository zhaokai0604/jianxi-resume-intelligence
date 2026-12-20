"""Compare two resumes on a shared evaluation basis, without publishing raw files."""

from difflib import SequenceMatcher
from math import isfinite
from pathlib import Path

from app.services.analysis_pipeline import run_analysis_pipeline
from app.services.employment_standards import review_resume
from app.services.score_engine import SECTION_LABELS, WEIGHTS, label_for_score
from app.utils.json_tools import loads

REVIEW_SECTIONS = ("projects", "internship", "skills", "campus", "education", "awards", "summary")
METRICS = {
    "experience_match": (("action_line_count", "具体行动"), ("hard_skill_evidence", "硬技能证据"),
                         ("soft_skill_evidence", "协作或交接证据"), ("result_line_count", "成果记录")),
    "highlight_strength": (("result_line_count", "成果记录"), ("metric_line_count", "含量化信息的语句")),
    "language_professionalism": (("vague_lines", "模糊表述"), ("weak_experience_lines", "笼统经历"),
                                 ("long_lines", "过长语句")),
}


def original_basis(record):
    sections = loads(record.sections_json, {})
    snapshot = sections.get("_evaluation_basis") or {}
    market = sections.get("_job_market_match") or {}
    weights = snapshot.get("weights") or sections.get("_weights_used") or {}
    if (
        not isinstance(weights, dict) or not weights or set(weights) - WEIGHTS.keys()
        or any(not isinstance(value, (int, float)) or not isfinite(value) or value < 0 for value in weights.values())
        or abs(sum(weights.values()) - 1) > 0.001
    ):
        weights = {}
    description = snapshot.get("description")
    if description is None:
        description = market.get("job_description") if market.get("adopted_as_target") else record.job_description
    basis = {"position": record.target_position or "", "description": description or "", "weights": weights,
             "template": snapshot.get("template") or sections.get("_weight_template") or "default"}
    if snapshot.get("requirement_source"):
        basis["requirement_source"] = snapshot["requirement_source"]
    elif market.get("adopted_as_target"):
        basis["requirement_source"] = {"title": record.target_position, "url": market.get("source_url") or "",
                                       "type": "已核验招聘"}
    return basis


def section_changes(before, after):
    changes = []
    for key in REVIEW_SECTIONS:
        a = _lines(before.get(key))
        b = _lines(after.get(key))
        for tag, start_a, end_a, start_b, end_b in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
            if tag == "equal":
                continue
            changes.append({"section": SECTION_LABELS[key], "kind": tag,
                            "before": "\n".join(a[start_a:end_a][:2]),
                            "after": "\n".join(b[start_b:end_b][:2])})
            if len(changes) == 8:
                return changes
    return changes


def _lines(values):
    if not isinstance(values, list):
        return []
    return [" ".join(value.split())[:200] for value in values[:120] if isinstance(value, str) and value.strip()]


def _count(evidence, key):
    value = evidence.get(key, 0)
    return len(value) if isinstance(value, (list, dict)) else value


def compare_results(base_record, revision, original, updated, basis, used_original_weights):
    old, new = original["result"], updated["result"]
    old_sections, new_sections = old["sections"], new["sections"]
    dimensions = []
    for key, weight in basis["weights"].items():
        a, b = old["scores"][key], new["scores"][key]
        details = []
        for metric, label in METRICS.get(key, ()):
            earlier, later = _count(old["evidence"], metric), _count(new["evidence"], metric)
            if earlier != later:
                details.append(f"{label} {earlier} → {later} 项")
        if key == "job_match":
            old_hits = set(old["match_result"].get("matched_keywords", []))
            new_hits = set(new["match_result"].get("matched_keywords", []))
            if new_hits - old_hits:
                details.append("新增岗位命中：" + "、".join(sorted(new_hits - old_hits)[:6]))
            if old_hits - new_hits:
                details.append("减少岗位命中：" + "、".join(sorted(old_hits - new_hits)[:6]))
        if key == "content_completeness":
            added = [SECTION_LABELS[area] for area in REVIEW_SECTIONS if not old_sections.get(area) and new_sections.get(area)]
            removed = [SECTION_LABELS[area] for area in REVIEW_SECTIONS if old_sections.get(area) and not new_sections.get(area)]
            if added:
                details.append("补齐栏目：" + "、".join(added))
            if removed:
                details.append("减少栏目：" + "、".join(removed))
        delta = round(b - a, 2)
        if delta and not details:
            details.append("此维度在相同规则下重新计分，详见两版诊断")
        dimensions.append({"name": label_for_score(key), "before": a, "after": b, "delta": delta,
                           "weight": round(weight * 100, 2), "contribution": round(delta * weight, 2), "reasons": details})
    total_delta = round(new["total_score"] - old["total_score"], 1)
    reliability_warning = "low" in (old["parse_quality"], new["parse_quality"])
    old_review = review_resume(basis["position"], old_sections, jd=basis["description"], jd_source=basis.get("requirement_source"))
    revised_review = review_resume(basis["position"], new_sections, jd=basis["description"], jd_source=basis.get("requirement_source"))
    old_rows = {row["key"]: row for row in old_review["rows"]}
    for row in revised_review["rows"]:
        row["before_level"] = old_rows[row["key"]]["level"]
        row["before_excerpt"] = old_rows[row["key"]]["excerpt"]
    return {
        "position": basis["position"], "before_id": base_record.id, "after_id": revision.id,
        "before_version": base_record.version_no, "after_version": revision.version_no,
        "before_score": old["total_score"], "after_score": new["total_score"], "delta": total_delta,
        "historical_score": base_record.total_score, "used_original_weights": used_original_weights,
        "dimensions": sorted(dimensions, key=lambda item: abs(item["contribution"]), reverse=True),
        "changes": section_changes(old_sections, new_sections), "parse_warning": reliability_warning,
        "adjustment": round(total_delta - sum(item["contribution"] for item in dimensions), 2),
        "role_review": revised_review,
    }


def run_reassessment(base_record, revision, original_path: Path, revision_path: Path, basis):
    used_original_weights = bool(basis["weights"])
    old = run_analysis_pipeline(original_path, basis["position"], basis["description"], False, fixed_basis=basis)
    comparison_basis = {**basis, "weights": old["result"]["weights_used"], "template": old["result"]["weight_template"]}
    new = run_analysis_pipeline(revision_path, basis["position"], basis["description"], False, fixed_basis=comparison_basis)
    new["sections_payload"]["_reassessment"] = compare_results(
        base_record, revision, old, new, comparison_basis, used_original_weights,
    )
    return new
