import base64
import binascii
import re
from datetime import timedelta
from typing import Literal
from urllib.parse import quote
from uuid import UUID

import yaml
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.actor import ActorContext, resolve_actor, scope_records
from app.api.request_limits import enforce_upload_rate_limit
from app.core.database import get_db
from app.models.employment_agent import (
    EmploymentCheckpoint,
    EmploymentConversation,
    EmploymentMemory,
    EmploymentMemorySettings,
    EmploymentSkill,
    EmploymentTurn,
)
from app.models.entities import AnalysisRecord
from app.services.employment_agent import BUILTIN_SKILLS, TOOL_NAMES, run_turn, select_skill
from app.services.employment_checkpoints import (
    checkpoint_payload,
    checkpoint_scope,
    explicit_position,
    own_resume,
    position_key,
    resolve_checkpoint,
)
from app.services.employment_documents import (
    DOCUMENT_COUNT,
    DOCUMENT_LIMIT,
    conversation_documents,
    read_attachment,
    render_word,
)
from app.services.employment_memory import memory_enabled, memory_payload, memory_scope, validate_memory
from app.services.employment_model import MODEL_SKILL, is_waiting_answer, model_agent_enabled, user_answer
from app.services.employment_office import ARTIFACTS, EXPORT_TOOLS, render_pptx, render_xlsx
from app.services.platform_service import create_single_analysis_job
from app.services.rate_limit import check_rate_limit
from app.services.report import export_stem
from app.services.resume_reassessment import original_basis
from app.services.storage import remove_path, save_upload_bytes, validate_upload
from app.utils.time import utc_now

router = APIRouter(prefix="/employment")
LEASE = timedelta(minutes=3)


class TurnAttachment(BaseModel):
    filename: str = Field(min_length=1, max_length=180)
    content_base64: str = Field(min_length=1, max_length=4 * 1024 * 1024)
    confirmed_public_or_deidentified: Literal[True]


class TurnInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    request_key: UUID
    text: str = Field(min_length=1, max_length=4000)
    record_id: int | None = Field(default=None, gt=0)
    compare_record_id: int | None = Field(default=None, gt=0)
    position: str | None = Field(default=None, max_length=60)
    region: str | None = Field(default=None, max_length=30)
    skill: str | None = Field(default=None, max_length=64)
    web_enabled: bool | None = None
    attachment: TurnAttachment | None = None
    attachments: list[TurnAttachment] = Field(default_factory=list, max_length=DOCUMENT_COUNT)


class SkillInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    slug: str = Field(pattern=r"^[a-z][a-z0-9-]{1,63}$")
    name: str = Field(min_length=1, max_length=50)
    description: str = Field(min_length=1, max_length=180)
    keywords: list[str] = Field(default_factory=list, max_length=12)
    instructions: str = Field(default="", max_length=1000)
    tools: list[str] = Field(min_length=1, max_length=5)
    enabled: bool = True

    @field_validator("tools")
    @classmethod
    def validate_tools(cls, value):
        if len(set(value)) != len(value) or set(value) - TOOL_NAMES:
            raise ValueError("请选择已有的 MCP 工具，且每项只能选一次")
        return value

    @field_validator("keywords")
    @classmethod
    def validate_keywords(cls, value):
        if any(not keyword.strip() or len(keyword) > 24 for keyword in value):
            raise ValueError("每个触发词须为 1–24 个字符")
        return [keyword.strip() for keyword in value]


class SkillImport(BaseModel):
    definition: str = Field(min_length=1, max_length=12000)


class ConversationTitle(BaseModel):
    title: str = Field(min_length=1, max_length=80)


class ReassessmentInput(BaseModel):
    request_key: UUID
    base_record_id: int = Field(gt=0)
    filename: str = Field(min_length=1, max_length=255)
    content_base64: str


class MemorySetting(BaseModel):
    enabled: bool


class CheckpointInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    position: str = Field(min_length=1, max_length=60)
    progress: str = Field(default="", max_length=180)
    record_id: int | None = Field(default=None, gt=0)


class MemoryInput(BaseModel):
    kind: Literal["position", "region", "stage", "experience", "guidance"]
    content: str = Field(min_length=1, max_length=180)
    source_turn_id: int | None = Field(default=None, gt=0)


def signed_in(request: Request, db: Session = Depends(get_db)) -> ActorContext:
    actor = resolve_actor(request, db)
    if actor.is_guest:
        raise HTTPException(401, "请登录后使用就业对话")
    return actor


def find_conversation(db, actor, conversation_id):
    item = db.scalar(select(EmploymentConversation).where(
        EmploymentConversation.id == conversation_id,
        EmploymentConversation.user_id == actor.user.id,
        EmploymentConversation.organization_id == actor.organization_id,
    ))
    if item is None:
        raise HTTPException(404, "会话不存在")
    return item


def active_skills(db, actor):
    custom = db.scalars(select(EmploymentSkill).where(
        EmploymentSkill.organization_id == actor.organization_id
    ).order_by(EmploymentSkill.id)).all()
    return [*BUILTIN_SKILLS, *(
        {**row.definition, "version": row.version, "builtin": False}
        for row in custom if row.definition.get("enabled")
    )]


def turn_payload(row, now=None):
    status = row.status
    if status == "pending" and row.updated_at < (now or utc_now()) - LEASE:
        status = "interrupted"
    context = {key: value for key, value in row.context.items()
               if key not in {"document", "documents", "preferred_skill"} and not key.startswith("checkpoint_")}
    names = [item["filename"] for item in conversation_documents(row.context)]
    if names:
        context.update(document_name=names[-1], document_names=names)
    evidence = {key: value for key, value in row.evidence.items() if not key.startswith("memory_") and key not in {"reassessment", "activity"}}
    for name in EXPORT_TOOLS & evidence.keys():
        evidence[name] = {key: value for key, value in evidence[name].items() if key not in {"body", "sheets", "slides"}}
    skill = {key: row.skill_snapshot.get(key) for key in ("slug", "name", "version")}
    answer = row.answer
    if skill["slug"] == MODEL_SKILL["slug"]:
        skill["name"] = MODEL_SKILL["name"]
        answer = user_answer(answer or "")
        if status == "complete" and not row.evidence.get("activity") and is_waiting_answer(answer):
            status, answer = "interrupted", ""
    return {
        "id": row.id, "request_key": row.request_key, "text": row.user_text,
        "answer": answer, "status": status, "context": context, "activity": row.evidence.get("activity"),
        "skill": skill,
        "evidence": evidence,
        "reassessment": row.evidence.get("reassessment"),
        "memory_proposal": row.evidence.get("memory_proposal"),
        "memory_proposals": row.evidence.get("memory_proposals", []),
        "memory_used": row.evidence.get("memory_used", []),
        "checkpoint_saved": row.evidence.get("memory_checkpoint_saved"),
        "checkpoint_used": row.evidence.get("memory_checkpoint_used"),
    }


@router.get("/conversations")
def list_conversations(actor: ActorContext = Depends(signed_in), db: Session = Depends(get_db)):
    rows = db.scalars(select(EmploymentConversation).where(
        EmploymentConversation.user_id == actor.user.id,
        EmploymentConversation.organization_id == actor.organization_id,
    ).order_by(EmploymentConversation.updated_at.desc(), EmploymentConversation.id.desc()).limit(100))
    return [{"id": row.id, "title": row.title, "updated_at": row.updated_at} for row in rows]


@router.post("/conversations", status_code=201)
def new_conversation(actor: ActorContext = Depends(signed_in), db: Session = Depends(get_db)):
    row = EmploymentConversation(user_id=actor.user.id, organization_id=actor.organization_id)
    db.add(row)
    db.commit()
    return {"id": row.id, "title": row.title}


