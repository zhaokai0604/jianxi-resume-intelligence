import base64
from datetime import timedelta
from io import BytesIO
from uuid import uuid4

from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from app.core.database import SessionLocal
from app.models.employment_agent import EmploymentTurn
from app.models.entities import AnalysisRecord, User
from app.services import employment_agent, employment_model
from app.services.employment_coaching import update_coaching_facts
from app.services.employment_memory import memory_proposal
from app.services.employment_standards import review_resume
from app.utils.json_tools import dumps, loads
from app.utils.time import utc_now


def login(client, username="sysadmin", password="Password1"):
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200


def test_cross_conversation_checkpoints_restore_edit_and_delete_by_position(client, monkeypatch):
    login(client)
    monkeypatch.setenv("EMPLOYMENT_MODEL_AGENT", "true")
    monkeypatch.setattr(employment_model, "get_ai_runtime_config", lambda: {
        "api_key": "test", "api_url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "model": "qwen-plus",
    })
    monkeypatch.setattr(employment_model, "model_completion", lambda *args: {"content": "可以继续整理你的简历。"})
    with SessionLocal() as db:
        user = db.query(User).filter_by(username="sysadmin").one()
        resume = AnalysisRecord(user_id=user.id, organization_id=user.organization_id, status="success",
                                original_filename="脱敏简历.docx", target_position="Java后端", version_no=2)
        db.add(resume)
        db.commit()
        record_id = resume.id
    base = "/api/employment"

    def conversation():
        return f'{base}/conversations/{client.post(f"{base}/conversations").json()["id"]}'

    def ask(path, text, **fields):
        response = client.post(path + "/turns", json={"text": text, "request_key": str(uuid4()), **fields})
        assert response.status_code == 202, response.text
        turn = client.get(path).json()["turns"][-1]
        assert turn["status"] == "complete", turn
        return turn

    first = conversation()
    saved = ask(first, "我想投Java后端，已经改到项目经历。", record_id=record_id)["checkpoint_saved"]
    assert (saved["position"], saved["record_id"], saved["version_no"], saved["progress"]) == (
        "Java后端", record_id, 2, "已经改到项目经历",
    )
    second = ask(first, "我准备投设备运维，修改进度：待补实训记录", position="Java后端", record_id=record_id)
    assert second["context"]["record_id"] is None
    assert second["checkpoint_saved"]["position"] == "设备运维"
    assert ask(conversation(), "继续上次")["checkpoint_used"]["position"] == "设备运维"
    java_thread = conversation()
    resumed = ask(java_thread, "继续上次的Java后端", position="", record_id=None)
    assert resumed["context"]["record_id"] == record_id and resumed["checkpoint_used"]["progress"] == "已经改到项目经历"
    assert "第 2 版简历" in resumed["answer"]
    url = f'{base}/memories/checkpoints/{saved["id"]}'
    updated = client.put(url, json={"position": "Java后端", "progress": "待核对回归测试证据", "record_id": record_id})
    assert updated.status_code == 200
    assert ask(conversation(), "继续上次的Java后端")["checkpoint_used"]["progress"] == "待核对回归测试证据"
    client.put(f"{base}/memories/settings", json={"enabled": False})
    disabled = ask(conversation(), "继续上次")
    assert "求职记忆已关闭" in disabled["answer"] and disabled["checkpoint_used"] is None
    assert ask(conversation(), "目标岗位：电商运营")["checkpoint_saved"] is None
    client.put(f"{base}/memories/settings", json={"enabled": True})
    assert client.delete(url).status_code == 200
    assert ask(java_thread, "我已经改到技能说明")["checkpoint_saved"] is None
    assert ask(conversation(), "继续上次的Java后端")["checkpoint_used"] is None
    assert [row["position"] for row in client.get(f"{base}/memories").json()["checkpoints"]] == ["设备运维"]
    client.post("/api/auth/logout")
    assert client.post("/api/auth/register", json={
        "username": "checkpointother", "password": "Password2", "confirm_password": "Password2",
    }).status_code in {200, 201}
    assert client.get(f"{base}/memories").json()["checkpoints"] == []
    assert ask(conversation(), "继续上次")["checkpoint_used"] is None


