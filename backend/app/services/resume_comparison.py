"""Build a short diagnostic comparison from the resume's existing evidence."""

from __future__ import annotations

import re


_PRACTICE = {"internship", "projects", "campus", "others"}
_LABEL = re.compile(
    r"^(?:个人简历|基本信息|求职意向|教育(?:背景|经历)|工作经历|实习(?:经历|实践)|项目(?:经历|负责人|成员)|"
    r"校园(?:经历|实践)|专业技能|技能(?:特长|证书)|荣誉奖项|自我评价|项目职责|主要工作|工作内容|技术栈)\s*[：:]?$"
)
_LINK = re.compile(r"https?://|www\.|(?:github|gitee)\.com|\b[a-z0-9][\w.-]+\.(?:com|cn|org|net|io)/\S+|^(?:链接|作品集|个人主页)(?:\s|[：:])", re.I)
_LABEL_ROLE = re.compile(r"^(?:项目|产品|技术|团队|开发|测试|实训)?(?:负责人|组长|成员|经理|助理|实习生)\s*[：:]?$")
_SHORT_DUTY = re.compile(r"^(?:本人|我)?(?:负责|参与|协助|承担|完成|执行|从事|主导|配合)(?:了)?\s*(\S.+)$")
_MEASURED = re.compile(r"\d[\d,.，]*\s*(?:%|％|项|个|条|份|次|台|人|小时|分钟|天|元)")
_OUTCOME = re.compile(r"交付|输出|形成|归档|提交|上线|通过验收|复测|回归|反馈给|留存|登记|报表|记录")
_SPECIFIC = re.compile(r"使用|通过|采用|基于|借助|按.+要求|用(?:Python|Java|SQL|PLC|Excel)", re.I)
_FRAGMENT = re.compile(r"[、，,；;:：（(]$|^(?:以及|以便|其中|共计|从而|并且|分别|和|与)\S")
_MAVEN = re.compile(
    r"^Maven\s*([\d,，]+)\s*项测试\s*[（(]\s*([\d,，]+)\s*通过\s*[、，,]\s*([\d,，]+)\s*跳过\s*[）)]"
    r"\s*[,，；;]\s*JaCoCo\s*指令覆盖率\s*(\d+(?:\.\d+)?[%％])[。.]?$", re.I
)
_EMPTY_DUTY = re.compile(r"^(?:相关|多个|很多|若干|部分|一些)?(?:工作|项目|任务|活动|事务|日常工作|相关工作|项目开发|核心模块开发)(?:工作)?$")
_STACK_COLLISION = re.compile(
    r"^Python\s*服务[：:]\s*(.+?)\s+(项目负责人)\s*[·•|｜]\s*(.+)$", re.I
)

# The source line determines the topic. The target can narrow a question, but
# can never turn a job requirement into a fact about the candidate.
_TOPICS = (
    (r"数据清洗|统计分析|数据分析", r"数据分析|统计|数仓|数据治理|数据开发", "数据准备时遇到的具体问题是什么？你实际做了哪一步处理？",
     "这项分析用了哪个数据源？你本人处理了什么问题，分析结果用来决定什么？"),
    (r"系统测试|功能测试|软件测试|接口测试|测试工作", r"测试|QA|质保|质量保障", "你具体测试了哪个模块或功能？怎么判断它通过了测试？",
     "你负责哪个功能或接口？有哪条实际执行过的用例或问题记录能说明你的工作？"),
    (r"设备(?:检查|调试|维修|维护|点检)|设备运维|故障(?:检查|诊断|维修)|电气接线", r"设备|电气|机电|维修|运维|维保",
     "操作的是什么设备？你具体检查、接线或调试了哪个部位？", "能说明设备型号、你负责的检查部位，以及怎么确认设备恢复正常吗？"),
    (r"核心模块开发|后端开发|接口开发|系统开发|功能开发", r"后端|Java|服务端|接口|应用开发|软件开发|Agent",
     "你负责的模块解决了什么问题？其中哪部分由你实现？", "能指出你独立完成的一个模块或接口，以及它处理的请求或业务流程吗？"),
    (r"电商运营|店铺运营|商品运营|活动运营|活动策划", r"电商|运营|营销|店铺", "你具体负责哪个平台的哪项运营工作？",
     "你负责哪个店铺或品类？能举一次本人执行的上架、活动或复盘吗？"),
    (r"学习委员|学习管理|班级管理", r"助理|行政|教务", "你实际为班级组织或交付了什么，例如一次资料整理或通知协调？",
     "有哪项由你安排的班级事务可以说明你怎样协调人员和跟踪进度？"),
)


