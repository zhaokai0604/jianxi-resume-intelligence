from app.services.optimized_resume import attach_optimized_resume, build_optimized_resume
from app.services.score_engine import build_evidence, score_resume
from app.services.skill_graph import build_skill_graph_hints, load_skill_graph


def test_vocational_guidance_distinguishes_existing_evidence_from_missing():
    result = build_optimized_resume(
        {
            "internship": ["负责设备检查与调试"],
            "skills": ["熟悉PLC编程"],
            "awards": ["取得电工证"],
        },
        [],
    )
    guidance = {item["section"]: item["advice"] for item in result["vocational_guidance"]}
    assert "本人分工" in guidance["实习实训"]
    assert "如做过" in guidance["项目经历"]
    assert "等级" in guidance["技能证书"]
    assert "设备实训" in next(item["advice"] for item in result["diffs"] if item["original"] == "熟悉PLC编程")
    assert "证书全称" in next(item["advice"] for item in result["diffs"] if item["original"] == "取得电工证")


def test_comparison_excludes_cosmetic_edits_and_adds_specific_detail_questions():
    result = build_optimized_resume(
        {
            "projects": [
                "• 使用Python和MySQL完成数据处理，参与数据清洗和统计分析。",
                "• 对登录、商品发布、订单管理等功能进行检查，发现问题后反馈给组员。",
            ],
            "skills": ["• 熟悉Python基础语法，能够编写简单程序。"],
            "awards": ["• 获校级优秀学生干部荣誉，取得计算机一级证书。"],
        },
        [{"original": "熟悉Python基础语法，能够编写简单程序。", "suggested": "熟悉Python基础语法，能够编写简单程序。"}],
    )
    assert result["sections"]["projects"][0] == "参与数据清洗和统计分析，使用Python和MySQL完成数据处理。"
    assert "反馈给小组成员" in result["sections"]["projects"][1]
    assert result["sections"]["skills"] == ["Python基础语法：可编写简单程序。"]
    assert result["sections"]["awards"] == ["校级优秀学生干部；计算机一级证书。"]
    assert any("清洗方法" in item.get("advice", "") for item in result["diffs"])
    assert any("测试用例" in item.get("advice", "") for item in result["diffs"])


def test_optimized_resume_omits_academic_details_and_keeps_practical_facts():
    result = build_optimized_resume(
        {
            "education": ["某职业学院 机电一体化，学分：120", "GPA：3.8"],
            "projects": ["本人负责了电气接线与设备调试"],
            "summary": ["沟通能力很强，工作态度良好"],
        },
        [],
    )
    assert result["sections"]["education"] == ["某职业学院 机电一体化"]
    assert result["sections"]["projects"] == ["负责电气接线与设备调试"]
    assert not result["sections"]["summary"]
    assert any(item["change_type"] == "remove" for item in result["diffs"])


def test_skill_graph_loads_and_hints_parent_skill():
    graph = load_skill_graph()
    assert graph.get("by_id")
    hints = build_skill_graph_hints(
        "熟悉 Python 与 pandas 数据处理",
        matched_keywords=["Python"],
        missing_keywords=["SQL"],
        target_position="数据分析师",
    )
    assert hints["hit_skills"]
    assert any(item["type"] == "parent_skill" for item in hints["hints"]) or any(
        item["type"] == "missing_keyword" for item in hints["hints"]
    )


def test_build_optimized_resume_replaces_lines():
    sections = {
        "projects": ["参与数据分析项目，负责数据清洗"],
        "skills": ["Python"],
    }
    items = [
        {
            "section": "经历",
            "original": "参与数据分析项目，负责数据清洗",
            "suggested": "【数据分析师】负责数据清洗：使用 Python 推进核心任务，在 __ 周期内完成 __ 项交付",
            "focus": "STAR",
        }
    ]
    optimized = build_optimized_resume(
        sections,
        items,
        target_position="数据分析师",
        skill_hints=[
            {
                "type": "parent_skill",
                "hit_skill": "Python",
                "suggest_skill": "数据分析",
                "message": "建议补充数据分析",
            }
        ],
    )
    assert optimized["sections"]["projects"] == ["在数据分析项目中负责数据清洗"]
    assert not optimized["sections"].get("skills") == ["数据分析"]
    assert "数据分析师" in optimized["document_text"]
    assert any("数据清洗" in line for line in optimized["sections"]["projects"])


def test_attach_optimized_resume_on_preview():
    preview = attach_optimized_resume(
        {
            "summary": "测试",
            "items": [
                {
                    "section": "经历",
                    "original": "参与了项目",
                    "suggested": "负责项目落地并产出 __ 份报告",
                    "focus": "量化",
                }
            ],
            "target_position": "产品经理",
            "mode": "offline_star",
        },
        {"projects": ["参与了项目"]},
    )
    assert "optimized_resume" in preview
    assert preview["optimized_resume"]["diffs"]


def test_low_snr_evidence_and_penalty():
    parsed = {
        "raw_text": "实习经历\n参与了很多项目，比较熟悉相关业务\n教育背景\n某大学 本科",
        "sections": {
            "education": ["某大学 本科"],
            "internship": ["参与了很多项目，比较熟悉相关业务"],
            "projects": [],
            "skills": ["沟通"],
            "basic_info": ["张三"],
        },
        "detected_keywords": [],
        "parse_quality": "medium",
        "parse_warnings": [],
    }
    evidence = build_evidence(parsed["sections"], parsed["raw_text"])
    assert evidence["low_snr_zones"]
    assert evidence["evidence_confidence"] < 0.7
    scored = score_resume(parsed, "数据分析师", "需要 Python SQL")
    assert "low_snr_zones" in scored
    assert "evidence_confidence" in scored