def test_model_can_save_a_grounded_revision_update(client, monkeypatch):
    login(client)
    monkeypatch.setenv("EMPLOYMENT_MODEL_AGENT", "true")
    monkeypatch.setattr(employment_model, "get_ai_runtime_config", lambda: {
        "api_key": "test", "api_url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "model": "qwen-plus",
    })

    def completion(config, messages, tools):
        if messages[-1]["role"] == "tool":
            return {"content": "下次可以从接口异常用例继续。"}
        return {"tool_calls": [{"id": "progress", "type": "function", "function": {
            "name": "remember_revision_progress", "arguments": dumps({
                "position": "软件测试", "progress": "已补写登录用例，接下来补接口异常用例",
                "user_quote": "求职方向是软件测试，登录用例这部分已经写进去了",
            }),
        }}]}

    monkeypatch.setattr(employment_model, "model_completion", completion)
    conversation = client.post("/api/employment/conversations").json()["id"]
    path = f"/api/employment/conversations/{conversation}"
    payload = {"request_key": str(uuid4()), "text": "求职方向是软件测试，登录用例这部分已经写进去了。"}
    assert client.post(f"{path}/turns", json=payload).status_code == 202
    turn = client.get(path).json()["turns"][-1]
    assert turn["checkpoint_saved"]["position"] == "软件测试"
    assert turn["checkpoint_saved"]["progress"] == "已补写登录用例，接下来补接口异常用例"
    assert "remember_revision_progress" not in turn["evidence"]


def test_model_selects_tools_for_document_and_remembers_turn(client, monkeypatch):
    login(client)
    monkeypatch.setenv("EMPLOYMENT_MODEL_AGENT", "true")
    monkeypatch.setattr(employment_model, "get_ai_runtime_config", lambda: {
        "api_key": "test", "api_url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "model": "qwen-plus",
    })
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "sysadmin").one()
        record = AnalysisRecord(user_id=user.id, organization_id=user.organization_id, original_filename="脱敏简历.docx",
                                target_position="软件测试", total_score=86,
                                sections_json=dumps({"projects": ["在门店商城实训中记录3个缺陷，完成回归复测。"]}))
        db.add(record)
        db.commit()
        record_id = record.id
    monkeypatch.setattr(employment_agent, "search_web", lambda *_: {
        "status": "ok", "items": [{"title": "测试岗位公开说明", "url": "https://example.org/position", "snippet": "执行功能测试"}],
    })
    requested_tools = iter([
        ("read_document", {}),
        ("search_public_jobs", {"position": "软件测试"}),
        ("read_diagnosis", {"position": "软件测试", "requirements": "执行功能测试、记录缺陷"}),
        ("export_word", {"title": "岗位对照", "body": "## 下一步\n- 补充实际覆盖的模块"}),
        ("export_xlsx", {"title": "岗位表", "summary": "岗位对照表", "sheets": [
            {"name": "岗位", "columns": ["岗位"], "rows": [["软件测试"]]},
        ]}),
        None,
    ])
    transcripts = []

    def completion(config, messages, tools):
        transcripts.append(list(messages))
        if len(transcripts) == 1:
            assert any(tool["function"]["name"] == "read_document" for tool in tools)
        call = next(requested_tools)
        if call is None:
            return {"content": "已完成岗位对照，请补充本人负责的模块。"}
        name, args = call
        return {"tool_calls": [{"id": name, "type": "function", "function": {"name": name, "arguments": dumps(args)}}]}

    monkeypatch.setattr(employment_model, "model_completion", completion)
    path = f'/api/employment/conversations/{client.post("/api/employment/conversations").json()["id"]}'
    request = {"request_key": str(uuid4()), "text": "阅读文档、联网找岗位并导出 Word 和 Excel。", "record_id": record_id,
               "attachment": {"filename": "岗位.txt", "confirmed_public_or_deidentified": True,
                              "content_base64": base64.b64encode("执行测试\n邮件：sample@example.org".encode()).decode()}}
    assert client.post(f"{path}/turns", json=request).status_code == 202
    first = client.get(path).json()["turns"][0]
    assert first["status"] == "complete", first
    assert first["skill"]["slug"] == "employment-agent"
    assert first["evidence"]["read_diagnosis"]["score"] == 86
    assert "text" not in first["evidence"]["read_document"] and "document" not in first["context"]
    all_inputs = dumps(transcripts)
    assert "在门店商城实训中记录3个缺陷" not in all_inputs and "sample@example.org" not in all_inputs
    word_path = f"{path}/turns/{first['id']}/word"
    assert client.get(f"{path}/turns/{first['id']}/xlsx").status_code == 200
    doc = Document(BytesIO(client.get(word_path).content))
    assert any("补充实际覆盖的模块" in paragraph.text for paragraph in doc.paragraphs)
    assert any("https://example.org/position" in paragraph.text for paragraph in doc.paragraphs)
    assert client.post(f"{path}/turns", json={"request_key": str(uuid4()), "text": "刚才那段怎么展开？"}).status_code == 202
    assert client.get(path).json()["turns"][-1]["status"] == "complete"
    assert any(message["role"] == "assistant" and "补充实际覆盖的模块" in message["content"] for message in transcripts[-1])
    client.post("/api/auth/logout")
    assert client.get(word_path).status_code == 401