@router.get("/conversations/{conversation_id}")
def read_conversation(conversation_id: int, actor: ActorContext = Depends(signed_in), db: Session = Depends(get_db)):
    item = find_conversation(db, actor, conversation_id)
    rows = db.scalars(select(EmploymentTurn).where(
        EmploymentTurn.conversation_id == item.id
    ).order_by(EmploymentTurn.id.desc()).limit(100)).all()
    return {"id": item.id, "title": item.title, "turns": [turn_payload(row) for row in reversed(rows)]}


@router.get("/conversations/{conversation_id}/turns/{turn_id}/{format}")
def download_artifact(conversation_id: int, turn_id: int, format: Literal["word", "xlsx", "pptx"],
                      actor: ActorContext = Depends(signed_in), db: Session = Depends(get_db)):
    item = find_conversation(db, actor, conversation_id)
    row = db.get(EmploymentTurn, turn_id)
    key, extension, media_type = ARTIFACTS[format]
    output = row.evidence.get(key) if row and row.conversation_id == item.id and row.status == "complete" else None
    if not output or output.get("status") != "ok":
        raise HTTPException(404, "未找到此文件附件")
    sources = output.get("sources") or []
    if format == "word":
        content = render_word(output["title"], output["body"], sources)
    elif format == "xlsx":
        content = render_xlsx(output["sheets"], sources)
    else:
        content = render_pptx(output["title"], output["slides"], sources)
    filename = quote(export_stem(output["title"], "就业指导") + "." + extension)
    return Response(content, media_type=media_type,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}", "Cache-Control": "private, no-store"})


@router.patch("/conversations/{conversation_id}")
def rename_conversation(
    conversation_id: int, payload: ConversationTitle, actor: ActorContext = Depends(signed_in),
    db: Session = Depends(get_db),
):
    item = find_conversation(db, actor, conversation_id)
    title = " ".join(payload.title.split())
    if not title:
        raise HTTPException(422, "请输入对话标题")
    db.execute(update(EmploymentConversation).where(EmploymentConversation.id == item.id).values(
        title=title, lock_version=EmploymentConversation.lock_version + 1,
    ))
    db.commit()
    return {"id": conversation_id, "title": title}


@router.delete("/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: int, remove_memories: bool = False, actor: ActorContext = Depends(signed_in),
    db: Session = Depends(get_db),
):
    item = find_conversation(db, actor, conversation_id)
    locked = db.execute(update(EmploymentConversation).where(EmploymentConversation.id == item.id).values(
        lock_version=EmploymentConversation.lock_version + 1,
    )).rowcount
    if not locked:
        raise HTTPException(404, "会话不存在")
    linked = (EmploymentMemory.source_conversation_id == item.id, EmploymentMemory.user_id == actor.user.id,
              EmploymentMemory.organization_id == actor.organization_id)
    if remove_memories:
        db.execute(delete(EmploymentMemory).where(*linked))
    else:
        db.execute(update(EmploymentMemory).where(*linked).values(source_conversation_id=None))
    linked_checkpoints = (EmploymentCheckpoint.source_conversation_id == item.id,
                          EmploymentCheckpoint.user_id == actor.user.id,
                          EmploymentCheckpoint.organization_id == actor.organization_id)
    if remove_memories:
        db.execute(delete(EmploymentCheckpoint).where(*linked_checkpoints))
    else:
        db.execute(update(EmploymentCheckpoint).where(*linked_checkpoints).values(source_conversation_id=None))
    db.execute(delete(EmploymentTurn).where(EmploymentTurn.conversation_id == item.id))
    db.execute(delete(EmploymentConversation).where(EmploymentConversation.id == item.id))
    db.commit()
    return {"deleted": True}


