"""上传后真实 SSE 分析并落库。"""

from __future__ import annotations

import base64
import threading
import time

import pytest
from fastapi.testclient import TestClient


def test_non_resume_verification_report_is_rejected_at_upload(client: TestClient):
    response = client.post(
        "/api/resumes/analyze-direct",
        json={"filename": "教育部学籍在线验证报告_学生.pdf", "content_base64": base64.b64encode(b"test").decode()},
    )
    assert response.status_code == 400
    assert "学籍或学历验证材料" in response.json()["detail"]


def test_recover_abandoned_live_claim(client: TestClient, monkeypatch):
    from datetime import timedelta

    from app.core.database import SessionLocal
    from app.models.entities import AnalysisRecord
    from app.services.analysis_stream import recover_interrupted_live_analyses
    from app.utils.json_tools import dumps, loads
    from app.utils.time import utc_now

    _register(client)
    monkeypatch.setattr("app.api.analysis_routes.dispatch_single_analysis", lambda *args: None)
    response = client.post("/api/resumes/analyze-direct", json={
        "filename": "resume.docx", "content_base64": base64.b64encode(b"test").decode(), "stream": True,
    })
    record_id = response.json()["record_id"]
    with SessionLocal() as db:
        record = db.get(AnalysisRecord, record_id)
        record.created_at = utc_now() - timedelta(minutes=10)
        sections = loads(record.sections_json, {})
        sections["_job"] = {"stream": True, "live_claimed": True}
        record.sections_json = dumps(sections)
        db.commit()
    recovered = threading.Event()
    monkeypatch.setattr("app.services.platform_service.process_single_analysis", lambda rid: recovered.set())
    recover_interrupted_live_analyses()
    assert recovered.wait(2)
    with SessionLocal() as db:
        job = loads(db.get(AnalysisRecord, record_id).sections_json, {})["_job"]
        assert not job["stream"] and not job["live_claimed"]


@pytest.mark.parametrize("fail", [False, True])
def test_live_worker_persists_after_stream_disconnect(client: TestClient, monkeypatch, fail):
    import io

    from docx import Document

    from app.core.database import SessionLocal
    from app.models.entities import AnalysisRecord
    from app.services import analysis_stream

    _register(client)
    document = Document()
    for line in ("个人简历", "姓名：测试样例", "教育经历", "示例职业学院 软件技术", "技能特长", "熟悉 Python 和 SQL。"):
        document.add_paragraph(line)
    content = io.BytesIO()
    document.save(content)
    monkeypatch.setattr("app.api.analysis_routes.dispatch_single_analysis", lambda *args: None)
    response = client.post("/api/resumes/analyze-direct", json={
        "filename": "resume.docx", "content_base64": base64.b64encode(content.getvalue()).decode(),
        "stream": True, "enable_ai": False,
    })
    record_id = response.json()["record_id"]
    release = threading.Event()
    original = analysis_stream.run_analysis_pipeline

    def delayed(*args, **kwargs):
        kwargs["event_sink"]("step", {"message": "started"})
        assert release.wait(5)
        if fail:
            raise ValueError("非简历文档")
        return original(*args, **kwargs)

    monkeypatch.setattr(analysis_stream, "run_analysis_pipeline", delayed)
    stream = analysis_stream.iter_live_analysis_and_persist(record_id)
    assert "event: step" in next(stream)
    duplicate = analysis_stream.iter_live_analysis_and_persist(record_id)
    try:
        assert "event: stream_error" in next(duplicate)
        assert analysis_stream._live_lock.acquire(blocking=False)
        analysis_stream._live_lock.release()
        stream.close()
        release.set()
        for _ in range(100):
            with SessionLocal() as db:
                record = db.get(AnalysisRecord, record_id)
                status = record.status
                error = record.error_message
            if status != "processing":
                break
            time.sleep(0.05)
        assert status == ("failed" if fail else "success")
        if fail:
            assert error == "非简历文档"
    finally:
        duplicate.close()
        stream.close()
        release.set()


def _register(client: TestClient, username: str = "live_stream_user") -> None:
    response = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": "Password1",
            "confirm_password": "Password1",
            "display_name": username,
        },
    )
    assert response.status_code == 200


