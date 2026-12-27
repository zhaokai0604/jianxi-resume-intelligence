from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.utils.time import utc_now


class EmploymentConversation(Base):
    __tablename__ = "employment_conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    organization_id: Mapped[int] = mapped_column(Integer, index=True)
    title: Mapped[str] = mapped_column(String(80), default="新对话")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, index=True)
    lock_version: Mapped[int] = mapped_column(Integer, default=0)


class EmploymentTurn(Base):
    __tablename__ = "employment_turns"
    __table_args__ = (UniqueConstraint("conversation_id", "request_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("employment_conversations.id", ondelete="CASCADE"), index=True
    )
    request_key: Mapped[str] = mapped_column(String(36))
    user_text: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    context: Mapped[dict] = mapped_column(JSON, default=dict)
    skill_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)


class EmploymentSkill(Base):
    __tablename__ = "employment_skills"
    __table_args__ = (UniqueConstraint("organization_id", "slug"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(Integer, index=True)
    slug: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=1)
    definition: Mapped[dict] = mapped_column(JSON)


class EmploymentMemorySettings(Base):
    __tablename__ = "employment_memory_settings"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    organization_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=True)


class EmploymentMemory(Base):
    __tablename__ = "employment_memories"
    __table_args__ = (UniqueConstraint("user_id", "organization_id", "kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    organization_id: Mapped[int] = mapped_column(Integer, index=True)
    kind: Mapped[str] = mapped_column(String(24))
    content: Mapped[str] = mapped_column(String(180))
    source_conversation_id: Mapped[int | None] = mapped_column(
        ForeignKey("employment_conversations.id", ondelete="SET NULL"), index=True, nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)


class EmploymentCheckpoint(Base):
    __tablename__ = "employment_checkpoints"
    __table_args__ = (UniqueConstraint("user_id", "organization_id", "position_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    organization_id: Mapped[int] = mapped_column(Integer, index=True)
    position_key: Mapped[str] = mapped_column(String(60))
    position: Mapped[str] = mapped_column(String(60))
    record_id: Mapped[int | None] = mapped_column(ForeignKey("analysis_records.id", ondelete="SET NULL"), nullable=True)
    progress: Mapped[str] = mapped_column(String(180), default="")
    source_conversation_id: Mapped[int | None] = mapped_column(
        ForeignKey("employment_conversations.id", ondelete="SET NULL"), index=True, nullable=True
    )
    source_turn_id: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)
