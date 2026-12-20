"""Build resume guidance from locally stored, self-reported conversational evidence."""

import re

_FACT_ACTION = re.compile(
    r"用|负责|参与|测[试了过]|编写|写了|设计|记录|提交|发现|排查|调试|安装|制作|维护|"
    r"完成|交付|取得|考取|获得|复测|统计|对接|核对|协作|整理|跟进|处理|搭建|配置"
)
_REQUEST_OR_NEGATION = re.compile(
    r"^(?:请|帮我|能否|能不能|可以|要不要|应该|需要|是否|怎么|如何|建议|希望|计划|如果|"
    r"想|假设|比如|例如|不确定|没|没有|并未|未|不是|并不|还没)|"
    r"(?:吗|么|怎样|怎么办|怎么写|能写进|该怎么|要不要|可不可以)$|(?:其实没|并没有|没有做|不是我)"
)
_OUTPUT = re.compile(r"用例|缺陷|报告|记录|验收|复测|交付|证书|通过|成果|反馈|作品|文档")
_RESULT = re.compile(r"缺陷|回归|报告|验收|交付|反馈|成果")
_SCOPE = re.compile(r"\d+\s*(?:条|个|次|台|项|套|份|组|小时|分钟|天|周)|模块|接口|范围|覆盖")
_SENSITIVE = re.compile(r"\b\d{6,}\b|@|姓名[:：]|手机[:：]|身份证|密码|密钥|https?://")
_CORRECTION = re.compile(
    r"不是\s*(\d+)\s*(条|个|次|台|项|套|份|组)\s*[,，、]?\s*(?:而是|是|改成)\s*(\d+)\s*\2?"
)


def update_coaching_facts(text: str, previous: list[str]) -> tuple[list[str], list[str]]:
    facts = list(previous[-6:])
    changes = []
    correction = _CORRECTION.search(text)
    if correction:
        old, unit, new = correction.groups()
        for index, fact in enumerate(facts):
            corrected = re.sub(rf"(?<!\d){old}\s*{unit}", f"{new}{unit}", fact)
            if corrected != fact:
                facts[index] = corrected
                changes.append(corrected)
        text = text[:correction.start()] + text[correction.end():]
    if re.search(r"刚才.{0,8}(?:说错|不准确)|其实我(?:没|未)|那段经历不是我的|换一段经历|另一个项目", text):
        facts = []
        changes = []
    for sentence in re.split(r"[。！？.!?\n；;]+", text):
        for clause in re.split(r"[，,]", sentence):
            fact = re.sub(r"^(?:我(?:还|也)?|另外我|另外|还)", "", clause.strip()).lstrip(" ，,")
            if not 5 <= len(fact) <= 100 or not _FACT_ACTION.search(fact):
                continue
            if _REQUEST_OR_NEGATION.search(fact) or _SENSITIVE.search(fact) or re.search(r"招聘要求|岗位要求|写进简历", fact):
                continue
            if fact not in facts:
                facts.append(fact)
                changes.append(fact)
    return facts[-6:], changes[-6:]


def coaching_reply(original: str, facts: list[str], changes: list[str], message: str, review: dict | None = None) -> str:
    reference = f"修改前\n「{original}」\n\n" if original else ""
    rows = (review or {}).get("rows", [])
    task_rows = [row for row in rows if row["key"] not in {"collaboration", "certificate"}
                 and not row["key"].startswith("job-eligibility")]
    priority = next((row for row in task_rows if row["level"] != "有成果记录线索"), None)
    if not facts:
        if priority:
            return (f"{reference}追问\n{priority['question']}\n\n补写建议\n{priority['suggestion']}\n"
                    f"参考依据：{priority['source']['title']}。")
        return reference + (
            "追问\n这段项目或实训里，你本人负责了哪部分？说一下具体工具和操作即可。"
            "如果是小组项目，可以说明你独立完成的环节。"
        )
    evidence = "、".join(changes or facts)
    result = f"已记下你的补充（学生自述）\n{evidence}"
    certificates = [fact for fact in facts if re.search(r"证书|资格证|考取|发证", fact)]
    practice_facts = [fact for fact in facts if fact not in certificates]
    if certificates:
        result += "\n\n技能证书栏可单列「" + "、".join(certificates) + "」，请按实物核对全称、等级和发证信息。"
    if not practice_facts:
        return result + "\n\n追问\n有没有能展示相关技能的实训操作、项目任务或实际成果？"
    all_facts = "，".join(practice_facts)
    wants_rewrite = bool(re.search(r"写进简历|合成一条|写成一句|给.{0,6}表述|改写|怎么写|优化", message))
    if wants_rewrite or (_SCOPE.search(all_facts) and _RESULT.search(all_facts) and len(practice_facts) >= 2):
        polished = "，".join(re.sub(r"(?<![检预监])测了", "测试了", re.sub(r"^用(?!于)", "使用", fact)) for fact in practice_facts)
        return f"{result}\n\n{reference}建议表述\n「{polished}。」\n\n请核对这些内容确实属于同一段经历，再写进简历。"
    if not _SCOPE.search(all_facts):
        question = "这项工作覆盖哪些具体模块、设备或任务？有准确记录的话，可以补数量和范围。"
    elif re.search(r"用例|测试", all_facts) and not _RESULT.search(all_facts):
        question = "后来有没有记录缺陷、做过回归复测，或留下测试报告？任选你实际做过的一项补充。"
    elif not _OUTPUT.search(all_facts):
        question = "这项工作留下了什么可核对的记录，比如点检表、交付物或验收记录？"
    else:
        question = "这项工作留下了什么记录或成果？如果有交接或反馈，可以说明你怎样跟进。"
    if priority and task_rows:
        remaining = next((row for row in task_rows if row["level"] != "有成果记录线索" and not row["student_report"]), priority)
        question = remaining["question"]
    return f"{result}\n\n追问\n{question}"
