"""Employment tools and orchestration. Resume data stays on the application server."""

import json
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from time import monotonic
from typing import Annotated
from urllib.parse import urlsplit

import anyio
import requests
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import Field
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import SessionLocal
from app.models.employment_agent import EmploymentConversation, EmploymentSkill, EmploymentTurn
from app.models.entities import AnalysisRecord, JobProfile, User
from app.services.ai_http import get_ai_session, reset_ai_session
from app.services.employment_checkpoints import position_key, safe_checkpoint_value, save_checkpoint
from app.services.employment_coaching import coaching_reply, update_coaching_facts
from app.services.employment_documents import conversation_documents, safe_text
from app.services.employment_memory import memory_enabled, memory_proposal, recall_memory
from app.services.employment_model import (
    ACTIVITY_LABELS,
    MODEL_SKILL,
    WEB_TOOLS,
    ModelUnavailable,
    is_waiting_answer,
    run_model,
    tool_for_display,
    tool_for_model,
    user_answer,
)
from app.services.employment_office import (
    EXPORT_TOOLS,
    SlideData,
    WorksheetData,
    office_text,
    prepare_sheets,
    prepare_slides,
)
from app.services.employment_standards import review_resume
from app.services.employment_web import fetch_public_page
from app.services.external_evidence import build_external_evidence
from app.services.interview_engine import build_interview_prep
from app.services.job_market import list_public_jobs
from app.services.job_profile_presets import list_job_profile_presets
from app.services.match_engine import match_job
from app.services.platform_service import build_version_compare, process_single_analysis
from app.services.recruitment_evidence import (
    declared_education,
    education_level,
    recruitment_window,
    verify_recruitment,
)
from app.services.runtime_config import get_ai_runtime_config
from app.utils.json_tools import loads
from app.utils.time import utc_now

logger = logging.getLogger(__name__)
TOOL_NAMES = {"search_jobs", "read_diagnosis", "compare_versions", "prepare_interview", "search_public_jobs"}
TOOL_NAMES.update({"read_document", "search_public_web", "read_public_page", "get_resume_report", *EXPORT_TOOLS})
BUILTIN_SKILLS = [
    {"slug": "job-search", "name": "岗位查询", "description": "查询岗位要求和公开招聘来源",
     "keywords": ["岗位", "招聘", "要求", "投", "适合"], "tools": ["search_jobs", "search_public_jobs"]},
    {"slug": "resume-review", "name": "诊断与复评", "description": "根据简历证据给出建议并比对修订版",
     "keywords": ["简历", "改", "补", "扣分", "复评", "对比", "实训", "实习"],
     "tools": ["search_jobs", "search_public_jobs", "read_diagnosis", "compare_versions"]},
    {"slug": "interview", "name": "面试训练", "description": "依据岗位生成面试练习题",
     "keywords": ["面试", "出题", "面试题"], "tools": ["search_jobs", "search_public_jobs", "prepare_interview"]},
    {"slug": "document-work", "name": "文档处理", "description": "阅读公开或脱敏的文档，提取要点、比较或改写并导出 Word",
     "instructions": "按读者和目的组织正文，保留关键事实、行动项和出处。直接交付可编辑 Word。",
     "keywords": [], "tools": ["read_document", "export_word"]},
    {"slug": "spreadsheet-work", "name": "表格整理", "description": "读取 Excel 或 CSV，整理统计、对比和结构化数据并生成 Excel",
     "instructions": "保留列名和单位，把可计算的值保留为数字，区分原始值、汇总和未知值。可按内容分工作表。",
     "keywords": [], "tools": ["read_document", "export_xlsx"]},
    {"slug": "presentation-work", "name": "PPT 制作", "description": "读演示文稿或文字材料，制作可编辑 PowerPoint 幻灯片",
     "instructions": "每页聚焦一个观点，标题明确，正文突出可核实的事实和证据，字数适合投屏。",
     "keywords": [], "tools": ["read_document", "export_pptx"]},
    {"slug": "public-research", "name": "网页资料整理", "description": "搜索或读取用户给出的公开网页，核对信息、引用来源并整理成文件",
     "instructions": "优先阅读原始来源。区分已读原文和仅有搜索摘要，标出信息日期，可整理成 Word、Excel 或 PPT。",
     "keywords": [], "tools": ["search_public_web", "read_public_page", "export_word", "export_xlsx", "export_pptx"]},
]
BUILTIN_SKILLS = [{"instructions": "", **skill, "version": 2 if skill["slug"] == "resume-review" else 1,
                   "builtin": True, "enabled": True} for skill in BUILTIN_SKILLS]


def public_label(value, limit=60):
    value = str(value or "").strip()
    if not re.fullmatch(r"[\u3400-\u9fffa-zA-Z0-9＋+＆&. /-]{1," + str(limit) + "}", value):
        return ""
    if re.search(r"\d{5,}|姓名|电话|邮箱|简历如下", value):
        return ""
    return value


