from datetime import timedelta
from uuid import uuid4

from app.core.database import SessionLocal
from app.models.employment_agent import EmploymentTurn
from app.models.entities import AnalysisRecord, User
from app.services import employment_agent
from app.services.employment_coaching import update_coaching_facts
from app.utils.json_tools import dumps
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


def test_resume_coaching_uses_student_evidence_then_switches_job(client, monkeypatch):
    login(client)
    original = "商城系统课程实训：参与软件项目开发，负责系统测试。"
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "sysadmin").one()
        record = AnalysisRecord(user_id=user.id, organization_id=user.organization_id,
                                original_filename="脱敏简历.docx", target_position="软件测试",
                                sections_json=dumps({"projects": [original]}))
        db.add(record)
        db.commit()
        record_id = record.id
    searched = []

    def search(position, region):
        searched.append((position, region))
        return {"status": "ok", "items": [{"title": "西安轨道交通招聘", "url": "https://example.org/jobs",
                                           "snippet": "", "type": "公开搜索来源"}]}

    monkeypatch.setattr(employment_agent, "search_web", search)
    path = f'/api/employment/conversations/{client.post("/api/employment/conversations").json()["id"]}'

    def ask(message, **extras):
        response = client.post(f"{path}/turns", json={"request_key": str(uuid4()), "text": message, **extras})
        assert response.status_code == 202
        turn = client.get(path).json()["turns"][-1]
        assert turn["status"] == "complete"
        return turn

    first = ask("请针对软件测试岗读我的简历，给修改建议。", record_id=record_id, position="软件测试")
    assert first["skill"]["slug"] == "resume-review"
    assert original in first["answer"] and "追问" in first["answer"]
    second = ask("我用Postman测了登录和下单接口，编写了12条测试用例。")
    assert second["skill"]["slug"] == "resume-review"
    assert "12条测试用例" in second["answer"] and "追问" in second["answer"]
    third = ask("还记录了3个缺陷并完成了回归复测。把上面补充的内容合成一条。")
    assert all(term in third["answer"] for term in ("建议表述", "Postman", "12条测试用例", "3个缺陷", "回归复测"))
    fourth = ask("我想投轨道信号检修助理，帮我查招聘要求", region="西安")
    assert fourth["skill"]["slug"] == "job-search"
    assert fourth["context"]["record_id"] == record_id
    assert fourth["context"]["position"] == "轨道信号检修助理"
    assert ("轨道信号检修助理", "西安") in searched
    assert fourth["evidence"]["search_public_jobs"]["items"][0]["url"] == "https://example.org/jobs"
    assert len(client.get(path).json()["turns"]) == 4


def test_coaching_ignores_hypothetical_experience_and_applies_explicit_count_correction():
    facts, changed = update_coaching_facts(
        "不是12条，是10条。假设我记录了8个缺陷。还没有做回归。",
        ["编写了12条测试用例"],
    )
    assert facts == changed == ["编写了10条测试用例"]
    assert not employment_agent.useful_search_title("信号检修助理题库含答案")
    assert not employment_agent.useful_search_title("西安信号完整性工程师招聘", "轨道信号检修助理")
    assert employment_agent.useful_search_title("城市轨道交通信号检修职业技能等级标准", "轨道信号检修助理")
    assert employment_agent.public_source_type("城市轨道交通信号检修职业技能等级标准") == "职业标准资料"