def _plain(line: str) -> str:
    text = re.sub(r"\s+", " ", line.strip())
    return re.sub(r"^[\s•●▪·▌▎│┃■|｜]+", "", text).strip()


def _ignored(line: str) -> bool:
    return bool(not line or _LABEL.fullmatch(line) or _LABEL_ROLE.fullmatch(line) or _LINK.search(line))


def _rewrite(line: str) -> str:
    if maven := _MAVEN.fullmatch(line):
        total, passed, skipped, coverage = maven.groups()
        return f"Maven 共执行 {total} 项测试，其中 {passed} 项通过、{skipped} 项跳过，JaCoCo 指令覆盖率为 {coverage}。"
    if stack := _STACK_COLLISION.fullmatch(line.rstrip("。")):
        service, role, technologies = stack.groups()
        return f"Python 服务：{service}。项目角色：{role}。技术栈：{technologies}。"
    return ""


def _question(line: str, key: str, target: str, context: list[str]) -> tuple[str, bool]:
    if key not in _PRACTICE or _FRAGMENT.search(line) or _MEASURED.search(line):
        return "", False
    match = _SHORT_DUTY.match(line.rstrip("。"))
    if not match:
        return "", False
    subject = match[1]
    # Concrete actions with a method or a result already give the reader evidence.
    if _OUTCOME.search(subject) or _SPECIFIC.search(subject):
        return "", False
    for topic, related, general, targeted in _TOPICS:
        occurrence = re.search(topic, subject, re.I)
        if not occurrence:
            continue
        if any(re.search(topic, neighbor, re.I) and (_MEASURED.search(neighbor) or _OUTCOME.search(neighbor))
               for neighbor in context):
            return "", False
        if len(subject) > 30 or re.search(r"[，,；;]", subject) and len(subject) > 20:
            return "", False
        relevant = bool(target and re.search(related, target, re.I))
        return (targeted if relevant else general), relevant
    if _EMPTY_DUTY.fullmatch(subject):
        return "这项经历对应哪个项目或场景？你本人实际负责的任务是什么？", False
    return "", False


def comparison_rows(
    sections: dict[str, list[str]],
    labels: dict[str, str],
    target: str,
    job_description: str,
) -> list[dict[str, str]]:
    ranked = []
    seen_originals, seen_questions = set(), set()
    target_context = f"{target} {job_description}".strip()
    for key, source in sections.items():
        if key not in _PRACTICE | {"summary", "skills"}:
            continue
        lines = [_plain(line) for line in source]
        for index, line in enumerate(lines):
            if _ignored(line) or line in seen_originals:
                continue
            seen_originals.add(line)
            row = {"section": labels.get(key, key), "section_key": key, "original": line}
            rewritten = _rewrite(line) if key in _PRACTICE else ""
            if rewritten:
                ranked.append((0, {**row, "change_type": "rewrite", "optimized": rewritten}))
                continue
            if key == "summary":
                description = re.sub(r"^自我评价\s*[：:]\s*", "", line).rstrip("。")
                if re.fullmatch(r"(?:沟通能力很强|工作态度良好|性格开朗|吃苦耐劳|责任心强|学习能力强|综合素质良好)(?:[、，,；;\s]*(?:沟通能力很强|工作态度良好|性格开朗|吃苦耐劳|责任心强|学习能力强|综合素质良好))*", description):
                    ranked.append((2, {**row, "change_type": "remove", "optimized": "删除空泛评价。如果有相关经历，可用一次实际协作和结果说明这项能力。"}))
                continue
            if key == "skills":
                if target_context and re.search(r"设备|机电|电气|PLC", target_context, re.I) and re.fullmatch(r"(?:了解|熟悉|掌握)\s*PLC编程[。.]?", line, re.I):
                    if any(re.search(r"PLC", other, re.I) and (_SPECIFIC.search(other) or _OUTCOME.search(other))
                           for name in _PRACTICE for other in sections.get(name, [])):
                        continue
                    question = "在真实设备或实训中，你用 PLC 编写或调试过哪段控制逻辑？"
                    if question not in seen_questions:
                        seen_questions.add(question)
                        ranked.append((1, {**row, "change_type": "question", "question": question}))
                continue
            neighbors = []
            for step in (-1, 1):
                neighbor_index = index + step
                if 0 <= neighbor_index < len(lines) and not _ignored(lines[neighbor_index]):
                    neighbors.append(lines[neighbor_index])
            question, relevant = _question(line, key, target_context, neighbors)
            if question and question not in seen_questions:
                seen_questions.add(question)
                ranked.append((1 if relevant else 2, {**row, "change_type": "question", "question": question}))
    return [row for _, row in sorted(ranked, key=lambda item: item[0])[:8]]