def test_model_delivers_editable_office_files_with_page_source(client, monkeypatch):
    login(client)
    monkeypatch.setenv("EMPLOYMENT_MODEL_AGENT", "true")
    monkeypatch.setattr(employment_model, "get_ai_runtime_config", lambda: {
        "api_key": "test", "api_url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "model": "qwen-plus",
    })
    url = "https://example.org/training"
    monkeypatch.setattr(employment_agent, "fetch_public_page", lambda address: {
        "status": "ok", "title": "实训目录", "url": address, "text": "两项公开实训课程"
    })
    actions = iter([
        [("read_public_page", {"url": url})],
        [("export_pptx", "not JSON")],
        [("export_xlsx", {"title": "实训表", "summary": "整理了数据", "sheets": [
            {"name": "清单", "columns": ["项目", "课时"], "rows": [["识别标签", 4], ["=样例文字", 2]]}]}),
         ("export_pptx", {"title": "实训展示", "summary": "整理了展示资料",
                          "slides": [{"title": "课程安排", "points": ["识别标签 4 课时"]}]})],
    ])

    def completion(config, messages, tools):
        for message in messages:
            for call in message.get("tool_calls", []):
                assert isinstance(loads(call["function"]["arguments"], None), dict)
        available = {tool["function"]["name"] for tool in tools}
        calls = []
        for index, (name, args) in enumerate(next(actions)):
            assert name in available
            calls.append({"id": f"{name}-{len(messages)}-{index}", "type": "function",
                          "function": {"name": name, "arguments": args if isinstance(args, str) else dumps(args)}})
        return {"tool_calls": calls}

    monkeypatch.setattr(employment_model, "model_completion", completion)
    path = f'/api/employment/conversations/{client.post("/api/employment/conversations").json()["id"]}'
    assert client.post(f"{path}/turns", json={"request_key": str(uuid4()),
                       "text": f"整理网页 {url}，输出 Excel 和 PPT。"}).status_code == 202
    turn = client.get(path).json()["turns"][0]
    assert turn["status"] == "complete", turn
    assert "text" not in turn["evidence"]["read_public_page"]
    assert "sheets" not in turn["evidence"]["export_xlsx"] and "slides" not in turn["evidence"]["export_pptx"]
    base = f"{path}/turns/{turn['id']}"
    sheet = load_workbook(BytesIO(client.get(f"{base}/xlsx").content))
    assert sheet.active["B2"].value == 4 and sheet.active["A3"].data_type == "s"
    assert sheet["参考来源"]["B2"].value == url
    deck = Presentation(BytesIO(client.get(f"{base}/pptx").content))
    assert len(deck.slides) == 3
    assert any(shape.has_text_frame and "识别标签" in shape.text for shape in deck.slides[1].shapes)
    client.post("/api/auth/logout")
    assert client.get(f"{base}/pptx").status_code == 401