@router.get("/memories")
def list_memories(actor: ActorContext = Depends(signed_in), db: Session = Depends(get_db)):
    user_id, org_id = actor.user.id, actor.organization_id
    rows = db.scalars(memory_scope(user_id, org_id).order_by(EmploymentMemory.kind))
    checkpoints = db.scalars(checkpoint_scope(user_id, org_id).order_by(
        EmploymentCheckpoint.updated_at.desc(), EmploymentCheckpoint.id.desc(),
    )).all()
    record_ids = {row.record_id for row in checkpoints if row.record_id}
    records = {row.id: row for row in db.scalars(select(AnalysisRecord).where(
        AnalysisRecord.id.in_(record_ids), AnalysisRecord.user_id == user_id,
        AnalysisRecord.organization_id == org_id, AnalysisRecord.status == "success",
    ))} if record_ids else {}
    return {"enabled": memory_enabled(db, user_id, org_id), "items": [memory_payload(row) for row in rows],
            "checkpoints": [checkpoint_payload(row, records.get(row.record_id)) for row in checkpoints]}


@router.put("/memories/checkpoints/{checkpoint_id}")
def edit_checkpoint(checkpoint_id: int, payload: CheckpointInput, actor: ActorContext = Depends(signed_in),
                    db: Session = Depends(get_db)):
    user_id, org_id = actor.user.id, actor.organization_id
    row = db.scalar(checkpoint_scope(user_id, org_id).where(EmploymentCheckpoint.id == checkpoint_id).with_for_update())
    if not row:
        raise HTTPException(404, "找不到这条求职进度")
    try:
        position = validate_memory("position", payload.position)
        progress = validate_memory("guidance", payload.progress) if payload.progress else ""
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    record = own_resume(db, user_id, org_id, payload.record_id)
    if payload.record_id and not record:
        raise HTTPException(404, "找不到这份简历")
    row.position = position
    row.position_key = position_key(position)
    row.record_id = record.id if record else None
    row.progress = progress
    row.updated_at = utc_now()
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "这个岗位已有求职进度，请直接编辑对应条目") from exc
    return checkpoint_payload(row, record)


@router.delete("/memories/checkpoints/{checkpoint_id}")
def delete_checkpoint(checkpoint_id: int, actor: ActorContext = Depends(signed_in), db: Session = Depends(get_db)):
    count = db.execute(delete(EmploymentCheckpoint).where(
        EmploymentCheckpoint.id == checkpoint_id, EmploymentCheckpoint.user_id == actor.user.id,
        EmploymentCheckpoint.organization_id == actor.organization_id,
    )).rowcount
    if not count:
        raise HTTPException(404, "找不到这条求职进度")
    db.commit()
    return {"deleted": True}


@router.put("/memories/settings")
def set_memory(payload: MemorySetting, actor: ActorContext = Depends(signed_in), db: Session = Depends(get_db)):
    db.merge(EmploymentMemorySettings(user_id=actor.user.id, organization_id=actor.organization_id,
                                      enabled=payload.enabled))
    db.commit()
    return {"enabled": payload.enabled}


@router.put("/memories")
def save_memory(payload: MemoryInput, actor: ActorContext = Depends(signed_in), db: Session = Depends(get_db)):
    user_id, org_id = actor.user.id, actor.organization_id
    if not memory_enabled(db, user_id, org_id):
        raise HTTPException(409, "求职记忆已关闭，请先在设置中启用")
    value = validate_memory(payload.kind, payload.content)
    source_id = None
    if payload.source_turn_id is not None:
        turn = db.get(EmploymentTurn, payload.source_turn_id)
        if not turn:
            raise HTTPException(404, "记忆建议不存在")
        conversation = find_conversation(db, actor, turn.conversation_id)
        proposals = turn.evidence.get("memory_proposals") or [turn.evidence.get("memory_proposal")]
        if {"kind": payload.kind, "content": value} not in proposals:
            raise HTTPException(409, "记忆建议已更新，请重新确认")
        source_id = conversation.id
        if not db.execute(update(EmploymentConversation).where(EmploymentConversation.id == source_id)
                          .values(lock_version=EmploymentConversation.lock_version + 1)).rowcount:
            raise HTTPException(404, "记忆建议来源已删除")
    item = db.scalar(memory_scope(user_id, org_id).where(EmploymentMemory.kind == payload.kind))
    if item is None:
        item = EmploymentMemory(user_id=user_id, organization_id=org_id, kind=payload.kind)
        db.add(item)
    item.content = value
    if source_id is not None:
        item.source_conversation_id = source_id
    try:
        db.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "记忆刚刚更新，请刷新后再试") from exc
    return memory_payload(item)


