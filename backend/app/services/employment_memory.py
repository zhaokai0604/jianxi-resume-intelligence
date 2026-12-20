"""Explicit, account-scoped employment preferences."""

import re

from sqlalchemy import select

from app.models.employment_agent import EmploymentMemory, EmploymentMemorySettings

MEMORY_LABELS = {
    "position": "目标岗位",
    "region": "意向城市",
    "stage": "求职阶段",
    "experience": "实践摘要",
    "guidance": "指导偏好",
}
MEMORY_PREFIX = re.compile(r"^\s*(?:(?:请|帮我|麻烦你)\s*)?(?:记住|记一下|记下)(?:我[的如下信息]*)?\s*[：:，,]?\s*")
_PRIVATE = re.compile(
    r"@|https?://|\d{6,}|(?:\d[\s-]*){7,}|身份证|手机号|住址|联系电话|邮箱|密码|密钥|"
    r"(?:姓名|学校|单位|宿舍)[：:]"
)


def memory_enabled(db, user_id, organization_id):
    settings = db.get(EmploymentMemorySettings, (user_id, organization_id))
    return settings is None or settings.enabled


def memory_scope(user_id, organization_id):
    return select(EmploymentMemory).where(
        EmploymentMemory.user_id == user_id, EmploymentMemory.organization_id == organization_id,
    )


def memory_payload(row):
    return {"id": row.id, "kind": row.kind, "content": row.content,
            "source_conversation_id": row.source_conversation_id, "updated_at": row.updated_at}


def validate_memory(kind, content):
    text = " ".join(content.split())
    if not text or len(text) > 180 or _PRIVATE.search(text):
        raise ValueError("请只保存简短的求职偏好或脱敏实践摘要，移除个人联系方式和身份信息")
    if kind in {"position", "region"}:
        limit = 60 if kind == "position" else 30
        if not re.fullmatch(r"[\u3400-\u9fffa-zA-Z0-9＋+＆&. /-]{1," + str(limit) + "}", text):
            raise ValueError("请填写单个岗位或城市名称")
    if kind == "stage" and text not in {"实习", "校招", "社招"}:
        raise ValueError("求职阶段请选择实习、校招或社招")
    return text


def memory_proposal(message):
    prefix = MEMORY_PREFIX.match(message)
    if not prefix:
        return None
    text = message[prefix.end():].strip(" 。！!？?")
    compound = re.fullmatch(r"(?:优先考虑|想找|想投|想应聘)([^，。\s]{2,10}?)的([^，。]{2,30}?)(?:岗位)?(实习|校招|社招)", text)
    if compound:
        region, position, stage = compound.groups()
        try:
            return [{"kind": kind, "content": validate_memory(kind, value)}
                    for kind, value in (("region", region), ("position", position), ("stage", stage))]
        except ValueError:
            return {}
    kind = "experience"
    for label, candidate in (("目标岗位", "position"), ("意向城市", "region"), ("求职阶段", "stage"),
                             ("指导偏好", "guidance"), ("实践摘要", "experience"), ("求职方向", "position")):
        match = re.match(re.escape(label) + r"\s*[是为：:]\s*(.+)$", text)
        if match:
            kind, text = candidate, match[1]
            break
    else:
        if re.search(r"先给|回答时|回复时|用要点|少写|简洁|分点", text):
            kind = "guidance"
        elif match := re.fullmatch(r"(?:想投|想应聘|目标是|准备投)(.+)", text):
            kind, text = "position", match[1]
        elif match := re.fullmatch(r"(?:优先考虑|想去|想在)([^，。\s]{2,10}?)(?:找工作|就业|实习|求职)?", text):
            kind, text = "region", match[1]
        elif text in {"实习", "校招", "社招"}:
            kind = "stage"
    try:
        return {"kind": kind, "content": validate_memory(kind, text)}
    except ValueError:
        return {}


def recall_memory(db, user_id, organization_id):
    if not memory_enabled(db, user_id, organization_id):
        return {}
    return {row.kind: memory_payload(row) for row in db.scalars(memory_scope(user_id, organization_id))}