def test_model_reads_multiple_attachments_across_turns(client, monkeypatch):
    login(client)
    monkeypatch.setenv("EMPLOYMENT_MODEL_AGENT", "true")
    monkeypatch.setattr(employment_model, "get_ai_runtime_config", lambda: {
        "api_key": "test", "api_url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "model": "qwen-plus",
    })
    observed = []

    def completion(config, messages, tools):
        if messages[-1]["role"] == "tool":
            observed.append(loads(messages[-1]["content"], {}))
            return {"content": "完成读取"}
        return {"tool_calls": [{"id": "call_document", "type": "function",
                               "function": {"name": "read_document", "arguments": "{}"}}]}

    monkeypatch.setattr(employment_model, "model_completion", completion)
    path = f'/api/employment/conversations/{client.post("/api/employment/conversations").json()["id"]}'

    def attach(name, content):
        return {"filename": name, "content_base64": base64.b64encode(content.encode()).decode(),
                "confirmed_public_or_deidentified": True}

    def ask(**fields):
        response = client.post(f"{path}/turns", json={"request_key": str(uuid4()), "text": "整理这些材料", **fields})
        assert response.status_code == 202
        turn = client.get(path).json()["turns"][-1]
        assert turn["status"] == "complete", turn
        assert turn["skill"]["name"] == "小智"
        assert "documents" not in turn["context"]
        assert "text" not in turn["evidence"]["read_document"]
        return turn["context"]["document_names"]

    assert ask(attachments=[attach("计划.txt", "下午检查标签"), attach("清单.csv", "库存,12")]) == ["计划.txt", "清单.csv"]
    assert ask() == ["计划.txt", "清单.csv"]
    assert "下午检查标签" in observed[-1]["text"] and "库存 | 12" in observed[-1]["text"]
    assert ask(attachments=[attach("清单.csv", "库存,18"), attach("行动.md", "安排下周演示")]) == [
        "计划.txt", "清单.csv", "行动.md"]
    assert "库存 | 18" in observed[-1]["text"] and "库存 | 12" not in observed[-1]["text"]
    assert ask(attachments=[attach("新材料.txt", "完善签收流程")]) == ["清单.csv", "行动.md", "新材料.txt"]


def test_web_search_returns_results_after_progress_and_can_be_disabled(client, monkeypatch):
    login(client)
    monkeypatch.setenv("EMPLOYMENT_MODEL_AGENT", "true")
    monkeypatch.setattr(employment_model, "get_ai_runtime_config", lambda: {
        "api_key": "test", "api_url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "model": "qwen-plus",
    })
    calls = []

    def search(position, region):
        calls.append((position, region))
        return {"status": "ok", "items": [{"title": "公开电商运营岗位", "url": "https://example.org/job",
                                           "snippet": "要求熟悉商品上架、数据复盘。", "type": "公开招聘线索"}]}

    monkeypatch.setattr(employment_agent, "search_web", search)
    sequence = iter(["waiting", "search", "waiting", "answer", "off"])

    def completion(config, messages, tools):
        action = next(sequence)
        names = {tool["function"]["name"] for tool in tools}
        if action == "waiting":
            return {"content": "正在为你搜索杭州地区近期公开的电商运营岗位招聘信息。"}
        if action == "search":
            assert "search_public_jobs" in names
            return {"tool_calls": [{"id": "search_call", "type": "function", "function": {
                "name": "search_public_jobs", "arguments": dumps({"position": "电商运营", "region": "杭州"})}}]}
        if action == "answer":
            return {"content": "公开来源列出商品上架和数据复盘要求。\n模型配置：内部测试参数"}
        assert not (employment_model.WEB_TOOLS & names)
        return {"content": "由于当前系统设置中 `web_enabled` 为 false（联网功能已关闭），无法核实最新岗位。"}

    monkeypatch.setattr(employment_model, "model_completion", completion)
    path = f'/api/employment/conversations/{client.post("/api/employment/conversations").json()["id"]}'
    question = "杭州的电商运营岗位最近在招什么？"
    assert client.post(f"{path}/turns", json={"request_key": str(uuid4()), "text": question, "web_enabled": True}).status_code == 202
    first = client.get(path).json()["turns"][-1]
    assert first["status"] == "complete" and first["answer"] == "公开来源列出商品上架和数据复盘要求。"
    assert calls == [("电商运营", "杭州")]
    assert {"label": "已查找公开招聘资料", "status": "done"} in first["activity"]["steps"]
    assert first["activity"]["steps"][-1] == {"label": "已整理答复", "status": "done"}
    assert client.post(f"{path}/turns", json={"request_key": str(uuid4()), "text": question, "web_enabled": False}).status_code == 202
    second = client.get(path).json()["turns"][-1]
    assert second["context"]["web_enabled"] is False and second["status"] == "complete"
    assert second["answer"] == "由于联网已关闭，无法核实最新岗位。"
    assert not (employment_model.WEB_TOOLS & second["evidence"].keys())
    assert len(calls) == 1