@router.delete("/memories")
@router.delete("/memories/{memory_id}")
def delete_memory(memory_id: int | None = None, actor: ActorContext = Depends(signed_in), db: Session = Depends(get_db)):
    statement = delete(EmploymentMemory).where(
        EmploymentMemory.user_id == actor.user.id, EmploymentMemory.organization_id == actor.organization_id,
    )
    if memory_id is not None:
        statement = statement.where(EmploymentMemory.id == memory_id)
    count = db.execute(statement).rowcount
    if memory_id is not None and not count:
        raise HTTPException(404, "记忆不存在")
    checkpoints_deleted = 0
    if memory_id is None:
        checkpoints_deleted = db.execute(delete(EmploymentCheckpoint).where(
            EmploymentCheckpoint.user_id == actor.user.id, EmploymentCheckpoint.organization_id == actor.organization_id,
        )).rowcount
    db.commit()
    return {"deleted": count, "checkpoints_deleted": checkpoints_deleted} if memory_id is None else {"deleted": count}


@router.post("/conversations/{conversation_id}/turns", status_code=202)
def create_turn(
    conversation_id: int, payload: TurnInput, tasks: BackgroundTasks, request: Request,
    actor: ActorContext = Depends(signed_in), db: Session = Depends(get_db),
):
    item = find_conversation(db, actor, conversation_id)
    previous = db.scalars(select(EmploymentTurn).where(
        EmploymentTurn.conversation_id == item.id
    ).order_by(EmploymentTurn.id.desc()).limit(1)).first()
    existing = db.scalar(select(EmploymentTurn).where(
        EmploymentTurn.conversation_id == item.id, EmploymentTurn.request_key == str(payload.request_key)
    ))
    if existing:
        return turn_payload(existing)
    if not check_rate_limit(f"employment-turn:{actor.user.id}", limit=12, window_seconds=60):
        raise HTTPException(429, "发送消息过于频繁，请稍后再试")
    if previous and turn_payload(previous)["status"] == "pending":
        raise HTTPException(409, "上一条消息正在处理")
    context = dict(previous.context) if previous else {}
    for key in ("checkpoint_applied", "checkpoint_message", "checkpoint_resume_only"):
        context.pop(key, None)
    for key in ("record_id", "compare_record_id", "position", "region"):
        if key in payload.model_fields_set:
            context[key] = getattr(payload, key)
    if payload.web_enabled is not None:
        context["web_enabled"] = payload.web_enabled
    declared_position = explicit_position(payload.text)
    if declared_position:
        context["position"] = declared_position
    prior_position = previous.context.get("position") if previous else ""
    if prior_position and context.get("position") and position_key(prior_position) != position_key(context["position"]):
        context.pop("checkpoint_bound_id", None)
        keep_resume = "record_id" in payload.model_fields_set and bool(
            re.search(r"简历|诊断|评估|复评", payload.text)
        )
        if previous.context.get("record_id") == context.get("record_id") and not keep_resume:
            context["record_id"] = None
        context["compare_record_id"] = None
    checkpoint, checkpoint_message = resolve_checkpoint(db, actor.user.id, actor.organization_id,
                                                        payload.text, context.get("position"))
    if checkpoint_message:
        context["checkpoint_message"] = checkpoint_message
    if checkpoint:
        resume = own_resume(db, actor.user.id, actor.organization_id, checkpoint.record_id)
        context.update(position=checkpoint.position, record_id=resume.id if resume else None, compare_record_id=None)
        context["checkpoint_applied"] = checkpoint_payload(checkpoint, resume)
        context["checkpoint_applied"].pop("updated_at")
        context["checkpoint_bound_id"] = checkpoint.id
        context["checkpoint_resume_only"] = not bool(re.search(r"[，,；;].{2,}", payload.text))
    if previous and previous.context.get("record_id") != context.get("record_id"):
        context.pop("coaching_active", None)
        context.pop("coaching_facts", None)
    if previous and previous.context.get("position") != context.get("position"):
        for key in ("jd", "coaching_active", "coaching_facts"):
            context.pop(key, None)
    if any(
        value and not scope_records(db.query(AnalysisRecord), actor).filter(AnalysisRecord.id == value).first()
        for value in (context.get("record_id"), context.get("compare_record_id"))
    ):
        raise HTTPException(404, "所选简历记录不存在")
    attachments = payload.attachments or ([payload.attachment] if payload.attachment else [])
    if payload.attachment and payload.attachments:
        raise HTTPException(422, "请使用一种附件提交方式")
    skills = active_skills(db, actor)
    if model_agent_enabled():
        if payload.skill and not any(payload.skill == item["slug"] for item in skills):
            raise HTTPException(422, "技能已停用或不存在")
        if attachments:
            enforce_upload_rate_limit(request, actor)
            if sum(len(item.content_base64.rstrip("=")) * 3 // 4 for item in attachments) > DOCUMENT_LIMIT:
                raise HTTPException(422, "每次发送的附件合计须在 3 MB 以内")
            try:
                documents = {item["filename"]: item for item in conversation_documents(context)}
                for attachment in attachments:
                    document = read_attachment(attachment.filename, attachment.content_base64)
                    documents.pop(document["filename"], None)
                    documents[document["filename"]] = document
                context.pop("document", None)
                context["documents"] = list(documents.values())[-DOCUMENT_COUNT:]
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        context["preferred_skill"] = payload.skill
        skill = MODEL_SKILL
    else:
        if attachments:
            raise HTTPException(503, "文档会话需要启用千问 Agent")
        skill = select_skill(skills, payload.skill, payload.text, context, previous)
    changed = db.execute(update(EmploymentConversation).where(
        EmploymentConversation.id == item.id, EmploymentConversation.lock_version == item.lock_version
    ).values(
        lock_version=EmploymentConversation.lock_version + 1,
        updated_at=utc_now(),
        title=payload.text.splitlines()[0][:42] if previous is None and item.title == "新对话" else item.title,
    )).rowcount
    if not changed:
        raise HTTPException(409, "会话刚刚更新，请重试")
    if previous and previous.status == "pending":
        db.execute(update(EmploymentTurn).where(
            EmploymentTurn.id == previous.id, EmploymentTurn.status == "pending",
            EmploymentTurn.updated_at < utc_now() - LEASE,
        ).values(status="interrupted"))
    turn = EmploymentTurn(conversation_id=item.id, request_key=str(payload.request_key),
                          user_text=payload.text, context=context, skill_snapshot=skill)
    db.add(turn)
    db.commit()
    tasks.add_task(run_turn, turn.id, turn.attempt)
    return turn_payload(turn)


@router.post("/conversations/{conversation_id}/reassessments", status_code=202)
def create_reassessment(
    conversation_id: int, payload: ReassessmentInput, tasks: BackgroundTasks, request: Request,
    actor: ActorContext = Depends(signed_in), db: Session = Depends(get_db),
):
    item = find_conversation(db, actor, conversation_id)
    previous = db.scalars(select(EmploymentTurn).where(
        EmploymentTurn.conversation_id == item.id
    ).order_by(EmploymentTurn.id.desc()).limit(1)).first()
    existing = db.scalar(select(EmploymentTurn).where(
        EmploymentTurn.conversation_id == item.id, EmploymentTurn.request_key == str(payload.request_key),
    ))
    if existing:
        return turn_payload(existing)
    if previous and turn_payload(previous)["status"] == "pending":
        raise HTTPException(409, "请等待上一条消息完成")
    base_record = scope_records(db.query(AnalysisRecord), actor).filter(
        AnalysisRecord.id == payload.base_record_id, AnalysisRecord.status == "success",
    ).first()
    if not base_record:
        raise HTTPException(404, "找不到可用的原版简历")
    enforce_upload_rate_limit(request, actor)
    try:
        data = base64.b64decode(payload.content_base64, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(400, "上传文件编码无效") from exc
    validate_upload(payload.filename, len(data))
    if not db.execute(update(EmploymentConversation).where(
        EmploymentConversation.id == item.id, EmploymentConversation.lock_version == item.lock_version,
    ).values(lock_version=EmploymentConversation.lock_version + 1, updated_at=utc_now())).rowcount:
        raise HTTPException(409, "会话刚刚更新，请重试")
    if previous and previous.status == "pending":
        db.execute(update(EmploymentTurn).where(
            EmploymentTurn.id == previous.id, EmploymentTurn.status == "pending", EmploymentTurn.updated_at < utc_now() - LEASE,
        ).values(status="interrupted"))
    saved = save_upload_bytes(data, payload.filename)
    try:
        basis = original_basis(base_record)
        revision = create_single_analysis_job(
            db, actor.user, saved, payload.filename, basis["position"], basis["description"], False,
            parent_record_id=base_record.id, target_match_enabled=bool(basis["position"] or basis["description"]),
            fixed_basis=basis, commit=False,
        )
        revision.job_profile_id = base_record.job_profile_id
        context = {"record_id": base_record.id, "reassessment_id": revision.id, "position": basis["position"]}
        if previous:
            if documents := conversation_documents(previous.context):
                context["documents"] = documents
            if "web_enabled" in previous.context:
                context["web_enabled"] = previous.context["web_enabled"]
        text = f"上传修订版并复评：{payload.filename}"
        if previous is None and item.title == "新对话":
            item.title = text[:42]
        turn = EmploymentTurn(conversation_id=item.id, request_key=str(payload.request_key), user_text=text,
                              context=context, skill_snapshot={"slug": "reassessment", "name": "简历复评", "version": 1})
        db.add(turn)
        db.commit()
    except Exception:
        db.rollback()
        remove_path(saved)
        raise
    tasks.add_task(run_turn, turn.id, turn.attempt)
    return turn_payload(turn)


@router.post("/conversations/{conversation_id}/turns/{turn_id}/retry", status_code=202)
def retry_turn(
    conversation_id: int, turn_id: int, tasks: BackgroundTasks,
    actor: ActorContext = Depends(signed_in), db: Session = Depends(get_db),
):
    item = find_conversation(db, actor, conversation_id)
    row = db.scalars(select(EmploymentTurn).where(
        EmploymentTurn.conversation_id == item.id
    ).order_by(EmploymentTurn.id.desc()).limit(1)).first()
    if not row or row.id != turn_id:
        raise HTTPException(404, "只能重试最后一条消息")
    if turn_payload(row)["status"] not in {"failed", "interrupted"}:
        return turn_payload(row)
    if not check_rate_limit(f"employment-turn:{actor.user.id}", limit=12, window_seconds=60):
        raise HTTPException(429, "重试过于频繁，请稍后再试")
    locked = db.execute(update(EmploymentConversation).where(
        EmploymentConversation.id == item.id, EmploymentConversation.lock_version == item.lock_version
    ).values(lock_version=EmploymentConversation.lock_version + 1, updated_at=utc_now())).rowcount
    if not locked:
        raise HTTPException(409, "会话刚刚更新，请重试")
    eligible = EmploymentTurn.status == "complete" if row.status == "complete" else or_(
        EmploymentTurn.status.in_(["failed", "interrupted"]),
        and_(EmploymentTurn.status == "pending", EmploymentTurn.updated_at < utc_now() - LEASE))
    changed = db.execute(update(EmploymentTurn).where(
        EmploymentTurn.id == row.id, EmploymentTurn.attempt == row.attempt,
        eligible,
    ).values(attempt=EmploymentTurn.attempt + 1, status="pending", updated_at=utc_now(), answer="", evidence={})).rowcount
    if not changed:
        raise HTTPException(409, "消息刚刚更新，请重试")
    db.commit()
    tasks.add_task(run_turn, row.id, row.attempt)
    return turn_payload(row)


@router.get("/skills")
def list_skills(actor: ActorContext = Depends(signed_in), db: Session = Depends(get_db)):
    if actor.user.role != "admin":
        return active_skills(db, actor)
    rows = db.scalars(select(EmploymentSkill).where(EmploymentSkill.organization_id == actor.organization_id))
    return [*BUILTIN_SKILLS, *({**row.definition, "version": row.version, "builtin": False} for row in rows)]


@router.put("/skills")
def save_skill(payload: SkillInput, actor: ActorContext = Depends(signed_in), db: Session = Depends(get_db)):
    if actor.user.role != "admin":
        raise HTTPException(403, "只有管理员可以配置技能")
    if payload.slug in {skill["slug"] for skill in BUILTIN_SKILLS}:
        raise HTTPException(409, "内置技能标识已使用")
    item = db.scalar(select(EmploymentSkill).where(
        EmploymentSkill.organization_id == actor.organization_id, EmploymentSkill.slug == payload.slug
    ))
    if item is None:
        item = EmploymentSkill(organization_id=actor.organization_id, slug=payload.slug, definition=payload.model_dump())
        db.add(item)
    else:
        if item.definition != payload.model_dump():
            item.definition = payload.model_dump()
            item.version += 1
    try:
        db.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "该技能刚刚创建，请刷新后编辑") from exc
    return {**item.definition, "version": item.version, "builtin": False}


@router.post("/skills/preview")
def preview_skill(payload: SkillImport, actor: ActorContext = Depends(signed_in)):
    if actor.user.role != "admin":
        raise HTTPException(403, "只有管理员可以导入技能")
    try:
        lines = payload.definition.lstrip().splitlines(keepends=True)
        closing = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), None) if lines and lines[0].strip() == "---" else None
        markdown = closing is not None
        header = "".join(lines[1:closing]) if markdown else payload.definition
        instructions = "".join(lines[closing + 1:]) if markdown else ""
        if any(isinstance(token, yaml.AliasToken | yaml.AnchorToken | yaml.TagToken)
               for token in yaml.scan(header)):
            raise ValueError("请使用普通 YAML 字段")
        definition = yaml.safe_load(header)
        if not isinstance(definition, dict):
            raise ValueError("请导入一个技能定义")
        if markdown:
            slug = str(definition.get("name") or "")
            definition = {"slug": slug, "name": str(definition.get("title") or slug)[:50],
                          "description": str(definition.get("description") or "")[:180],
                          "instructions": instructions.strip()[:1000],
                          "tools": [tool for tool in (definition.get("tools") or [])
                                    if isinstance(tool, str) and tool in TOOL_NAMES][:5],
                          "enabled": False}
            if not definition["tools"]:
                result = SkillInput.model_validate({**definition, "tools": ["read_document"]}).model_dump()
                result["tools"] = []
                return result
        return SkillInput.model_validate(definition).model_dump()
    except (yaml.YAMLError, ValueError, RecursionError) as exc:
        raise HTTPException(422, "技能定义无效，请核对字段、格式和工具名称") from exc
