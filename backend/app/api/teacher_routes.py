from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.platform import build_teacher_stats, require_teacher_or_admin
from app.api.schemas import TeacherTrainingTaskRequest
from app.core.database import get_db
from app.services.organization import organization_id_for_user
from app.services.teacher_class_stats import build_teacher_class_panel
from app.services.teacher_review_service import list_teacher_student_records
from app.services.teacher_training import create_class_training_task

router = APIRouter()


def _csv_safe_cell(value: Any) -> Any:
    """Neutralize leading spreadsheet formula triggers without altering numeric types."""
    if value is None or isinstance(value, (int, float)):
        return value
    text = str(value)
    if text.lstrip() and text.lstrip()[0] in {"=", "+", "-", "@", "\t", "\r"}:
        return "'" + text
    return text


@router.get("/teacher/stats")
def teacher_stats(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = require_teacher_or_admin(request, db)
    return build_teacher_stats(user, db)


@router.get("/teacher/classes")
def teacher_classes(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = require_teacher_or_admin(request, db)
    return build_teacher_class_panel(db, organization_id_for_user(user))


@router.get("/teacher/records")
def teacher_records(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    user = require_teacher_or_admin(request, db)
    return {"items": list_teacher_student_records(db, organization_id_for_user(user))}


@router.post("/teacher/training-tasks")
def teacher_training_task(
    payload: TeacherTrainingTaskRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """基于共性问题生成班级训练任务（一键成课）。"""
    user = require_teacher_or_admin(request, db)
    try:
        task = create_class_training_task(
            db,
            issue=payload.issue,
            class_name=payload.class_name,
            organization_id=organization_id_for_user(user),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"task": task}


@router.get("/teacher/stats/export")
def teacher_stats_export(request: Request, db: Session = Depends(get_db)) -> Response:
    user = require_teacher_or_admin(request, db)
    stats = build_teacher_stats(user, db)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["指标", "数值"])
    summary = stats.get("summary") or {}
    for key, value in summary.items():
        writer.writerow([_csv_safe_cell(key), _csv_safe_cell(value)])
    writer.writerow([])
    writer.writerow(["分数段", "人数"])
    for item in stats.get("score_distribution") or []:
        writer.writerow([_csv_safe_cell(item.get("band")), _csv_safe_cell(item.get("count"))])
    writer.writerow([])
    writer.writerow(["日期", "分析量"])
    for item in stats.get("daily_volume") or []:
        writer.writerow([_csv_safe_cell(item.get("date")), _csv_safe_cell(item.get("count"))])
    writer.writerow([])
    writer.writerow(["专业", "均分", "分析量"])
    for item in stats.get("score_by_major") or []:
        writer.writerow([_csv_safe_cell(item.get("name")), _csv_safe_cell(item.get("avg_score")), _csv_safe_cell(item.get("count"))])
    writer.writerow([])
    writer.writerow(["年级", "均分", "分析量"])
    for item in stats.get("score_by_grade") or []:
        writer.writerow([_csv_safe_cell(item.get("name")), _csv_safe_cell(item.get("avg_score")), _csv_safe_cell(item.get("count"))])
    writer.writerow([])
    writer.writerow(["班级", "人数"])
    for item in stats.get("by_class") or []:
        writer.writerow([_csv_safe_cell(item.get("name")), _csv_safe_cell(item.get("count"))])
    writer.writerow([])
    writer.writerow(["班级", "均分", "分析量"])
    for item in stats.get("score_by_class") or []:
        writer.writerow([_csv_safe_cell(item.get("name")), _csv_safe_cell(item.get("avg_score")), _csv_safe_cell(item.get("count"))])
    writer.writerow([])
    writer.writerow(["共性问题", "出现次数"])
    for item in stats.get("common_issues") or []:
        writer.writerow([_csv_safe_cell(item.get("issue")), _csv_safe_cell(item.get("count"))])
    content = "\ufeff" + buffer.getvalue()
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="teacher-stats.csv"'},
    )