def test_career_orientation_is_not_a_live_vacancy_search(client, monkeypatch):
    login(client)
    monkeypatch.setenv("EMPLOYMENT_MODEL_AGENT", "true")
    monkeypatch.setattr(employment_model, "get_ai_runtime_config", lambda: {
        "api_key": "test", "api_url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "model": "qwen-plus",
    })
    searches = []

    def search(position, region, *args):
        searches.append(position)
        return {"status": "unverified", "items": [], "unavailable_count": 2}

    monkeypatch.setattr(employment_agent, "search_web", search)

    def completion(config, messages, tools):
        names = {tool["function"]["name"] for tool in tools}
        question = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        if "近30天" in question:
            assert "search_public_jobs" in names
            if messages[-1]["role"] != "tool":
                return {"tool_calls": [{"id": "jobs", "type": "function", "function": {
                    "name": "search_public_jobs", "arguments": dumps({"position": "数据标注", "region": "杭州"})}}]}
            return {"content": "暂无核实结果。"}
        assert "search_public_jobs" not in names
        return {"content": "可以考虑数据处理、数据标注和数据运维助理，分别准备 SQL、标注规范和 Linux。"}

    monkeypatch.setattr(employment_model, "model_completion", completion)
    path = f'/api/employment/conversations/{client.post("/api/employment/conversations").json()["id"]}'
    for question in ("我是大数据技术专业，大专毕业后可以从事什么岗位的工作",
                     "帮我查杭州近30天的数据标注招聘"):
        assert client.post(f"{path}/turns", json={"request_key": str(uuid4()), "text": question}).status_code == 202
    turns = client.get(path).json()["turns"]
    assert turns[0]["status"] == "complete" and "数据处理" in turns[0]["answer"]
    assert "search_public_jobs" not in turns[0]["evidence"]
    assert turns[1]["status"] == "complete" and "没有核实到" in turns[1]["answer"]
    assert searches == ["数据标注"]


def test_career_and_recruitment_can_be_asked_together():
    question = "大数据专业可以从事什么岗位的工作，顺便查近期招聘"
    assert employment_model.CAREER_ORIENTATION.search(question)
    assert employment_model.LIVE_RECRUITMENT.search(question)


def test_recruitment_link_requires_verified_posting(client, monkeypatch):
    login(client)
    monkeypatch.setenv("EMPLOYMENT_MODEL_AGENT", "true")
    monkeypatch.setattr(employment_model, "get_ai_runtime_config", lambda: {
        "api_key": "test", "api_url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "model": "qwen-plus",
    })
    url = "https://example.org/jobs/123"
    checked = []
    monkeypatch.setattr(employment_agent, "fetch_public_page", lambda _: {
        "status": "ok", "title": "岗位页面", "url": url, "text": "岗位页面"})

    def verify(items, position, education, **kwargs):
        checked.extend(item["url"] for item in items)
        return {"status": "empty", "items": [], "unavailable_count": 1}

    monkeypatch.setattr(employment_agent, "verify_recruitment", verify)
    calls = iter(("read_public_page", "answer", "search_public_jobs", "answer"))

    def completion(config, messages, tools):
        name = next(calls)
        if name == "answer":
            return {"content": "招聘已确认。"}
        args = {"url": url} if name == "read_public_page" else {"position": "数据标注"}
        return {"tool_calls": [{"id": name, "type": "function", "function": {
            "name": name, "arguments": dumps(args)}}]}

    monkeypatch.setattr(employment_model, "model_completion", completion)
    path = f'/api/employment/conversations/{client.post("/api/employment/conversations").json()["id"]}'
    assert client.post(f"{path}/turns", json={"request_key": str(uuid4()),
                                             "text": f"核对招聘原文的学历和截止时间：{url}"}).status_code == 202
    turn = client.get(path).json()["turns"][-1]
    assert checked == [url]
    assert "没有核实到" in turn["answer"]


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
    markdown = "  ---\r\nname: practice-review\r\ndescription: 查诊断\r\ntools: [read_diagnosis]\r\n---\r\n重点补本人任务"
    preview = client.post(preview_path, json={"definition": markdown})
    assert preview.status_code == 200, preview.text
    assert preview.json()["instructions"] == "重点补本人任务"
    assert client.post(preview_path, json={"definition": " " * 11000 + "---\nname: incomplete"}).status_code == 422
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
    assert fourth["context"]["record_id"] is None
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


