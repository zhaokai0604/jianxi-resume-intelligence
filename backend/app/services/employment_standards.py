"""Local evidence guidance grounded in attributed public task references."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

FORMAT_SOURCE = {
    "title": "哈佛职业服务中心简历指南",
    "url": "https://careerservices.fas.harvard.edu/resources/hes-create-impactful-resumes-and-cover-letters/",
    "type": "简历写作参考",
}
TASK_STRUCTURE = {
    "title": "人社部国家职业标准编制技术规程",
    "url": "https://www.mohrss.gov.cn/xxgk2020/fdzdgknr/jcgk/zqyj/202307/W020230728592017194369.pdf",
    "type": "任务与技能结构参考",
}


@dataclass(frozen=True)
class Criterion:
    key: str
    label: str
    terms: tuple[str, ...]
    question: str
    suggestion: str


STANDARDS = (
    (
        "software-testing", ("软件测试", "功能测试", "接口测试", "测试工程师", "测试助理", "qa tester"),
        {"title": "O*NET 15-1253.00 软件质量保证与测试", "type": "美国职业任务参考",
         "url": "https://www.onetonline.org/link/details/15-1253.00"},
        (
            Criterion("test-execution", "设计和执行测试", ("测试用例", "功能测试", "系统测试", "接口测试", "Postman", "测试了"),
                      "在课程实训、项目或实习里，你测试了哪些模块？本人是否编写用例？用了什么工具？",
                      "在项目条目里写明本人测试的模块、采用的方法及覆盖范围。有记录时再补实际用例数。"),
            Criterion("defect-followup", "记录缺陷与复测", ("缺陷", "复测", "回归测试", "bug", "问题单"),
                      "你是否记录过缺陷和复现条件，向谁反馈，修复后有没有做过回归复测？",
                      "将缺陷复现、反馈对象与复测结果写在同一段经历里。只保留本人实际参与的环节。"),
        ),
    ),
    (
        "equipment-maintenance", ("设备运维", "设备维护", "设备维修", "设备检修", "设备点检", "机器人运维", "工业机器人"),
        {"title": "人社部工业机器人系统运维员国家职业技能标准（2020 年版）", "type": "相关工种任务参考",
         "url": "https://chinajob.mohrss.gov.cn/upload/resources/jnbzpdf/4ccc6a76ab912072690801.pdf"},
        (
            Criterion("inspection", "设备点检与状态记录", ("点检", "巡检", "状态监测", "量具", "万用表", "检测"),
                      "实训或实习中点检过哪种设备？你本人检查了哪些部件、用了什么量具，是否填写过点检表？",
                      "写出设备、本人点检项目和工具。实际有点检表或交接记录时，可以说明已归档。"),
            Criterion("fault-maintenance", "故障排查与维护验收", ("故障", "排查", "维修", "保养", "验收", "试运行"),
                      "你处理过什么故障或保养任务？本人负责哪一步，如何确认设备恢复或完成交接？",
                      "补故障现象、本人排查步骤及复测或试运行结果。协助完成时保留协助范围。"),
        ),
    ),
    (
        "ecommerce-operations", ("电商运营", "电商助理", "电子商务运营", "互联网营销", "店铺运营", "直播运营", "网店运营"),
        {"title": "人社部等三部门颁布的互联网营销师国家职业技能标准", "type": "相关工种任务参考",
         "url": "https://chinajob.mohrss.gov.cn/h5/c/2021-11-26/332466.shtml"},
        (
            Criterion("product-content", "选品、商品或内容运营", ("选品", "商品上架", "商品详情", "内容策划", "短视频", "直播", "上架"),
                      "在店铺或课程项目中负责过选品、商品上架、内容制作中的哪一步？留下了什么产出？",
                      "写清商品或渠道、本人负责的环节及产出，例如商品页、素材或选品记录。"),
            Criterion("operations-review", "平台数据与运营复盘", ("运营数据", "数据复盘", "转化率", "点击率", "活动复盘", "订单", "运营报表"),
                      "你是否看过订单、流量或转化数据？查的是哪个时段，依据数据做了什么调整？",
                      "补数据来源、统计周期和本人做过的调整。没有可核对记录时，可以写清方法和产出。"),
        ),
    ),
)

_PRACTICE = Criterion("practice", "实习、实训或项目经历", (),
                      "有没有与目标岗相关的课程实训、项目或实习？你本人负责了哪一步，用过什么工具？",
                      "选一项真实经历写明场景、个人任务、方法和交付物。没有实习时可用课程实训或项目。")
_COLLABORATION = Criterion("collaboration", "沟通、协作与交接", ("交接", "反馈", "复核", "协作", "核对", "沟通"),
                           "有和同学、同事或老师核对问题、反馈进度或交接记录的经历吗？最后如何确认？",
                           "将笼统的「沟通能力强」换成一次真实的反馈、核对或交接行动及结果。")
_CERTIFICATE = Criterion("certificate", "技能证书与学习记录", ("证书", "技能等级", "资格证", "认证", "结业"),
                         "如果已经取得与岗位相关的技能证书，证书全称、等级和发证时间是什么？",
                         "仅列实际取得的证书，补全名称、等级和发证信息。没有相关证书可继续用真实项目证明技能。")
_PRACTICE_SECTIONS = ("internship", "projects", "campus")
_OTHER_SECTIONS = ("skills", "awards")
_ACTION = re.compile(r"编写|测试了|使用|执行|记录|复测|排查|测量|维护|提交|反馈|核对|上架|分析|整理|策划|制作|完成|监测")
_ARTIFACT = re.compile(r"点检表|用例|缺陷单|问题单|报告|复测|验收|交接记录|数据表|台账|清单|记录|作品|商品页|发证")
_NEGATED = re.compile(r"暂无|尚无|无相关证书|没有|没做|未参与|未记录|未完成|未取得|未考取|未获|未提供|不了解|从未|计划|拟取得|学习中|准备报考")
_PRIVATE = re.compile(r"@|(?:1[3-9]\d)[\s-]?\d{4}[\s-]?\d{4}|身份证|电话[：:]|姓名[：:]|邮箱[：:]|https?://")
_ELIGIBILITY = re.compile(r"学历|大专|本科|硕士|工作经验|\d+年经验|持证|资格证|证书")
LEVELS = ("待补充", "仅提及", "有具体行动", "有成果记录线索")


def _clip(value):
    return " ".join(str(value or "").split())[:200]


def _safe_url(value):
    try:
        parsed = urlsplit(str(value or ""))
        return str(value) if parsed.scheme in {"https", "http"} and parsed.hostname and not parsed.username else ""
    except ValueError:
        return ""


def _lines(sections, keys):
    return [line for key in keys for v in (sections.get(key) or [])[:40]
            if isinstance(v, str) and (line := _clip(v)) and not _PRIVATE.search(line) and not _NEGATED.search(line)]


def _rank(criterion, line, practical):
    if criterion.key == "certificate":
        return 1 if any(term in line for term in criterion.terms) else 0
    if criterion.terms and not any(term.casefold() in line.casefold() for term in criterion.terms):
        return 0
    if not practical or not _ACTION.search(line) or re.search(r"^(熟悉|了解|接触|掌握)", line):
        return 1
    return 3 if _ARTIFACT.search(line) else 2


def _evaluate(criterion, source, practice, other, self_reported):
    if criterion.key == "certificate":
        practice = []
    best = max(((rank, line) for lines, practical in ((practice, True), (other, False))
                for line in lines if (rank := _rank(criterion, line, practical)) > 0), default=(0, ""), key=lambda pair: pair[0])
    supplement = next((line for line in self_reported if _rank(criterion, line, True)), "")
    return {
        "key": criterion.key, "requirement": criterion.label, "level": LEVELS[best[0]], "excerpt": best[1],
        "student_report": supplement, "source": source, "question": criterion.question, "suggestion": criterion.suggestion,
    }


def _job_requirements(jd, jobs, web, jd_source=None):
    if jd:
        entries = re.split(r"[，,。；;\n、]", jd)
        source = {**jd_source, "url": _safe_url(jd_source.get("url"))} if jd_source else {
            "title": "本次使用的岗位要求", "type": "岗位要求原文", "url": "",
        }
    else:
        entry = next((item for item in jobs if item.get("requirements") or item.get("responsibilities")), None)
        if not entry:
            entry = next((item for item in web if item.get("type") == "公开招聘线索" and item.get("snippet")), None)
        if not entry:
            return []
        values = entry.get("requirements") or entry.get("snippet") or []
        entries = values if isinstance(values, list) else re.split(r"[，,。；;\n、]", values)
        entries = [*entries, *(entry.get("responsibilities") or [])]
        source = {"title": entry.get("title", "岗位资料"), "type": entry.get("type", "岗位资料"),
                  "url": _safe_url(entry.get("url"))}
    clean = list(dict.fromkeys(_clip(value) for value in entries))
    clean = [value for value in clean if 2 <= len(value) <= 120 and not _PRIVATE.search(value)]
    result = []
    for index, value in enumerate(clean[:2]):
        term = re.sub(r"^(熟练掌握|具备|掌握|熟悉|了解|负责|能力要求[:：])", "", value).strip()
        eligibility = bool(_ELIGIBILITY.search(value))
        result.append((Criterion(
            f"job-{'eligibility' if eligibility else 'requirement'}-{index}", value, (term or value,),
            "请按招聘原文核对学历、工作年限或实际持有的证书信息。" if eligibility else
            f"你在实训、项目或实习中有与「{value}」对应的任务或作品吗？",
            "只填写确实达到的条件，实训经历和职业证书按实际情况分别说明。" if eligibility else
            "有事实支撑时，在对应经历里补本人动作和成果。学历、经验和证书条件按原招聘要求核对。",
        ), source))
    return result


def review_resume(position, sections, *, jd="", jobs=(), web=(), facts=(), jd_source=None):
    match = next((item for item in STANDARDS if any(alias in position.casefold() for alias in item[1])), None)
    practice, other = _lines(sections, _PRACTICE_SECTIONS), _lines(sections, _OTHER_SECTIONS)
    reported = [_clip(fact) for fact in facts if not _PRIVATE.search(fact)]
    requirements = _job_requirements(jd, jobs, web, jd_source)
    entries = [(criterion, match[2]) for criterion in match[3]] if match else []
    entries += requirements
    if not match:
        entries.append((_PRACTICE, TASK_STRUCTURE))
    entries += [(_COLLABORATION, FORMAT_SOURCE), (_CERTIFICATE, FORMAT_SOURCE)]
    return {
        "profile": match[0] if match else "general",
        "scope": "相关职业任务参考，招聘门槛以实际公告为准" if match else
                 "结合已有岗位要求核对" if requirements else "暂无对应职业任务标准，按通用证据方法检查",
        "rows": [_evaluate(criterion, source, practice, other, reported) for criterion, source in entries],
    }
