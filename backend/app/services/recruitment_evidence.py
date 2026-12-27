"""Verify public recruitment leads against the posting itself."""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta, timezone
from urllib.parse import urlsplit

from app.services.employment_web import fetch_public_page

DEGREES = ("初中", "高中", "中专", "大专", "本科", "硕士", "博士")
ALIASES = {"高职": "大专", "专科": "大专", "大学专科": "大专", "大学本科": "本科",
           "研究生": "硕士", "职高": "中专", "职专": "中专", "技校": "中专"}
LEVEL = r"大学专科|大学本科|大专|专科|高职|本科|硕士|博士|研究生|中专|职高|高中|初中"
DECLARED_EDUCATION = re.compile(
    rf"(?:我(?:的学历)?(?:是|为|只有|读的是)|(?:我的|求职者)学历\s*[:：])\s*({LEVEL})"
    rf"|(?:^|[，,。；;\s])({LEVEL})(?:毕业|应届|在读|学历)",
)
EDUCATION = re.compile(
    rf"(?:学历(?:要求|专业)?|文化程度)\s*[:：]?\s*((?:全日制)?(?:{LEVEL}|不限)(?:学历)?(?:及以上|或以上|及以下|或以下|以上|以下)?)"
    rf"|((?:全日制)?(?:{LEVEL})(?:及以上|或以上|以上)(?:学历)?|学历不限)"
)
FORMAL_EDUCATION = re.compile(rf"学历要求\s*[:：]?\s*(?:全日制)?(?:{LEVEL}|不限)(?:学历)?(?:及以上|以上)?")
ELIGIBLE_EDUCATION = re.compile(r"学历(?:门槛|要求)[^。；\n]{0,65}(?:均可|均接受|可投递)")
PLATFORM_PATHS = {
    "zhipin.com": r"^/job_detail/[^/]+\.html$",
    "liepin.com": r"^/job/[^/]+\.shtml$",
    "51job.com": r"^/[^/]+/\d+\.html$",
    "zhaopin.com": r"^/(?:jobdetail|jobs)/[^/]+\.htm[l]?$",
    "shixiseng.com": r"^/intern/[^/]+$",
    "chinahzrc.com": r"^/job\d+\.shtml$",
}
CHINA_TIME = timezone(timedelta(hours=8))
DATE_VALUE = r"20\d{2}[年./-]\s*\d{1,2}[月./-]\s*\d{1,2}(?:日)?"
TIME_VALUE = rf"{DATE_VALUE}(?:(?:[T ]*\d{{1,2}}(?:[:：]\d{{2}}(?::\d{{2}})?|时(?:\d{{1,2}}分?)?))(?:Z|[+-]\d{{2}}:\d{{2}})?)?"
PUBLISHED = re.compile(
    rf"(?:发布日期|发布时间|发布于|公告日期|信息发布时间|招聘发布时间)\s*[:：]?\s*({DATE_VALUE})"
    rf"|({DATE_VALUE})\s*发布于"
)
DEADLINE = re.compile(
    rf"(?:报名(?:截止(?:日期|时间)?|截至|截止至)|截止(?:日期|时间)|投递截止(?:日期|时间)?)"
    rf"\s*[:：]?\s*(?:为|至|到)?\s*({TIME_VALUE})"
)
APPLICATION_WINDOW = re.compile(rf"报名(?:时间|期间)\s*[:：]?\s*(?:自|从)?\s*({TIME_VALUE})\s*(?:至|到|—|~|～)\s*({TIME_VALUE})")
ACTIVE = re.compile(r"(?:职位|岗位|招聘|报名)状态\s*[:：]\s*(?:招聘中|在招|报名中|接受报名)|该(?:岗位|职位)正在招聘")
CLOSED = re.compile(r"职位已下线|职位已过期|该(?:岗位|职位)(?:已关闭|已招满|停止招聘)|本次招聘已结束|报名已截止|停止招聘")
ACCESS_CHALLENGE = re.compile(r"访问异常|安全验证|人机验证|访问过于频繁|请完成验证|访问被拒绝|请登录后查看|登录后查看职位")


def recruitment_window(now=None):
    today = (now or datetime.now(CHINA_TIME)).astimezone(CHINA_TIME).date()
    return today - timedelta(days=29), today


