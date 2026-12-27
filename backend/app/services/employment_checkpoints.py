"""Account-scoped resume revision progress, keyed by target position."""

import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.employment_agent import EmploymentCheckpoint
from app.models.entities import AnalysisRecord
from app.services.employment_memory import memory_enabled, validate_memory
from app.utils.time import utc_now

RESUME_REQUEST = re.compile(r"(?:继续|接着)(?:做|改|看)?(?:上次|上回|之前)(?:[的：:\s]*)?(?P<tail>.*)", re.S)
EXPLICIT_POSITION = re.compile(
    r"(?:目标岗位\s*[是为：:]|求职方向\s*[是为：:]|(?:我)?(?:想投|打算投|准备投|转投|改投|想应聘|计划应聘|准备应聘|主要投))\s*"
    r"(?P<position>[^，。！？?!；;、,：:\n]{2,60})"
)
EXPLICIT_PROGRESS = re.compile(
    r"(?:修改进度\s*[是为：:]\s*|(?:(?:我)?(?:已经|刚刚|刚))?(?:改完了|改好了|改到|正在改))"
    r"[^，。！？?!；;\n]{1,100}"
)


def checkpoint_scope(user_id, organization_id):
    return select(EmploymentCheckpoint).where(
        EmploymentCheckpoint.user_id == user_id, EmploymentCheckpoint.organization_id == organization_id,
    )


def position_key(position):
    return "".join(unicodedata.normalize("NFKC", position).casefold().split())


def explicit_position(message):
    match = EXPLICIT_POSITION.search(message)
    if not match:
        return ""
    value = re.split(r"(?:这个岗位|的简历|的招聘|岗位要求|怎么|有哪些|可以吗)", match["position"], maxsplit=1)[0]
    return safe_checkpoint_value("position", value.strip().removesuffix("岗位"))


def safe_checkpoint_value(kind, value):
    try:
        return validate_memory(kind, value)
    except ValueError:
        return ""


def own_resume(db, user_id, organization_id, record_id):
    if not record_id:
        return None
    return db.scalar(select(AnalysisRecord).where(
        AnalysisRecord.id == record_id, AnalysisRecord.user_id == user_id,
        AnalysisRecord.organization_id == organization_id, AnalysisRecord.status == "success",
    ))


def checkpoint_payload(row, record=None):
    return {"id": row.id, "position": row.position, "progress": row.progress,
            "record_id": record.id if record else None, "version_no": record.version_no if record else None,
            "source_conversation_id": row.source_conversation_id, "updated_at": row.updated_at}


def resolve_checkpoint(db, user_id, organization_id, message, context_position):
    request = RESUME_REQUEST.match(message.strip())
    if not request:
        return None, ""
    if not memory_enabled(db, user_id, organization_id):
        return None, "求职记忆已关闭。启用后可以接续已保存的进度，也可以重新选择岗位和简历。"
    rows = list(db.scalars(checkpoint_scope(user_id, organization_id).order_by(
        EmploymentCheckpoint.updated_at.desc(), EmploymentCheckpoint.id.desc(),
    )))
    if not rows:
        return None, "还没有可接续的求职进度。告诉我你的目标岗位，或上传一份简历开始。"
    tail = request["tail"].strip(" 。！？?!").strip()
    named = [row for row in rows if row.position_key in position_key(tail)]
    if named:
        # A longer matching name wins only when it contains all the shorter names.
        selected = max(named, key=lambda row: len(row.position_key))
        if any(row.position_key not in selected.position_key for row in named):
            return None, "这条消息提到了多个岗位。请说一下这次想继续哪个岗位。"
        return selected, ""
    if context_position:
        row = next((item for item in rows if item.position_key == position_key(context_position)), None)
        return (row, "") if row else (None, "这个岗位还没有保存的进度，可以先告诉我你改到了哪里。")
    if tail and not re.match(r"^[，,；;]|^(?:那个|的)?(?:简历|诊断|修改|进度|任务)(?:$|[，,；;。])", tail):
        return None, "没有找到这条岗位进度，可以在「求职记忆」查看已保存的岗位。"
    return rows[0], ""


def checkpoint_candidate(db, turn, conversation, context, evidence):
    proposal = evidence.get("memory_checkpoint_proposal") or {}
    record = own_resume(db, conversation.user_id, conversation.organization_id, context.get("record_id"))
    position = (explicit_position(turn.user_text) or safe_checkpoint_value("position", context.get("position") or "")
                or proposal.get("position") or ((record.target_position or "通用简历") if record else ""))
    position = safe_checkpoint_value("position", position)
    if not position:
        return None
    progress = proposal.get("progress", "")
    match = EXPLICIT_PROGRESS.search(turn.user_text)
    if not progress and match:
        progress = safe_checkpoint_value("guidance", match.group())
    if evidence.get("reassessment"):
        progress = f"已完成第 {record.version_no} 版简历复评" if record else "已完成简历复评"
    elif not progress and (evidence.get("read_diagnosis") or {}).get("status") == "ok":
        progress = "已查看简历诊断与修改建议"
    elif not progress and (evidence.get("get_resume_report") or {}).get("status") == "ok":
        progress = "已获取简历诊断报告"
    return position, record, progress


def save_checkpoint(db, turn, conversation, context, evidence):
    if (context.get("checkpoint_message") or context.get("checkpoint_resume_only")
            or evidence.get("memory_proposal") or evidence.get("memory_proposals")):
        return None
    user_id, org_id = conversation.user_id, conversation.organization_id
    if not memory_enabled(db, user_id, org_id):
        return None
    candidate = checkpoint_candidate(db, turn, conversation, context, evidence)
    if not candidate:
        return None
    position, record, progress = candidate
    key = position_key(position)
    query = checkpoint_scope(user_id, org_id).where(EmploymentCheckpoint.position_key == key).with_for_update()
    row = db.scalar(query)
    bound_id = context.get("checkpoint_bound_id")
    if bound_id and (not row or row.id != bound_id):
        return None
    if row and row.record_id and record and row.record_id != record.id:
        previous = own_resume(db, user_id, org_id, row.record_id)
        if (previous and (previous.root_record_id or previous.id) == (record.root_record_id or record.id)
                and previous.version_no > record.version_no):
            return None
    if (row and row.progress and (not record or row.record_id == record.id)
            and progress in {"已查看简历诊断与修改建议", "已获取简历诊断报告"}):
        progress = ""
    if row and not (progress and progress != row.progress) and (not record or record.id == row.record_id):
        # A generic follow-up must not reorder other targets or rewrite an edited checkpoint.
        if row.source_conversation_id == conversation.id:
            return None
    if not row:
        try:
            with db.begin_nested():
                row = EmploymentCheckpoint(user_id=user_id, organization_id=org_id, position=position, position_key=key)
                db.add(row)
                db.flush()
        except IntegrityError:
            row = db.scalar(query)
    if not row or row.source_turn_id >= turn.id:
        return None
    previous_record = row.record_id
    if record:
        row.record_id = record.id
    if progress:
        row.progress = progress
    elif row.record_id != previous_record:
        row.progress = f"已关联第 {record.version_no} 版简历"
    row.source_conversation_id = conversation.id
    row.source_turn_id = turn.id
    row.updated_at = utc_now()
    return checkpoint_payload(row, record or own_resume(db, user_id, org_id, row.record_id))