def infer_position(text):
    patterns = (
        r"(?:想投|打算投|改投|想应聘|换成|换到|求职方向[是为]?|目标岗位[是为]?)[：: ]*([^，。！？?,!\n]{2,30})",
        r"(?:查一下|查询|找一下|了解一下|应聘)[：: ]*([^，。！？?,!\n]{2,30})",
        r"^([^，。！？?,!\n]{2,25}?)(?:这个岗位|岗位要求|招聘要求|需要什么|好找吗)",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            value = re.split(r"的(?:招聘|岗位要求|面试)|这个岗位|有哪些|怎么样|可以吗|能吗|怎么|面试题|招聘|岗位要求", match[1])[0]
            if value not in {"岗位", "合适岗位", "简历", "我的简历"}:
                return public_label(value)
    return ""


def select_skill(skills, explicit, text, context, previous):
    if explicit:
        for skill in skills:
            if skill["slug"] == explicit:
                return skill
        raise ValueError("技能已停用或不存在")
    if context.get("record_id") and re.search(r"(?:诊断|评估|修改|看).{0,8}简历|简历.{0,8}(?:诊断|改写|修改|建议|评估)|复评", text):
        return BUILTIN_SKILLS[1]
    matches = [(sum(len(word) for word in skill["keywords"] if word in text), skill) for skill in skills]
    hits, chosen = max(matches, key=lambda item: (item[0], not item[1]["builtin"]))
    if hits:
        return chosen
    previous_slug = previous.skill_snapshot.get("slug") if previous else None
    if context.get("record_id") and re.search(r"继续|这段经历|上面补充|写成一句|合成一条", text):
        return BUILTIN_SKILLS[1]
    return next((skill for skill in skills if skill["slug"] == previous_slug),
                BUILTIN_SKILLS[1] if context.get("record_id") else BUILTIN_SKILLS[0])


def owned_record(db, user_id, org_id, record_id):
    if not record_id:
        return None
    return db.scalar(select(AnalysisRecord).where(
        AnalysisRecord.id == record_id, AnalysisRecord.user_id == user_id,
        AnalysisRecord.organization_id == org_id, AnalysisRecord.status == "success",
    ))


def clean_url(value):
    try:
        parsed = urlsplit(value)
        return value if parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username else ""
    except ValueError:
        return ""


def sourced_urls(evidence):
    sources = {}
    for key in ("search_jobs", "search_public_jobs", "search_public_web", "read_public_page"):
        result = (evidence or {}).get(key) or {}
        for item in result.get("items") or [result]:
            url = clean_url(item.get("url") or "")
            if url and item.get("title"):
                sources[url] = {"title": office_text(item["title"], 180), "url": url}
    return sources


def useful_search_title(title, position=""):
    if not title or re.search(r"题库|模拟试题|考试真题|岗位实务.*答案|练习题|刷题", title):
        return False
    core = re.sub(r"(?:工程师|技术员|专员|助理|操作员|岗位|人员|实习生)+$", "", position).casefold()
    core = re.sub(r"\s+", "", core)
    title_text = re.sub(r"\s+", "", title.casefold())
    if not core or core in title_text:
        return True
    chinese = re.findall(r"[\u3400-\u9fff]+", core)
    distinctive = {word[i:i + 2] for word in chinese for i in range(len(word) - 1)}
    distinctive -= {"高级", "初级", "专业", "相关", "技术", "管理", "工作", "工程"}
    if distinctive:
        return sum(term in title_text for term in distinctive) >= min(2, len(distinctive))
    words = set(re.findall(r"[a-z0-9+#]{2,}", position.casefold()))
    return not words or words.issubset(set(re.findall(r"[a-z0-9+#]{2,}", title.casefold())))


def public_source_type(title):
    if re.search(r"招聘|招录|招募|vacanc|hiring|careers", title, re.I):
        return "公开招聘线索"
    if re.search(r"职业标准|技能等级标准|职业技能标准", title):
        return "职业标准资料"
    return "相关岗位资料"


def search_web(position, region, education=""):
    """Send only bounded public job labels to the configured search provider."""
    if not position:
        return {"status": "missing_position", "items": []}
    key = os.getenv("EMPLOYMENT_BRAVE_SEARCH_KEY", "").strip()
    if not key:
        with ThreadPoolExecutor(max_workers=2) as workers:
            official = workers.submit(search_with_qwen, position, region, education=education)
            platforms = workers.submit(search_with_qwen, position, region, education=education, platform_details=True)
            results = [official.result(), platforms.result()]
        if all(result["status"] in {"unconfigured", "unavailable"} for result in results):
            return {"status": results[0]["status"], "items": []}
        verified = verify_recruitment([item for result in results for item in result["items"]], position, education, region=region)
        if verified["items"]:
            return verified
        supplementary = search_with_qwen(position, region, education=education, supplementary=True)
        checked = verify_recruitment(supplementary["items"], position, education, region=region)
        checked["unavailable_count"] += verified["unavailable_count"]
        checked["closed_count"] += verified["closed_count"]
        checked["education_mismatch_count"] = checked.get("education_mismatch_count", 0) + verified.get("education_mismatch_count", 0)
        return checked
    since, today = recruitment_window()
    try:
        response = requests.get(
            "https://api.search.brave.com/res/v1/web/search",
            headers={"X-Subscription-Token": key, "Accept": "application/json"},
            params={"q": " ".join(filter(None, [position, region, education, "招聘 官网 岗位详情 任职要求"])),
                    "count": 16, "freshness": f"{since}to{today}"},
            timeout=(5, 10),
        )
        response.raise_for_status()
        rows = response.json().get("web", {}).get("results", [])
    except (requests.RequestException, ValueError):
        return {"status": "unavailable", "items": []}
    items = [{"title": str(row.get("title", ""))[:150], "url": clean_url(row.get("url", "")),
              "snippet": re.sub(r"<[^>]+>", "", str(row.get("description", "")))[:320],
              "type": public_source_type(str(row.get("title", ""))), "checked_at": utc_now().date().isoformat()}
             for row in rows]
    items = [item for item in items if item["url"] and useful_search_title(f'{item["title"]} {item["snippet"]}', position)]
    return verify_recruitment(items, position, education, region=region)


def search_with_qwen(position, region, *, general=False, education="", platform_details=False, supplementary=False):
    config = get_ai_runtime_config()
    if not config["api_key"] or config["provider"] != "openai_compatible":
        return {"status": "unconfigured", "items": []}
    if not re.fullmatch(
        r"https://(?:dashscope\.aliyuncs\.com|[a-z0-9-]+\.cn-beijing\.maas\.aliyuncs\.com)/compatible-mode/v1/chat/completions",
        config["api_url"],
    ):
        return {"status": "unconfigured", "items": []}
    host = urlsplit(config["api_url"]).netloc
    url = f"https://{host}/api/v1/services/aigc/text-generation/generation"
    headers = {"Authorization": f"Bearer {config['api_key']}", "X-DashScope-SSE": "enable"}
    since, today = recruitment_window()
    query = f"查询以下主题的公开资料，优先政府或机构官网：{position}。只总结来源里能看到的事实。" if general else (
        f"查找 {since} 至 {today} 期间发布的职位详情和招聘公告原文。"
        f"岗位：{position}。地区：{region or '不限'}。求职者学历：{education or '未提供'}。"
        "先查企业招聘官网、政府人社招聘公告、学校就业网和 BOSS 直聘 job_detail 单个岗位详情。"
        "官方或 BOSS 岗位不足时补查其他平台的独立岗位详情。只返回可点开的具体页面，"
        "跳过招聘汇总页、工资统计、转载、过期公告。逐条找实际公布的发布日期、报名截止时间和学历要求。"
    )
    options = {"forced_search": True, "enable_source": True, "enable_citation": True,
               "prepend_search_result": True, "search_strategy": "turbo" if general or platform_details else "max"}
    if platform_details:
        query = (f"查找{region or '不限地区'}「{position}」的单个招聘职位详情。"
                 f"优先{today}之前最近30天，学历{education or '不限'}，可查同类实习岗位。"
                 "优先 BOSS 直聘 job_detail，也查实习僧 intern、智联及其他平台的具体职位详情。"
                 "提供职位的真实链接；不要招聘频道列表和薪资统计。")
        options["assigned_site_list"] = ["zhipin.com", "shixiseng.com", "zhaopin.com", "51job.com", "liepin.com"]
    if supplementary:
        query = (f"搜索 {region or '不限地区'} {position} 或同类实习职位的可打开招聘详情。"
                 f"优先近30天，{education or '学历不限'}。请返回实习僧等招聘平台上能直接查看任职要求和投递截止日期的单岗链接。")
        options["assigned_site_list"] = ["shixiseng.com", "chinahzrc.com", "o-hr.com", "zhaopin.com"]
        options["search_strategy"] = "turbo"
    payload = {
        "model": config["model"],
        "input": {"messages": [{"role": "user", "content": query}]},
        "parameters": {"result_format": "message", "incremental_output": True, "enable_search": True,
                       "max_tokens": 380, "search_options": options},
    }
    rows = []
    synthesis = ""
    started_at = monotonic()
    try:
        with get_ai_session().post(url, headers=headers, json=payload, stream=True, timeout=(6, 20)) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if monotonic() - started_at > 35:
                    break
                if not line.startswith(b"data:"):
                    continue
                frame = json.loads(line[5:])
                output = frame.get("output") or {}
                matches = (output.get("search_info") or {}).get("search_results") or []
                if matches:
                    if general:
                        rows = matches
                    else:
                        seen = {row.get("url") or row.get("link") for row in rows}
                        rows.extend(row for row in matches if (row.get("url") or row.get("link")) not in seen
                                    and useful_search_title(str(row.get("title") or "") + " " + str(
                                        row.get("snippet") or row.get("description") or row.get("summary") or ""
                                    ), position))
                choices = output.get("choices") or []
                if choices:
                    delta = (choices[0].get("message") or {}).get("content")
                    if isinstance(delta, str):
                        synthesis = (synthesis + delta)[:1300]
                if rows and (len(synthesis) >= 1000 or choices and choices[0].get("finish_reason") in {"stop", "length"}):
                    break
    except (requests.RequestException, ValueError, AttributeError, TypeError) as exc:
        if isinstance(exc, requests.ConnectionError | requests.exceptions.ChunkedEncodingError):
            reset_ai_session()
        logger.warning("search_with_qwen failed: exc=%s", type(exc).__name__)
        if not rows:
            return {"status": "unavailable", "items": []}
    items = []
    for row in rows:
        url = clean_url(row.get("url") or row.get("link") or "")
        title = str(row.get("title") or "").strip()
        if url and title and not any(item["url"] == url for item in items):
            items.append({"title": title[:150], "url": url,
                          "snippet": str(row.get("snippet") or row.get("description") or row.get("summary") or "")[:320],
                          "type": public_source_type(title), "checked_at": utc_now().date().isoformat()})
    return {"status": "ok" if items else "empty", "items": items[:5 if general else 12],
            "source_summary": user_answer(synthesis) if items and not is_waiting_answer(synthesis) else ""}


def make_mcp_server(user_id, org_id, context, allowed, *, evidence=None, skills=()):
    server = FastMCP("职途智诊")
    allowed = set(allowed) - (WEB_TOOLS if not context.get("web_enabled", True) else set())

    @server.tool()
    def search_jobs(position: str, region: str = "") -> dict:
        """Read matching public job records, job presets, and the current account's job profiles."""
        position = public_label(position)
        region = public_label(region, 30)
        if not position:
            return {"items": [], "status": "missing_position"}
        with SessionLocal() as db:
            saved = db.scalars(select(JobProfile).where(
                JobProfile.user_id == user_id, JobProfile.organization_id == org_id,
                JobProfile.status != "archived", JobProfile.guest_session_id.is_(None),
            )).all()
            profiles = [{"target_position": row.target_position or row.name, "requirement_summary": row.requirement_summary}
                        for row in saved]
        items = []
        needle = position.casefold().replace(" ", "")
        for row, kind in (
            *((row, "已核验招聘") for row in list_public_jobs()),
            *((row, "我的岗位画像") for row in profiles),
            *((row, "岗位画像预设") for row in list_job_profile_presets()),
        ):
            name = str(row.get("target_position") or row.get("name") or "")
            location = str(row.get("city") or "")
            normalized = name.casefold().replace(" ", "")
            if not normalized or (needle not in normalized and normalized not in needle):
                continue
            if region and kind == "已核验招聘" and region not in location:
                continue
            items.append({
                "title": name, "type": kind, "region": location,
                "url": clean_url(row.get("source_url") or ""),
                "requirements": row.get("must_skills") or row.get("requirement_summary") or row.get("description") or "",
                "responsibilities": row.get("responsibilities") or [],
            })
        sufficient = any(item["requirements"] and (not region or item["region"]) for item in items)
        return {"items": items[:5], "status": "ok" if sufficient else "insufficient"}

    @server.tool()
    async def search_public_jobs(position: str, region: str = "", education: str = "", original_url: str = "") -> dict:
        """查近期招聘原文。education 传入用户明确的学历；original_url 原样传入用户给出或已搜到的单岗链接。"""
        args = (public_label(position), public_label(region or context.get("region"), 30))
        level = context.get("recruitment_education", "") or education_level(education)
        if original_url and args[0]:
            allowed_sources = sourced_urls(evidence)
            if original_url not in allowed_sources and original_url not in context.get("provided_urls", ()):
                return {"status": "source_not_available", "items": []}
            return await anyio.to_thread.run_sync(partial(
                verify_recruitment, [{"url": original_url, "title": allowed_sources.get(original_url, {}).get("title") or args[0]}],
                args[0], level, region=args[1],
            ))
        return await anyio.to_thread.run_sync(search_web, *args, *((level,) if level else ()))

    @server.tool()
    def read_diagnosis(position: str = "", requirements: str = "") -> dict:
        """读取当前会话中已关联的简历诊断。独立于普通文档附件；传入目标岗位和从招聘资料提取的要求可逐项对照。"""
        with SessionLocal() as db:
            row = owned_record(db, user_id, org_id, context.get("record_id"))
            if not row:
                return {"status": "missing_record"}
            sections = loads(row.sections_json, {})
            match = loads(row.match_result_json, {})
            preview = sections.get("_rewrite_preview") or {}
            original = next((item.get("original", "") for item in preview.get("items", [])
                             if item.get("section") == "实习/项目" and item.get("original")), "")
            if not original:
                original = next((line for key in ("projects", "internship") for line in sections.get(key, [])
                                 if isinstance(line, str) and 10 <= len(line) <= 140
                                 and re.search(r"负责|参与|协助|独立", line)), "")
            result = {"status": "ok", "record_id": row.id, "score": row.total_score,
                    "position": row.target_position, "diagnosis": loads(row.diagnosis_json, [])[:4],
                    "suggestions": loads(row.suggestions_json, [])[:4],
                    "original": original,
                    "missing_skills": (match.get("missing_keywords") or [])[:5],
                    "external": build_external_evidence({"sections": sections, "parse_quality": sections.get("_parse_quality")})}
            result["review_inputs"] = {
                "sections": {key: sections.get(key, []) for key in ("internship", "projects", "campus", "skills", "awards")},
                "jd": ((sections.get("_evaluation_basis") or {}).get("description") or row.job_description)
                if not context.get("position") or context["position"] == row.target_position else "",
            }
            market = sections.get("_job_market_match") or {}
            saved_source = (sections.get("_evaluation_basis") or {}).get("requirement_source")
            if saved_source:
                result["review_inputs"]["source"] = saved_source
            elif market.get("adopted_as_target"):
                result["review_inputs"]["source"] = {
                    "title": market.get("target_position") or "已核验岗位",
                    "url": clean_url(market.get("source_url") or ""), "type": "已核验招聘",
                }
            if context.get("jd"):
                resume_sections = {key: value for key, value in sections.items()
                                   if not key.startswith("_") and isinstance(value, list)}
                resume_text = "\n".join(str(line) for value in resume_sections.values() for line in value)
                jd_match = match_job(resume_text, [], context.get("position", ""), context["jd"], "manual",
                                     sections=resume_sections)
                result["jd_matched"] = jd_match.get("matched_keywords", [])[:6]
                result["jd_missing"] = jd_match.get("missing_keywords", [])[:6]
            if evidence is not None:
                inputs = result["review_inputs"]
                target = public_label(position) or context.get("position") or row.target_position or ""
                requirements = safe_text(requirements[:1600]).strip()
                result["role_review"] = review_resume(
                    target, inputs["sections"],
                    jd=requirements or (inputs["jd"] if target == row.target_position else ""),
                    jobs=(evidence.get("search_jobs") or {}).get("items", ()),
                    web=(evidence.get("search_public_jobs") or {}).get("items", ()),
                    jd_source=None if requirements else inputs.get("source"),
                )
            return result

    @server.tool()
    def compare_versions() -> dict:
        """Compare two accessible versions of the same resume for the same target job."""
        with SessionLocal() as db:
            a = owned_record(db, user_id, org_id, context.get("record_id"))
            b = owned_record(db, user_id, org_id, context.get("compare_record_id"))
            if not a or not b:
                return {"status": "missing_versions"}
            if (a.id == b.id or (a.root_record_id or a.id) != (b.root_record_id or b.id)
                    or a.target_position != b.target_position or a.job_description != b.job_description
                    or a.job_profile_id != b.job_profile_id or a.analysis_mode != b.analysis_mode):
                return {"status": "different_basis"}
            if a.version_no > b.version_no:
                a, b = b, a
            data = build_version_compare(a, b)
            return {"status": "ok", "record_ids": [a.id, b.id], "a": a.total_score, "b": b.total_score,
                    "dimensions": data.get("dimension_deltas", [])[:6]}

    @server.tool()
    def prepare_interview(position: str = "") -> dict:
        """Generate practice questions with the existing interview engine."""
        with SessionLocal() as db:
            row = owned_record(db, user_id, org_id, context.get("record_id"))
            sections = loads(row.sections_json, {}) if row and evidence is None else {}
            raw_match = loads(row.match_result_json, {}) if row else {}
            if row and evidence is None:
                match = raw_match
            elif row and isinstance(raw_match, dict):
                match = {
                    "target_position": safe_text(row.target_position or ""),
                    "matched_keywords": [safe_text(k) for k in (raw_match.get("matched_keywords") or [])[:5]],
                    "missing_keywords": [safe_text(k) for k in (raw_match.get("missing_keywords") or [])[:5]],
                }
            else:
                match = {}
            diagnosis = loads(row.diagnosis_json, []) if row and evidence is None else []
            result = build_interview_prep(sections, match, diagnosis, public_label(position), enable_ai=False)
            questions = [question for group in result.get("categories", []) for question in group.get("questions", [])]
            return {"status": "ok", "training": questions[:6]}

    @server.tool()
    def read_document() -> dict:
        """读取对话中最近关联的公开或脱敏附件，包括 Word、PDF、文本、Excel 和 PPT。普通附件与关联简历独立。"""
        documents = conversation_documents(context)
        if not documents:
            return {"status": "missing_document"}
        if len(documents) == 1:
            return {"status": "ok", **documents[0]}
        return {"status": "ok", "filenames": [item["filename"] for item in documents],
                "truncated": any(item["truncated"] for item in documents),
                "text": "\n\n".join(f"【{safe_text(item['filename'])}】\n{item['text']}" for item in documents)}

    @server.tool()
    async def search_public_web(topic: str) -> dict:
        """Search public sources using a short public topic, never personal data or private excerpts."""
        topic = public_label(re.sub(r"[，、：:；;？?（）()《》「」“”\"|]", " ", topic), 80) if safe_text(topic) == topic else ""
        if not topic:
            return {"status": "invalid_public_topic", "items": []}
        return await anyio.to_thread.run_sync(partial(search_with_qwen, topic, "", general=True))

    @server.tool()
    async def read_public_page(url: str) -> dict:
        """阅读用户给出的 HTTPS 网页或搜索结果的公开网页正文。网址按原样传入。"""
        if url not in sourced_urls(evidence) and url not in context.get("provided_urls", ()):
            return {"status": "source_not_available"}
        return await anyio.to_thread.run_sync(fetch_public_page, url)

    @server.tool()
    def get_resume_report() -> dict:
        """Prepare access to the existing downloadable Word diagnosis report for the attached resume."""
        with SessionLocal() as db:
            row = owned_record(db, user_id, org_id, context.get("record_id"))
            return {"status": "ok", "record_id": row.id} if row else {"status": "missing_record"}

    @server.tool()
    def export_word(title: str, body: str) -> dict:
        """Create a downloadable Word attachment with complete text. Use Markdown headings and simple bullets."""
        title = office_text(title, 80)
        body = office_text(user_answer(body), 10000)
        if not title or not body:
            return {"status": "missing_content", "title": title}
        return {"status": "ok", "title": title, "body": body, "sources": list(sourced_urls(evidence).values())[:12]}

    @server.tool()
    def export_xlsx(title: str, summary: str, sheets: Annotated[list[WorksheetData], Field(min_length=1, max_length=5)]) -> dict:
        """生成可下载 Excel。每张表填 name、columns、rows。数值使用 JSON 数字。summary 写给用户看。"""
        title = office_text(title, 80)
        tables = prepare_sheets(sheets)
        if not title or not tables:
            return {"status": "invalid_content", "title": title}
        return {"status": "ok", "title": title, "summary": office_text(summary, 600), "sheets": tables,
                "sources": list(sourced_urls(evidence).values())[:12]}

    @server.tool()
    def export_pptx(title: str, summary: str, slides: Annotated[list[SlideData], Field(min_length=1, max_length=10)]) -> dict:
        """生成可编辑 PowerPoint。封面由 title 自动生成，slides 只传正文页，每页填 title 和 points。summary 写给用户看。"""
        title = office_text(title, 80)
        pages = prepare_slides(slides)
        if pages and ("封面" in pages[0]["title"] or pages[0]["title"] == title):
            pages = pages[1:]
        if not title or not pages:
            return {"status": "invalid_content", "title": title}
        return {"status": "ok", "title": title, "summary": office_text(summary, 600), "slides": pages,
                "sources": list(sourced_urls(evidence).values())[:12]}

    @server.tool()
    def use_skill(slug: str) -> dict:
        """Read the selected enabled skill's instructions and see its suggested MCP tools."""
        skill = next((item for item in skills if item["slug"] == slug), None)
        if not skill:
            return {"status": "unknown_skill"}
        return {"status": "ok", "name": skill["name"], "slug": skill["slug"],
                "instructions": safe_text(skill["instructions"] or skill["description"]), "tools": skill["tools"]}

    @server.tool()
    def remember_revision_progress(position: str, progress: str, user_quote: str) -> dict:
        """提取本轮用户明确说出的目标岗位或简历修改进度。user_quote 必须逐字来自本轮用户消息。未提及的字段留空。"""
        source = context.get("checkpoint_message_text", "")
        if len(user_quote.strip()) < 4 or user_quote.strip() not in source:
            return {"status": "missing_user_evidence"}
        position = safe_checkpoint_value("position", position)
        progress = safe_checkpoint_value("guidance", progress)
        if position and position_key(position) not in position_key(user_quote):
            position = ""
        active_position = context.get("position") or ""
        if position and active_position and position_key(position) != position_key(active_position):
            return {"status": "position_conflict"}
        if not (position or progress):
            return {"status": "no_new_progress"}
        return {"status": "ok", "position": position, "progress": progress}

    for tool in TOOL_NAMES - set(allowed):
        server.remove_tool(tool)
    if evidence is None:
        server.remove_tool("use_skill")
    if not context.get("checkpoint_message_text"):
        server.remove_tool("remember_revision_progress")
    return server


async def gather_evidence(user_id, org_id, context, skill):
    tools = [tool for tool in skill["tools"] if context.get("web_enabled", True) or tool not in WEB_TOOLS]
    server = make_mcp_server(user_id, org_id, context, tools)
    evidence = {}
    async with create_connected_server_and_client_session(server) as client:
        for tool in tools:
            if tool == "search_public_jobs" and evidence.get("search_jobs", {}).get("status") == "ok":
                continue
            if tool == "compare_versions" and not context.get("compare_record_id"):
                continue
            arguments = {}
            if tool in {"search_jobs", "search_public_jobs", "prepare_interview"}:
                arguments["position"] = context.get("position", "")
            if tool in {"search_jobs", "search_public_jobs"}:
                arguments["region"] = context.get("region", "")
            result = await client.call_tool(tool, arguments)
            if result.isError:
                raise RuntimeError("就业 MCP 工具调用失败")
            payload = result.structuredContent
            if payload is None and len(result.content) == 1 and result.content[0].type == "text":
                payload = json.loads(result.content[0].text)
            if not isinstance(payload, dict):
                raise RuntimeError("就业 MCP 工具返回格式无效")
            evidence[tool] = payload
    return evidence


def local_answer(evidence, context, message, coaching=None):
    position = context.get("position") or ""
    parts = []
    job = evidence.get("search_jobs", {})
    web = evidence.get("search_public_jobs", {})
    diagnosis = evidence.get("read_diagnosis", {})
    compare = evidence.get("compare_versions", {})
    if position:
        parts.append(f"当前目标岗位为「{position}」。")
    if coaching and coaching["facts"]:
        parts.append(coaching_reply(diagnosis.get("original", ""), coaching["facts"], coaching["changes"], message, coaching["review"]))
        return "\n\n".join(parts)
    if job.get("items"):
        parts.append("岗位库依据\n" + "\n".join(
            f"• {row['title']}（{row['type']}）\n  " + (
                "、".join(row["requirements"][:6]) if isinstance(row["requirements"], list) else row["requirements"]
            ) for row in job["items"][:3]
        ))
    if web.get("items"):
        parts.append("找到相关公开来源。在招情况和任职条件请以发布方原页面为准。\n" + "\n".join(
            f"• {row['title']}（{row['type']}）" + (f"\n  {row['snippet']}" if row["snippet"] else "")
            for row in web["items"][:3]
        ))
    elif web.get("status") in {"unconfigured", "unavailable", "empty"}:
        parts.append("岗位库依据不足，本轮未能补到公开招聘资料。可以补充地区或贴出招聘要求，我会按你提供的内容继续。")
    if diagnosis.get("status") == "ok":
        parts.append(f"已读取你的简历诊断，原记录评分 {diagnosis['score']:.1f} 分。")
        if position and diagnosis["position"] and position != diagnosis["position"]:
            parts.append(f"这条诊断来自「{diagnosis['position']}」的分析记录。")
        if coaching:
            parts.append(coaching_reply(diagnosis.get("original", ""), [], [], message, coaching["review"]))
        else:
            issues = [line for line in diagnosis["diagnosis"] if isinstance(line, str) and line]
            if issues:
                parts.append("原诊断重点\n" + "\n".join(f"• {line}" for line in issues[:3]))
            tips = [line for line in diagnosis["suggestions"] if isinstance(line, str) and line]
            if tips:
                parts.append("可先修改\n" + "\n".join(f"• {line}" for line in tips[:3]))
            if diagnosis.get("missing_skills"):
                parts.append("待确认技能为 " + "、".join(diagnosis["missing_skills"]) + "。可补充实际项目里的操作和成果。")
            parts.append("选一段最接近岗位的实习或实训，说明你用过什么工具、独立负责哪一步、留下什么记录。手头有真实统计时，可补任务量、覆盖范围或耗时。")
    elif diagnosis.get("status") == "missing_record":
        parts.append("请关联一份已分析的简历，我就能基于记录解释扣分、追问证据并给出修改建议。")
    if compare.get("status") == "ok":
        parts.append(f"两份历史记录的保存分数为 {compare['a']:.1f} 和 {compare['b']:.1f}。评分规则版本若有变化，应以同一规则复评后再比较。")
    elif compare:
        parts.append("请选同一份简历、同一岗位且分析条件一致的两个版本。")
    questions = evidence.get("prepare_interview", {}).get("training", [])
    if questions:
        parts.append("面试练习\n" + "\n".join(
            f"{number}. {question.get('question', '') if isinstance(question, dict) else question}"
            for number, question in enumerate(questions, 1)
        ))
    if re.search(r"(?:招聘要求|JD|任职要求)[：:]", message, re.I):
        parts.append("已收到你提供的招聘要求。")
        if diagnosis.get("jd_matched"):
            parts.append("按这份招聘要求已有关键词证据：" + "、".join(diagnosis["jd_matched"]) + "。")
        if diagnosis.get("jd_missing"):
            parts.append("还需核对：" + "、".join(diagnosis["jd_missing"]) + "。可结合你真实做过的项目补充证据。")
    if not position:
        parts.append("你想了解哪个岗位？例如「我想投设备维修」，也可以填写目标岗位和地区。")
    return "\n\n".join(parts)


def enhance_answer(evidence, skill, on_delta):
    """Ask Qwen for coaching language using the existing fixed evidence vocabulary."""
    config = get_ai_runtime_config()
    if not config["api_key"] or config["provider"] != "openai_compatible":
        return ""
    data = evidence.get("read_diagnosis", {}).get("external", {})
    safe_data = {"task": skill["slug"] if skill["builtin"] else "custom",
                 "evidence": data, "role_evidence_found": bool(evidence.get("search_jobs", {}).get("items"))}
    if not re.fullmatch(
        r"https://(?:dashscope\.aliyuncs\.com|[a-z0-9-]+\.cn-beijing\.maas\.aliyuncs\.com)/compatible-mode/v1/chat/completions",
        config["api_url"],
    ):
        return ""
    answer = ""
    started_at = latest_publish = monotonic()
    try:
        with get_ai_session().post(
            config["api_url"], headers={"Authorization": f"Bearer {config['api_key']}"},
            json={"model": config["model"], "max_tokens": 300, "stream": True,
                     "messages": [
                         {"role": "system", "content": "你是职业院校就业教练。根据结构化标志提出一条具体的证据追问或行动建议。不能编造经历、来源和分数。"},
                         {"role": "user", "content": json.dumps(safe_data, ensure_ascii=False)},
                     ]},
            timeout=(5, 12), stream=True,
        ) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if monotonic() - started_at > 24 or len(answer) >= 600:
                    break
                if not line.startswith(b"data:"):
                    continue
                chunk = line[5:].strip()
                if chunk == b"[DONE]":
                    break
                choices = json.loads(chunk).get("choices") or []
                if choices:
                    answer = (answer + str(choices[0].get("delta", {}).get("content") or ""))[:600]
                if answer and monotonic() - latest_publish >= 0.65:
                    on_delta(answer)
                    latest_publish = monotonic()
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
        pass
    return answer.strip()


def persist_turn(turn_id, attempt, values):
    with SessionLocal() as db:
        conversation = None
        if values.get("status") == "complete":
            conversation = db.scalar(select(EmploymentConversation).join(
                EmploymentTurn, EmploymentTurn.conversation_id == EmploymentConversation.id,
            ).where(EmploymentTurn.id == turn_id).with_for_update())
            if not conversation:
                return False
        changed = db.execute(update(EmploymentTurn).where(
            EmploymentTurn.id == turn_id, EmploymentTurn.attempt == attempt, EmploymentTurn.status == "pending",
        ).values(updated_at=utc_now(), **values)).rowcount
        if changed and values.get("status") == "complete":
            turn = db.get(EmploymentTurn, turn_id)
            evidence = dict(turn.evidence)
            try:
                with db.begin_nested():
                    saved = save_checkpoint(db, turn, conversation, turn.context, evidence)
                if saved:
                    saved.pop("updated_at")
                    evidence["memory_checkpoint_saved"] = saved
                    turn.context = {**turn.context, "position": saved["position"], "checkpoint_bound_id": saved["id"]}
            except SQLAlchemyError:
                logger.exception("未能保存求职进度，消息编号 %s", turn_id)
            evidence.pop("memory_checkpoint_proposal", None)
            turn.evidence = evidence
        db.commit()
        return bool(changed)


def finish_reassessment(turn_id, attempt, context, user_id, org_id):
    revision_id = context["reassessment_id"]
    with SessionLocal() as db:
        revision = db.get(AnalysisRecord, revision_id)
        if (not revision or revision.user_id != user_id or revision.organization_id != org_id
                or revision.parent_record_id != context.get("record_id")):
            persist_turn(turn_id, attempt, {"status": "failed", "answer": "找不到这次复评的简历记录。"})
            return
        if revision.status == "failed":
            revision.status = "processing"
            db.commit()
    process_single_analysis(revision_id)
    with SessionLocal() as db:
        revision = db.get(AnalysisRecord, revision_id)
        report = loads(revision.sections_json, {}).get("_reassessment") if revision and revision.status == "success" else None
        error = revision.error_message if revision else ""
    if not report:
        persist_turn(turn_id, attempt, {"status": "failed", "answer": error or "复评未完成，请重试。"})
        return
    change = report["delta"]
    outcome = "持平" if not change else f"{'提高' if change > 0 else '下降'} {abs(change):.1f} 分"
    answer = (f"已按「{report['position'] or '通用简历评价'}」完成同口径复评。"
              f"原版 {report['before_score']:.1f} 分，修订版 {report['after_score']:.1f} 分，{outcome}。"
              "下方列出了原文改动及各维度对总分的影响。")
    strongest_gain = next((item for item in report["dimensions"] if item["contribution"] > 0), None)
    strongest_drop = next((item for item in report["dimensions"] if item["contribution"] < 0), None)
    if strongest_gain:
        answer += f"\n\n提升最多的是{strongest_gain['name']}，对总分贡献 +{strongest_gain['contribution']:.2f} 分。"
    if strongest_drop:
        answer += f"\n\n下降最多的是{strongest_drop['name']}，对总分影响 {strongest_drop['contribution']:.2f} 分。"
    persist_turn(turn_id, attempt, {
        "status": "complete", "answer": answer, "evidence": {"reassessment": report},
        "context": {**{key: context[key] for key in ("document", "documents", "web_enabled") if key in context},
                    "record_id": report["after_id"], "compare_record_id": report["before_id"], "position": report["position"]},
    })


async def run_turn(turn_id, attempt):
    with SessionLocal() as db:
        turn = db.get(EmploymentTurn, turn_id)
        if not turn or turn.attempt != attempt or turn.status != "pending":
            return
        conversation = db.get(EmploymentConversation, turn.conversation_id)
        user = db.get(User, conversation.user_id) if conversation else None
        if not user or user.status != "active" or user.organization_id != conversation.organization_id:
            return
        user_id, org_id = user.id, conversation.organization_id
        context, skill, message = dict(turn.context), turn.skill_snapshot, turn.user_text
        checkpoints_enabled = memory_enabled(db, user_id, org_id)
        linked_record = owned_record(db, user_id, org_id, context.get("record_id")) if skill["slug"] == "resume-review" else None
        linked_position = linked_record.target_position if linked_record else ""
        proposal = None if skill["slug"] == "reassessment" else memory_proposal(message)
        enabled = memory_enabled(db, user_id, org_id) if proposal is not None else None
        memories = recall_memory(db, user_id, org_id) if proposal is None and skill["slug"] != "reassessment" else {}
        if skill["slug"] == MODEL_SKILL["slug"]:
            earlier = db.scalars(select(EmploymentTurn).where(
                EmploymentTurn.conversation_id == conversation.id, EmploymentTurn.id < turn.id,
                EmploymentTurn.status == "complete", EmploymentTurn.skill_snapshot["slug"].as_string() == MODEL_SKILL["slug"],
            ).order_by(EmploymentTurn.id.desc()).limit(6)).all()
            current_position = context.get("position") or ""
            if current_position:
                earlier = [old for old in earlier if not old.context.get("position")
                           or position_key(old.context["position"]) == position_key(current_position)]
            history = [{"role": role, "content": safe_text(value)[:2500]} for old in reversed(earlier)
                       for role, value in (("user", old.user_text), ("assistant", old.answer))
                       if value and (role != "assistant" or not is_waiting_answer(value))]
            prior = next((old.evidence["read_diagnosis"] for old in earlier
                          if old.context.get("record_id") == context.get("record_id")
                          and (old.evidence.get("read_diagnosis") or {}).get("status") == "ok"), None)
            prior_review = tool_for_model("read_diagnosis", prior) if prior else None
            provided_urls = {url for old in earlier for url in sourced_urls(old.evidence)}
            for content in [message, *(old.user_text for old in earlier)]:
                provided_urls.update(match.rstrip("。！？；，,.)]") for match in re.findall(r"https://[^\s<>\u3000\u3002\uFF0C，。]+", content))
            custom = db.scalars(select(EmploymentSkill).where(EmploymentSkill.organization_id == org_id)
                                .order_by(EmploymentSkill.id).limit(100)).all()
            skills = [*BUILTIN_SKILLS, *(item.definition for item in custom if item.definition.get("enabled"))]
    if skill["slug"] == "reassessment":
        await anyio.to_thread.run_sync(finish_reassessment, turn_id, attempt, context, user_id, org_id)
        return
    if context.get("checkpoint_message") or context.get("checkpoint_resume_only"):
        saved = context.get("checkpoint_applied") or {}
        version = f"第 {saved['version_no']} 版简历" if saved.get("version_no") else "尚未关联有效简历"
        progress = saved.get("progress") or "还没有记录修改进度"
        answer = context.get("checkpoint_message") or f"接上「{saved['position']}」的求职进度。\n\n简历版本：{version}\n修改进度：{progress}"
        persist_turn(turn_id, attempt, {"status": "complete", "answer": answer,
                                      "evidence": {"memory_checkpoint_used": saved} if saved else {}})
        return
    if proposal is not None:
        proposal_evidence = {"memory_proposals": proposal} if isinstance(proposal, list) else {"memory_proposal": proposal}
        answer = (
            "请确认下面的求职记忆。" if proposal and enabled else
            "求职记忆已关闭，可以从设置中启用。" if not enabled else
            "请只提供简短的求职偏好或脱敏实践摘要。可以用「记住目标岗位：软件测试」这样的格式。"
        )
        persist_turn(turn_id, attempt, {"answer": answer, "status": "complete",
                                      "evidence": proposal_evidence if proposal and enabled else {}})
        return
    if skill["slug"] == MODEL_SKILL["slug"]:
        evidence = {}
        started = monotonic()
        activity = []

        def activity_step(name, payload):
            label = ACTIVITY_LABELS.get(name)
            if not label:
                return
            for step in activity:
                if step["status"] == "running":
                    step["status"] = "done"
                    step["label"] = ACTIVITY_LABELS[step["key"]][1]
            if payload is None:
                activity.append({"key": name, "status": "running", "label": label[0]})
            else:
                step = next((entry for entry in reversed(activity) if entry["key"] == name), None)
                if step:
                    successful = payload.get("status") == "ok"
                    step["status"] = "done" if successful else "limited"
                    step["label"] = label[1] if successful else (
                        "没有读到网页正文" if name == "read_public_page" else
                        "没有找到足够的公开资料" if name in WEB_TOOLS else
                        "这一步没有拿到完整结果"
                    )

        def visible(*, finished=False):
            steps = [{"label": "这一步未完成" if finished and step["status"] == "running" else step["label"],
                      "status": "limited" if finished and step["status"] == "running" else step["status"]}
                     for step in activity]
            return {**{key: tool_for_display(key, value) for key, value in evidence.items()
                       if key != "remember_revision_progress"},
                    "activity": {"steps": steps,
                                 "seconds": round(monotonic() - started) if finished else None}}

        async def progress(name, payload=None):
            if name not in ACTIVITY_LABELS:
                return
            activity_step(name, payload)
            if not await anyio.to_thread.run_sync(persist_turn, turn_id, attempt, {"evidence": visible()}):
                raise InterruptedError

        effective = dict(context)
        effective["provided_urls"] = provided_urls
        effective["recruitment_education"] = declared_education([
            message, *(item["content"] for item in reversed(history) if item["role"] == "user"),
        ])
        if checkpoints_enabled:
            effective["checkpoint_message_text"] = safe_text(message)
        for kind in ("position", "region"):
            if not effective.get(kind) and kind in memories:
                effective[kind] = memories[kind]["content"]
        server = make_mcp_server(user_id, org_id, effective, TOOL_NAMES, evidence=evidence, skills=skills)
        try:
            await progress("understand")
            answer = await run_model(server, history, message, effective, skills, evidence, progress, prior_review)
            activity_step("write_answer", None)
            activity_step("write_answer", {"status": "ok"})
            values = {"answer": answer, "status": "complete", "evidence": {
                **visible(finished=True), **{name: evidence[name] for name in EXPORT_TOOLS if name in evidence}}}
            memory_update = evidence.get("remember_revision_progress") or {}
            if memory_update.get("status") == "ok":
                values["evidence"]["memory_checkpoint_proposal"] = memory_update
            if context.get("checkpoint_applied"):
                values["evidence"]["memory_checkpoint_used"] = context["checkpoint_applied"]
        except InterruptedError:
            return
        except ModelUnavailable as exc:
            logger.warning("就业模型调用失败，消息编号 %s，原因=%r", turn_id, exc.__cause__ or exc)
            values = {"answer": str(exc), "status": "failed", "evidence": visible(finished=True)}
        except Exception:
            logger.exception("就业模型工具调用失败，消息编号 %s", turn_id)
            values = {"answer": "这次没有完成，请重试。", "status": "failed", "evidence": visible(finished=True)}
        await anyio.to_thread.run_sync(persist_turn, turn_id, attempt, values)
        return
    original_position = public_label(context.get("position"))
    context["position"] = infer_position(message) or original_position
    if context["position"] != original_position:
        context.pop("jd", None)
    context["region"] = public_label(context.get("region"), 30)
    jd = re.search(r"(?:招聘要求|JD|任职要求)[：:]\s*(.{4,1600})", message, re.I | re.S)
    if jd:
        context["jd"] = jd[1]
    effective = dict(context)
    if not effective.get("position") and linked_position:
        effective["position"] = linked_position
    recalled = []
    for kind in ("position", "region"):
        if not effective.get(kind) and kind in memories:
            effective[kind] = memories[kind]["content"]
            recalled.append(memories[kind])
    try:
        evidence = await gather_evidence(user_id, org_id, effective, skill)
        coaching = None
        if skill["slug"] == "resume-review" and evidence.get("read_diagnosis", {}).get("status") == "ok":
            diagnosis = evidence["read_diagnosis"]
            facts = context.get("coaching_facts") or []
            changes = []
            if context.get("coaching_active") or re.match(r"^\s*我(?:用|负责|独立|完成|做过|参与)", message):
                facts, changes = update_coaching_facts(message, facts)
            context["coaching_facts"] = facts
            context["coaching_active"] = True
            inputs = diagnosis.get("review_inputs") or {}
            target = effective.get("position") or diagnosis["position"] or ""
            review = review_resume(target, inputs.get("sections") or {}, jd=effective.get("jd") or inputs.get("jd") or "",
                                   jobs=evidence.get("search_jobs", {}).get("items", ()),
                                   web=evidence.get("search_public_jobs", {}).get("items", ()), facts=facts,
                                   jd_source=None if effective.get("jd") else inputs.get("source"))
            diagnosis["role_review"] = review
            coaching = {"facts": facts, "changes": changes, "review": review}
        answer = local_answer(evidence, effective, message, coaching)
        if skill["slug"] == "job-search" and "stage" in memories:
            stage = memories["stage"]
            answer += f"\n\n若仍在准备{stage['content']}，优先核对该公告的招聘对象和申请时间。"
            recalled.append(stage)
        if coaching is not None and not coaching["facts"] and "experience" in memories:
            experience = memories["experience"]
            answer += f"\n\n你曾保存这条自述实践摘要「{experience['content']}」。如果和本次岗位有关，可以先补本人完成的任务和留下的记录。"
            recalled.append(experience)
        guidance = memories.get("guidance")
        if guidance and re.search(r"先给|直接|简洁|少写", guidance["content"]) and "\n\n建议表述\n" in answer:
            relevant = re.search(r"建议表述\n「[^」]+」", answer)
            if relevant:
                answer = relevant[0] + "\n\n" + answer.replace("\n\n" + relevant[0], "", 1)
                recalled.append(guidance)
        visible_evidence = {tool: {key: value for key, value in result.items() if key not in {"external", "review_inputs"}}
                            for tool, result in evidence.items()}
        if recalled:
            visible_evidence["memory_used"] = [
                {key: entry[key] for key in ("id", "kind", "content")} for entry in recalled
            ]
        if not await anyio.to_thread.run_sync(persist_turn, turn_id, attempt,
                                              {"answer": answer, "evidence": visible_evidence, "context": context}):
            return

        def publish_delta(text):
            if not persist_turn(turn_id, attempt, {"answer": answer + "\n\n下一步建议\n" + text}):
                raise InterruptedError("Employment turn was removed")

        extra = ""
        if coaching is None and skill["slug"] != "job-search":
            extra = await anyio.to_thread.run_sync(partial(enhance_answer, evidence, skill, publish_delta))
        if extra:
            answer += "\n\n下一步建议\n" + extra
        if skill.get("instructions"):
            answer += "\n\n技能指导要点\n" + skill["instructions"]
        values = {"answer": answer, "evidence": visible_evidence, "context": context, "status": "complete"}
    except InterruptedError:
        return
    except Exception:
        logger.exception("就业会话工具调用失败，消息编号 %s", turn_id)
        values = {"answer": "这次没有完成，请重试。", "status": "failed"}
    await anyio.to_thread.run_sync(persist_turn, turn_id, attempt, values)