def recruitment_date(raw):
    match = re.fullmatch(r"(20\d{2})[年./-]\s*(\d{1,2})[月./-]\s*(\d{1,2})日?(.*)", raw.strip())
    if not match:
        return None
    year, month, day, suffix = match.groups()
    suffix = suffix.strip().lstrip("T").replace("：", ":")
    try:
        day_value = datetime(int(year), int(month), int(day), tzinfo=CHINA_TIME)
        if not suffix:
            return day_value, False
        if clock := re.fullmatch(r"(\d{1,2})时(?:(\d{1,2})分?)?", suffix):
            suffix = f"{int(clock[1]):02}:{int(clock[2] or 0):02}"
        if re.match(r"^\d:", suffix):
            suffix = "0" + suffix
        parsed = datetime.fromisoformat(day_value.date().isoformat() + "T" + suffix.replace("Z", "+00:00"))
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=CHINA_TIME)).astimezone(CHINA_TIME), True
    except ValueError:
        return None


def posting_dates(page, position):
    text = page["text"]
    posting = page.get("posting") or {}
    if position not in posting.get("title", ""):
        posting = {}
    explicit_dates = [before or after for before, after in PUBLISHED.findall(text)]
    published = {value[0].date() for raw in [*explicit_dates, *(page.get("published_at") or []),
                                            posting.get("datePosted", "")] if (value := recruitment_date(raw))}
    deadline_values = {value for raw in [*DEADLINE.findall(text), *(end for _, end in APPLICATION_WINDOW.findall(text)),
                                         posting.get("validThrough", "")] if (value := recruitment_date(raw))}
    publication = next(iter(published)) if len(published) == 1 else None
    # A conflict between different dates means the original does not give a single usable deadline.
    deadline_days = {entry[0].date() for entry in deadline_values}
    precise = {entry for entry in deadline_values if entry[1]}
    deadline = (next(iter(precise or deadline_values))
                if len(deadline_days) == 1 and len(precise) <= 1 else None)
    return publication, deadline


def education_level(value):
    value = str(value or "").strip()
    return ALIASES.get(value, value) if value in DEGREES or value in ALIASES else ""


def declared_education(messages):
    for text in messages:
        match = DECLARED_EDUCATION.search(text)
        if match:
            return education_level(match[1] or match[2])
    return ""