def test_confirm_memory_recall_explicit_priority_and_delete_choice(client, monkeypatch):
    login(client)
    monkeypatch.setattr(employment_agent, "search_web", lambda *_: {"status": "empty", "items": []})
    memories = "/api/employment/memories"

    def new_thread():
        return "/api/employment/conversations/" + str(client.post("/api/employment/conversations").json()["id"])

    def ask(path, text, **kwargs):
        response = client.post(path + "/turns", json={"request_key": str(uuid4()), "text": text, **kwargs})
        assert response.status_code == 202, response.text
        return client.get(path).json()["turns"][-1]

    source = new_thread()
    assert client.patch(source, json={"title": "我的求职方向"}).json()["title"] == "我的求职方向"
    proposal = ask(source, "记住目标岗位：软件测试")
    assert proposal["status"] == "complete"
    assert proposal["memory_proposal"] == {"kind": "position", "content": "软件测试"}
    assert client.get(source).json()["title"] == "我的求职方向"
    assert client.get(memories).json()["items"] == []
    confirmed = client.put(memories, json={**proposal["memory_proposal"], "source_turn_id": proposal["id"]})
    assert confirmed.status_code == 200

    work = new_thread()
    recalled = ask(work, "岗位要求有哪些？")
    assert "软件测试" in recalled["answer"]
    assert recalled["memory_used"][0]["kind"] == "position"
    assert not recalled["context"]["position"]
    overridden = ask(work, "我想投设备维修，查岗位要求。")
    assert overridden["context"]["position"] == "设备维修"
    assert overridden["memory_used"] == []
    assert client.put(memories + "/settings", json={"enabled": False}).status_code == 200
    assert ask(new_thread(), "岗位要求有哪些？")["memory_used"] == []
    assert client.put(memories, json={"kind": "region", "content": "西安"}).status_code == 409
    assert client.get(memories).json()["items"]
    client.put(memories + "/settings", json={"enabled": True})

    second = new_thread()
    proposal = ask(second, "记住意向城市：西安")
    city = client.put(memories, json={**proposal["memory_proposal"], "source_turn_id": proposal["id"]})
    assert city.status_code == 200
    assert client.delete(source).status_code == 200
    assert client.get(source).status_code == 404
    assert next(item for item in client.get(memories).json()["items"] if item["kind"] == "position")["source_conversation_id"] is None
    assert client.delete(second + "?remove_memories=true").status_code == 200
    assert [item["kind"] for item in client.get(memories).json()["items"]] == ["position"]
    assert client.delete(memories).json()["deleted"] == 1
    assert ask(new_thread(), "岗位要求有哪些？")["memory_used"] == []


def test_memory_and_conversation_removal_are_account_scoped(client):
    login(client)
    base = "/api/employment"
    path = base + "/conversations/" + str(client.post(base + "/conversations").json()["id"])
    proposed = client.post(path + "/turns", json={"request_key": str(uuid4()), "text": "记住意向城市：西安"})
    memory = client.put(base + "/memories", json={
        "kind": "region", "content": "西安", "source_turn_id": proposed.json()["id"],
    }).json()
    assert client.put(base + "/memories", json={"kind": "experience", "content": "电话：13800000000"}).status_code == 400
    client.post("/api/auth/logout")
    assert client.post("/api/auth/register", json={
        "username": "memoryother", "password": "Password2", "confirm_password": "Password2",
    }).status_code == 200
    assert client.delete(path).status_code == 404
    assert client.delete(f'{base}/memories/{memory["id"]}').status_code == 404
    assert client.get(base + "/memories").json()["items"] == []
    client.post("/api/auth/logout")
    login(client)
    assert client.delete(path).status_code == 200
    assert not employment_agent.persist_turn(proposed.json()["id"], 1, {"answer": "late response"})


def test_compound_memory_splits_into_confirmable_items():
    assert memory_proposal("记住我优先考虑西安的设备维修实习") == [
        {"kind": "region", "content": "西安"},
        {"kind": "position", "content": "设备维修"},
        {"kind": "stage", "content": "实习"},
    ]