def test_analyze_direct_stream_then_live_persist(client: TestClient, tmp_path):
    _register(client)
    resume = tmp_path / "cv-live.docx"
    from docx import Document

    doc = Document()
    doc.add_paragraph("李四")
    doc.add_paragraph("数据分析实习生")
    doc.add_paragraph("熟悉 Python SQL Excel，完成过业务数据分析")
    doc.save(resume)

    created = client.post(
        "/api/resumes/analyze-direct",
        json={
            "filename": "cv-live.docx",
            "content_base64": base64.b64encode(resume.read_bytes()).decode("ascii"),
            "target_position": "数据分析师",
            "enable_ai": False,
            "stream": True,
        },
    )
    assert created.status_code == 200
    body = created.json()
    assert body.get("stream") is True
    assert body.get("status") == "processing"
    record_id = body["record_id"]

    # 真实环境 POST 会立即返回；TestClient 会同步跑完 BackgroundTasks（含 12s 兜底等待），可能已是 success。
    status = client.get(f"/api/history/{record_id}/status")
    assert status.status_code == 200
    current_status = status.json()["status"]
    assert current_status in {"processing", "success"}

    if current_status == "processing":
        with client.stream("GET", f"/api/history/{record_id}/analysis-live") as stream:
            assert stream.status_code == 200
            text = "".join(stream.iter_text())
        assert "event: done" in text
        assert "已落库" in text or "persisted" in text

    detail = client.get(f"/api/history/{record_id}")
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["status"] == "success"
    assert payload["total_score"] > 0


def test_stream_upload_dispatches_background_fallback(client: TestClient, monkeypatch, tmp_path):
    _register(client)
    dispatched: list[int] = []

    def spy_dispatch(background_tasks, record_id: int) -> None:
        dispatched.append(record_id)

    monkeypatch.setattr("app.api.analysis_routes.dispatch_single_analysis", spy_dispatch)

    resume = tmp_path / "cv-fallback.docx"
    from docx import Document

    doc = Document()
    doc.add_paragraph("张三")
    doc.add_paragraph("Python 数据分析")
    doc.save(resume)

    created = client.post(
        "/api/resumes/analyze-direct",
        json={
            "filename": "cv-fallback.docx",
            "content_base64": base64.b64encode(resume.read_bytes()).decode("ascii"),
            "target_position": "数据分析师",
            "enable_ai": False,
            "stream": True,
        },
    )
    assert created.status_code == 200
    record_id = created.json()["record_id"]
    assert dispatched == [record_id]


def test_direct_target_payload_is_ignored_when_matching_disabled(client: TestClient, tmp_path):
    """岗位名和岗位库 ID 不能在关闭开关时污染通用分析。"""
    _register(client, "target_gate_user")
    from docx import Document

    resume = tmp_path / "new-media-resume.docx"
    doc = Document()
    doc.add_heading("个人简历", level=0)
    doc.add_paragraph("求职者")
    doc.add_paragraph("新媒体专业")
    doc.add_paragraph("参与校园公众号内容编辑与活动宣传")
    doc.save(resume)

    created = client.post(
        "/api/resumes/analyze-direct",
        json={
            "filename": resume.name,
            "content_base64": base64.b64encode(resume.read_bytes()).decode("ascii"),
            "target_position": "嵌入式开发实习生",
            "job_description": "需要 C++、单片机和嵌入式开发经验",
            "job_profile_id": 999999,
            "target_match_enabled": False,
            "enable_ai": False,
            "stream": False,
        },
    )
    assert created.status_code == 200
    record_id = created.json()["record_id"]

    from app.api.platform import process_single_analysis

    process_single_analysis(record_id)
    detail = client.get(f"/api/history/{record_id}")
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["target_position"] == ""
    assert payload["target_position_source"] == "generic"
    assert payload["match_result"]["target_position"] == ""
    assert payload["match_result"]["target_source"] == "generic"
    assert payload["job_market_match"]["recommendation_only"] is True
    assert payload["rewrite_preview"]["target_position"] in {"", "目标岗位"}
    assert all(
        position not in str(payload["rewrite_preview"])
        for position in ("嵌入式开发实习生", "数据分析师", "新媒体运营")
    )
    assert payload["template_recommendations"]["target_position"] == "通用"
