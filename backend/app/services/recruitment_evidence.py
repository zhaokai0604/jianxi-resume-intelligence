"""Verify public recruitment leads against the posting itself."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
import re
from urllib.parse import urlsplit

from app.services.employment_web import fetch_public_page

DEGREES = ("初中", "高中", "中专", "大专", "本科", "硕士", "博士")
ALIASES = {"高职": "大专", "专科": "大专", "大学专科": "大专", "大学本科": "本科",
           "研究生": "硕士", "职高": "中专", "职专": "中专", "技校": "中专"}
LEVEL = r"大学专科|大学本科|大专|专科|高职|本科|硕士|博士|研究生|中专|职高|高中|初中"
EDUCATION = re.compile(
    rf"(?:学历(?:要求|专业)?|文化程度)\s*[:：]?\s*((?:全日制)?(?:{LEVEL}|不限)(?:学历)?(?:及以上|或以上|及以下|或以下|以上|以下)?)"
    rf"|((?:全日制)?(?:{LEVEL})(?:及以上|或以上|以上)(?:学历)?|学历不限)"
)
PLATFORM_PATHS = {
    "zhipin.com": r"^/job_detail/[^/]+\.html$",
    "liepin.com": r"^/job/[^/]+\.shtml$",
    "51job.com": r"^/[^/]+/\d+\.html$",
    "zhaopin.com": r"^/jobdetail/[^/]+\.htm[l]?$",
}
DEADLINE = re.compile(r"(?:报名截止(?:日期|时间)?|报名截至)\s*[:：]?\s*(20\d{2})[年./-](\d{1,2})[月./-](\d{1,2})日?")


def education_level(value):
    value = str(value or "").strip()
    return ALIASES.get(value, value) if value in DEGREES or value in ALIASES else ""


def source_kind(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    for domain, path in PLATFORM_PATHS.items():
        if host == domain or host.endswith("." + domain):
            return "招聘平台岗位详情" if re.fullmatch(path, parsed.path) else "招聘聚合页"
    if host.endswith((".gov.cn", ".edu.cn")):
        return "政府或学校官网"
    return "公开网页"


def verify_posting(item, position, education):
    kind = source_kind(item["url"])
    page = fetch_public_page(item["url"])
    result = {**item, "source_kind": kind, "verification": "unverified", "type": "待核验招聘线索"}
    if page.get("status") != "ok":
        return result
    text = page["text"]
    if re.search(r"停止招聘|已下线|该职位已关闭|该岗位已招满|本次招聘已结束|报名已截止", text):
        return {**result, "verification": "closed"}
    deadlines = set()
    for values in DEADLINE.findall(text):
        try:
            deadlines.add(date(*map(int, values)))
        except ValueError:
            continue
    if len(deadlines) == 1 and next(iter(deadlines)) < date.today():
        return {**result, "verification": "closed"}
    if kind == "公开网页" and page.get("job_posting"):
        kind = "独立岗位详情"
    if kind not in {"招聘平台岗位详情", "政府或学校官网", "独立岗位详情"}:
        return result
    # An announcement or detail can name several roles. Only use education text
    # when the requested role occurs on the same line or directly above the block.
    lines = text.splitlines()
    role_hits = [index for index, line in enumerate(lines) if position in line]
    if not role_hits:
        return result
    scoped_lines = {lines[index].strip() for index in role_hits if EDUCATION.search(lines[index])}
    if not scoped_lines:
        scoped_lines = {line.strip() for index in role_hits for line in lines[index + 1:index + 4]
                        if EDUCATION.search(line)}
    candidates = [(line, match) for line in scoped_lines for match in EDUCATION.finditer(line)]
    if len(candidates) != 1:
        return result
    line, match = candidates[0]
    quote = match.group()
    condition = re.split(r"[，。；,;]", line[match.end():], maxsplit=1)[0]
    if re.search(r"以下|放宽|优先|或", quote.replace("或以上", "") + condition):
        return result
    threshold = re.search(LEVEL, quote)
    minimum = education_level(threshold.group()) if threshold else ""
    if education and minimum and DEGREES.index(education) < DEGREES.index(minimum):
        return {**result, "verification": "education_mismatch"}
    if not education or not (minimum or "不限" in quote):
        return {**result, "source_kind": kind, "education_quote": quote, "verification": "education_found"}
    return {**result, "source_kind": kind, "education_quote": quote, "verification": "education_match",
            "type": "已核对学历", "snippet": line[:240]}


def verify_recruitment(items, position, education):
    ranked = sorted(items, key=lambda item: {"政府或学校官网": 0, "招聘平台岗位详情": 1,
                                            "公开网页": 2, "招聘聚合页": 3}[source_kind(item["url"])])
    with ThreadPoolExecutor(max_workers=6) as workers:
        checked = list(workers.map(lambda item: verify_posting(item, position, education), ranked[:6]))
    verified = [item for item in checked if item["verification"] in {"education_match", "education_found"}]
    leads = [item for item in checked if item["verification"] == "unverified"]
    return {"status": "ok" if verified else "unverified" if leads else "empty",
            "items": [*verified, *leads][:6], "candidate_education": education}