def test_conversation_reassesses_same_job_and_original_weights(client, monkeypatch):
    login(client)

    def encoded_resume(project_lines):
        doc = Document()
        for line in [
            "个人简历", "匿名学生  邮箱 student@example.org", "求职意向：软件测试",
            "教育经历", "2023.09—2026.06 某高职院校 软件技术 专科", "项目经历", *project_lines,
            "技能证书", "熟悉 SQL 与 Linux 常用命令，接触过 Postman。",
        ]:
            doc.add_paragraph(line)
        stream = BytesIO()
        doc.save(stream)
        return base64.b64encode(stream.getvalue()).decode()

    baseline = client.post("/api/resumes/analyze-direct", json={
        "filename": "脱敏原版简历.docx", "content_base64": encoded_resume(["参与商城系统实训，负责系统测试。"]),
        "target_position": "软件测试", "job_description": "需要功能测试、SQL、Postman 接口测试和缺陷记录。",
        "target_match_enabled": True, "enable_ai": False,
    })
    assert baseline.status_code == 200, baseline.text
    base_id = baseline.json()["record_id"]
    with SessionLocal() as db:
        base = db.get(AnalysisRecord, base_id)
        assert base.status == "success"
        raw_basis = loads(base.sections_json, {})["_evaluation_basis"]
    assert raw_basis["weights"]["experience_match"] > 0
    monkeypatch.setattr("app.services.score_engine.resolve_weights", lambda _: (_ for _ in ()).throw(
        AssertionError("复评必须直接使用原记录权重")
    ))
    thread = "/api/employment/conversations/" + str(client.post("/api/employment/conversations").json()["id"])
    payload = {
        "request_key": str(uuid4()), "base_record_id": base_id, "filename": "脱敏修订版简历.docx",
        "content_base64": encoded_resume([
            "使用 Postman 测试商城登录和下单接口，编写了12条测试用例。",
            "记录3个缺陷，与同学确认原因后完成回归复测，形成测试报告。",
        ]),
    }
    response = client.post(thread + "/reassessments", json=payload)
    assert response.status_code == 202, response.text
    turn = client.get(thread).json()["turns"][0]
    assert turn["status"] == "complete", turn
    result = turn["reassessment"]
    assert result["before_id"] == base_id and result["position"] == "软件测试"
    assert result["used_original_weights"] and result["after_version"] == 2
    assert result["role_review"]["profile"] == "software-testing"
    assert all(row["before_level"] for row in result["role_review"]["rows"])
    assert any("Postman" in change["after"] for change in result["changes"])
    assert any(item["reasons"] and item["delta"] for item in result["dimensions"])
    assert turn["context"]["record_id"] == result["after_id"]
    assert turn["checkpoint_saved"]["record_id"] == result["after_id"]
    assert turn["checkpoint_saved"]["version_no"] == 2
    assert turn["checkpoint_saved"]["progress"] == "已完成第 2 版简历复评"
    with SessionLocal() as db:
        revision = db.get(AnalysisRecord, result["after_id"])
        assert revision.parent_record_id == base_id and revision.root_record_id == base_id
        assert loads(revision.sections_json, {})["_evaluation_basis"] == raw_basis
    replay = client.post(thread + "/reassessments", json=payload)
    assert replay.json()["id"] == turn["id"]
    assert len(client.get(thread).json()["turns"]) == 1


def test_public_guidance_covers_three_roles_and_keeps_unlisted_roles_open(client, monkeypatch):
    login(client)
    monkeypatch.setattr(employment_agent, "search_web", lambda *_: {"status": "empty", "items": []})
    cases = (
        ("软件测试", "software-testing", "编写登录模块测试用例并提交测试报告。", "onetonline.org"),
        ("设备运维", "equipment-maintenance", "使用万用表完成设备点检并填写点检表。", "mohrss.gov.cn"),
        ("电商运营", "ecommerce-operations", "完成商品上架并交付商品页。", "mohrss.gov.cn"),
        ("冷链配送助理", "general", "使用温度记录仪核对冷链交接并归档点检表。", ""),
    )
    for position, profile, evidence, domain in cases:
        with SessionLocal() as db:
            user = db.query(User).filter(User.username == "sysadmin").one()
            row = AnalysisRecord(user_id=user.id, organization_id=user.organization_id,
                                 original_filename="合成简历.docx", target_position=position,
                                 job_description="冷链交接" if profile == "general" else "",
                                 sections_json=dumps({"projects": [evidence], "skills": ["暂无相关职业技能证书"]}))
            db.add(row)
            db.commit()
            record_id = row.id
        path = f'/api/employment/conversations/{client.post("/api/employment/conversations").json()["id"]}'
        message = "请诊断我的简历并指出还需要补的证据。"
        if profile == "general":
            message += "招聘要求：冷链交接、温度记录。"
        posted = client.post(path + "/turns", json={"request_key": str(uuid4()), "text": message,
                                                   "record_id": record_id, "position": position})
        assert posted.status_code == 202
        turn = client.get(path).json()["turns"][0]
        result = turn["evidence"]["read_diagnosis"]["role_review"]
        assert result["profile"] == profile
        assert any(entry["excerpt"] == evidence for entry in result["rows"])
        assert all(entry["question"] and entry["suggestion"] for entry in result["rows"])
        assert next(entry for entry in result["rows"] if entry["key"] == "certificate")["level"] == "待补充"
        if domain:
            assert any(domain in entry["source"]["url"] for entry in result["rows"])
        else:
            assert any(entry["requirement"] == "冷链交接" for entry in result["rows"])
    generic = review_resume("新工种", {}, web=[{"title": "新工种", "type": "相关岗位资料"}])
    assert generic["profile"] == "general" and all(row["level"] == "待补充" for row in generic["rows"])


