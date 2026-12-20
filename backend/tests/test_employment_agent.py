from datetime import timedelta
from uuid import uuid4

from app.core.database import SessionLocal
from app.models.employment_agent import EmploymentTurn
from app.services import employment_agent
from app.utils.time import utc_now


def login(client, username="sysadmin", password="Password1"):
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200


def test_conversation_persistence_mcp_and_account_boundary(client, monkeypatch):
    login(client)
    seen = []

    def search(position, region):
        seen.append((position, region))
        return {"status": "ok", "items": [{"title": "公开招聘线索", "url": "https://example.org/job",
                                           "snippet": "职责说明", "type": "公开搜索摘要"}]}

    monkeypatch.setattr(employment_agent, "search_web", search)
    monkeypatch.setattr(employment_agent, "enhance_answer", lambda *_: "")
    conversation_id = client.post("/api/employment/conversations").json()["id"]
    path = f"/api/employment/conversations/{conversation_id}"
    request_key = str(uuid4())
    payload = {"request_key": request_key, "text": "我想投轨道信号检修助理，岗位要求是什么？", "region": "西安"}
    assert client.post(f"{path}/turns", json=payload).status_code == 202
    turn = client.get(path).json()["turns"][0]
    assert turn["status"] == "complete", turn
    assert turn["evidence"]["search_jobs"]["status"] == "insufficient"
    assert turn["evidence"]["search_public_jobs"]["items"][0]["url"] == "https://example.org/job"
    assert seen == [("轨道信号检修助理", "西安")]
    assert client.post(f"{path}/turns", json=payload).json()["id"] == turn["id"]
    client.post("/api/auth/logout")
    assert client.get(path).status_code == 401
    login(client)
    assert client.get(path).json()["turns"][0]["text"] == payload["text"]
    client.post("/api/auth/logout")
    register = client.post("/api/auth/register", json={
        "username": "otherstudent", "password": "Password2", "confirm_password": "Password2",
    })
    assert register.status_code == 200
    assert client.get(path).status_code == 404
    assert client.get("/api/employment/conversations").json() == []


def test_admin_skill_import_enable_and_execute(client, monkeypatch):
    login(client)
    monkeypatch.setattr(employment_agent, "enhance_answer", lambda *_: "")
    preview_path = "/api/employment/skills/preview"
    result = client.post(preview_path, json={"definition": (
        "slug: practice-review\nname: 实训追问\ndescription: 查诊断\n"
        "tools: [read_diagnosis]\ninstructions: 重点补本人任务\n"
    )})
    assert result.status_code == 200, result.text
    draft = result.json()
    assert client.put("/api/employment/skills", json=draft).json()["version"] == 1
    assert client.post(preview_path, json={"definition": "slug: &id test\nname: *id"}).status_code == 422
    conversation_id = client.post("/api/employment/conversations").json()["id"]
    path = f"/api/employment/conversations/{conversation_id}"
    response = client.post(f"{path}/turns", json={
        "request_key": str(uuid4()), "text": "看下实训", "skill": "practice-review",
    })
    assert response.status_code == 202
    turn = client.get(path).json()["turns"][0]
    assert turn["status"] == "complete", turn
    assert set(turn["evidence"]) == {"read_diagnosis"}
    assert "重点补本人任务" in turn["answer"]
    assert client.put("/api/employment/skills", json={**draft, "enabled": False}).json()["version"] == 2
    assert client.post(f"{path}/turns", json={
        "request_key": str(uuid4()), "text": "试下停用技能", "skill": "practice-review",
    }).status_code == 400


def test_interrupted_turn_retries_in_place(client, monkeypatch):
    login(client)
    monkeypatch.setattr(employment_agent, "enhance_answer", lambda *_: "")
    conversation_id = client.post("/api/employment/conversations").json()["id"]
    path = f"/api/employment/conversations/{conversation_id}"
    response = client.post(f"{path}/turns", json={
        "request_key": str(uuid4()), "text": "看一下我的简历", "skill": "resume-review",
    })
    turn_id = response.json()["id"]
    with SessionLocal() as db:
        turn = db.get(EmploymentTurn, turn_id)
        turn.status = "pending"
        turn.updated_at = utc_now() - timedelta(minutes=4)
        db.commit()
    assert client.get(path).json()["turns"][0]["status"] == "interrupted"
    assert client.post(f"{path}/turns/{turn_id}/retry").status_code == 202
    turns = client.get(path).json()["turns"]
    assert len(turns) == 1
    assert turns[0]["status"] == "complete"