def source_kind(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    for domain, path in PLATFORM_PATHS.items():
        if host == domain or host.endswith("." + domain):
            return "招聘平台岗位详情" if re.fullmatch(path, parsed.path) else "招聘聚合页"
    if host.endswith((".gov.cn", ".edu.cn")):
        return "政府或学校官网"
    return "公开网页"


def verify_posting(item, position, education, *, region="", now=None):
    kind = source_kind(item["url"])
    result = {**item, "source_kind": kind, "verification": "unverified", "type": "待核验招聘线索",
              "recruitment_status": "pending", "published_at": None, "application_deadline": None,
              "freshness": "unknown", "education_quote": None}
    if kind == "招聘聚合页":
        return {**result, "page_status": "listing"}
    page = fetch_public_page(item["url"])
    if page.get("status") != "ok" or ACCESS_CHALLENGE.search(page.get("title", "")):
        return {**result, "page_status": "unavailable"}
    text = re.split(r"\n\s*(?:相似职位|相关推荐|其他职位|猜你喜欢)\s*(?:\n|$)", page["text"], maxsplit=1)[0]
    if kind == "公开网页" and page.get("job_posting"):
        kind = "独立岗位详情"
    if kind not in {"招聘平台岗位详情", "政府或学校官网", "独立岗位详情"}:
        return {**result, "page_status": "non_posting"}
    result.update(page_status="original", source_kind=kind)
    if CLOSED.search(text):
        return {**result, "verification": "closed", "recruitment_status": "closed"}
    if ACCESS_CHALLENGE.search(text) and position not in text:
        return {**result, "page_status": "unavailable"}
    now = (now or datetime.now(CHINA_TIME)).astimezone(CHINA_TIME)
    since, today = recruitment_window(now)
    role_name = re.sub(r"\s+", "", position)
    # For standalone detail pages, a short suffix variation can still identify
    # the same job family. Announcement pages require a named role in their text.
    core = re.sub(r"(?:专员|实习生|助理|工程师|技术员|员|岗)$", "", role_name)
    direct = kind in {"招聘平台岗位详情", "独立岗位详情"} or bool(re.search(
        r"/(?:position_details/|detail/job(?:/|$)|job/detail(?:\.html)?$)", urlsplit(item["url"]).path,
    ))
    role_title = page.get("title", "").replace(" ", "")
    same_detail = direct and (role_name in role_title or (len(core) >= 4 and core in role_title))
    published, deadline = posting_dates({**page, "text": text}, core if same_detail else role_name)
    result["published_at"] = published.isoformat() if published else None
    result["freshness"] = "recent" if published and since <= published <= today else "older" if published and published < since else "unknown"
    if deadline:
        ending, timed = deadline
        result["application_deadline"] = ending.isoformat(timespec="minutes") if timed else ending.date().isoformat()
        if (ending if timed else datetime.combine(ending.date(), time.max, CHINA_TIME)) < now:
            return {**result, "verification": "closed", "recruitment_status": "closed"}
    # An announcement or detail can name several roles. Only use education text
    # when the requested role occurs on the same line or directly above the block.
    lines = text.splitlines()
    role_hits = [index for index, line in enumerate(lines) if role_name in re.sub(r"\s+", "", line)]
    if not role_hits and not same_detail:
        return {**result, "page_status": "non_posting"}
    # A detail page's named education field takes precedence over prose. If
    # the named field says 本科, a lower degree mentioned later cannot override it.
    formal = set(FORMAL_EDUCATION.findall(text)) if direct and (same_detail or role_hits) else set()
    if education and any(
        (degree := re.search(LEVEL, value)) and DEGREES.index(education) < DEGREES.index(education_level(degree.group()))
        for value in formal
    ):
        return {**result, "verification": "education_mismatch"}
    scoped_lines = {lines[index].strip() for index in role_hits if EDUCATION.search(lines[index])}
    if not scoped_lines:
        scoped_lines = {line.strip() for index in role_hits for line in lines[index + 1:index + 4]
                        if EDUCATION.search(line)}
    if len(formal) == 1:
        scoped_lines = formal
    elif same_detail and not scoped_lines and not formal:
        scoped_lines = {line for line in lines if EDUCATION.search(line)}
    candidates = {(match.group(), re.split(r"[，。；,;]", line[match.end():], maxsplit=1)[0])
                  for line in scoped_lines for match in EDUCATION.finditer(line)}
    quote = ""
    if len(candidates) == 1:
        value, condition = next(iter(candidates))
        if not re.search(r"以下|放宽|优先|或", value.replace("或以上", "") + condition):
            quote = value
    explicit_choices = set(ELIGIBLE_EDUCATION.findall(text)) if same_detail and not candidates else set()
    if not quote and education and len(explicit_choices) == 1:
        wording = next(iter(explicit_choices))
        if education in {education_level(value) for value in re.findall(LEVEL, wording)}:
            quote = wording
    if not quote:
        return result
    threshold = re.search(LEVEL, quote) if not explicit_choices else None
    minimum = education_level(threshold.group()) if threshold else ""
    if education and minimum and DEGREES.index(education) < DEGREES.index(minimum):
        return {**result, "verification": "education_mismatch"}
    starts_later = any(parsed[0] > now for start, _ in APPLICATION_WINDOW.findall(text) if (parsed := recruitment_date(start)))
    open_evidence = bool(deadline or ACTIVE.search(text))
    if (result["freshness"] == "recent" and open_evidence and not starts_later
            and (not region or region in text)):
        # A dated article or a clickable link alone does not prove that applications are open.
        result["recruitment_status"] = "open"
    if result["freshness"] == "older" and open_evidence:
        result["older_reference"] = True
    if not education or not (minimum or "不限" in quote or explicit_choices):
        return {**result, "source_kind": kind, "education_quote": quote, "verification": "education_found"}
    return {**result, "source_kind": kind, "education_quote": quote, "verification": "education_match",
            "type": "已核对学历", "snippet": quote[:240]}


def source_priority(item):
    kind = source_kind(item["url"])
    if kind == "政府或学校官网":
        return 0
    host = urlsplit(item["url"]).hostname or ""
    if kind == "招聘平台岗位详情" and (host == "zhipin.com" or host.endswith(".zhipin.com")):
        return 1
    return {"招聘平台岗位详情": 3, "公开网页": 2, "招聘聚合页": 4}[kind]


def verify_recruitment(items, position, education, *, region="", now=None):
    candidates = {item["url"]: item for item in items if source_kind(item["url"]) != "招聘聚合页"}
    ranked = sorted(candidates.values(), key=source_priority)
    with ThreadPoolExecutor(max_workers=8) as workers:
        checked = list(workers.map(
            lambda item: verify_posting(item, position, education, region=region, now=now), ranked[:8],
        ))
    eligible = [item for item in checked if item["page_status"] == "original"
                and item["verification"] not in {"closed", "education_mismatch"}
                and (item["freshness"] != "older" or item.get("older_reference"))]
    eligible.sort(key=lambda item: (item["recruitment_status"] != "open", item["freshness"] != "recent",
                                    item["verification"] == "unverified", source_priority(item)))
    return {"status": "ok" if any(item["recruitment_status"] == "open" for item in eligible)
            else "unverified" if eligible else "empty",
            "items": eligible[:6], "candidate_education": education,
            "unavailable_count": sum(item["page_status"] == "unavailable" for item in checked),
            "closed_count": sum(item["verification"] == "closed" for item in checked),
            "education_mismatch_count": sum(item["verification"] == "education_mismatch" for item in checked)}