def test_model_completion_streams_content_and_tool_calls(monkeypatch):
    class FakeResponse:
        headers = {"content-type": "text/event-stream"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def raise_for_status(self):
            return None

        def iter_lines(self, decode_unicode=False):
            frames = [
                b'data: {"choices":[{"delta":{"content":"\xe4\xbd\xa0\xe5\xa5\xbd"}}]}',
                b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"read_diag","arguments":"{\\"pos"}}]}}]}',
                b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"name":"nosis","arguments":"ition\\":\\"test\\"}"}}]}}]}',
                b"data: [DONE]",
            ]
            yield from frames

    captured = {}

    class FakeSession:
        def post(self, url, headers=None, json=None, timeout=None, stream=None):
            captured.update(url=url, json=json, timeout=timeout, stream=stream)
            return FakeResponse()

    monkeypatch.setattr(employment_model, "get_ai_session", lambda: FakeSession())
    result = employment_model.model_completion(
        {"api_url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions", "api_key": "k", "model": "qwen-plus"},
        [{"role": "user", "content": "hi"}],
        [{"type": "function", "function": {"name": "read_diagnosis"}}],
    )
    assert captured["stream"] is True and captured["json"]["enable_thinking"] is False
    assert result["content"] == "你好"
    assert result["tool_calls"][0]["function"]["name"] == "read_diagnosis"
    assert loads(result["tool_calls"][0]["function"]["arguments"], {}) == {"position": "test"}


def test_model_keeps_resume_on_position_switch_when_asking_about_resume(client, monkeypatch):
    login(client)
    monkeypatch.setenv("EMPLOYMENT_MODEL_AGENT", "true")
    monkeypatch.setattr(employment_model, "get_ai_runtime_config", lambda: {
        "api_key": "test", "api_url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "model": "qwen-plus",
    })
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "sysadmin").one()
        resume = AnalysisRecord(
            user_id=user.id, organization_id=user.organization_id, status="success",
            original_filename="脱敏简历.docx", target_position="软件测试", total_score=84,
            sections_json=dumps({"education": ["2023-2026 专科 软件技术"], "skills": ["熟悉 SQL 和 Vue"]}),
        )
        db.add(resume)
        db.commit()
        record_id = resume.id

    seen_tools = []

    def completion(config, messages, tools):
        if messages[-1]["role"] == "tool":
            seen_tools.append(loads(messages[-1]["content"], {}))
            return {"content": "已结合你的简历给出建议。"}
        return {"tool_calls": [{"id": "diag", "type": "function", "function": {"name": "read_diagnosis", "arguments": "{}"}}]}

    monkeypatch.setattr(employment_model, "model_completion", completion)
    path = f'/api/employment/conversations/{client.post("/api/employment/conversations").json()["id"]}'
    first = client.post(f"{path}/turns", json={
        "request_key": str(uuid4()), "text": "帮我看看简历有什么问题", "record_id": record_id, "position": "软件测试",
    })
    assert first.status_code == 202
    assert client.get(path).json()["turns"][-1]["status"] == "complete"
    assert seen_tools[-1]["score"] == 84 and "Vue" in seen_tools[-1]["external"]["recognized_skill_terms"]

    second = client.post(f"{path}/turns", json={
        "request_key": str(uuid4()), "text": "我想投前端开发，根据我的简历怎么改？", "record_id": record_id, "position": "软件测试",
    })
    assert second.status_code == 202
    turn = client.get(path).json()["turns"][-1]
    assert turn["status"] == "complete" and turn["context"]["record_id"] == record_id
    assert turn["context"]["position"] == "前端开发"
