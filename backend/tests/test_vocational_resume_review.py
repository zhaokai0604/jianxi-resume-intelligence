from types import SimpleNamespace

import pytest
from docx import Document

from app.services.analysis_pipeline import run_analysis_pipeline
from app.services.report import generate_docx_report, generate_rewrite_report


def _write_document(path, lines):
    document = Document()
    for line in lines:
        document.add_paragraph(line)
    document.save(path)


@pytest.mark.parametrize("heading", ["技能证书", "资格证书"])
def test_resume_section_heading_is_not_a_document_title(heading):
    from app.services.document_ingest import validate_resume_document

    validate_resume_document(
        {"raw_text": f"{heading}\n教育经历：某职业学院计算机专业\n项目经历：完成数据清洗和分析"},
        {"education": ["某职业学院"], "projects": ["数据清洗"], "skills": ["SQL"]},
    )


def test_disguised_report_is_rejected_before_scoring(tmp_path, monkeypatch):
    resume = tmp_path / "个人简历.docx"
    _write_document(resume, ["设备维修项目报告", "项目经历：维修一台数控车床，完成故障诊断和系统调试。", "设备经班组复检后交付。"])

    def unexpected_match(*args, **kwargs):
        pytest.fail("非简历文档不应进入岗位检索")

    monkeypatch.setattr("app.services.analysis_pipeline.select_job_for_resume", unexpected_match)
    with pytest.raises(ValueError, match="请上传个人求职简历"):
        run_analysis_pipeline(resume, "", "", False)


@pytest.mark.parametrize("cover", ["校园数字技能节活动策划案", "校园数字技能节"])
def test_event_plan_never_reaches_scoring(tmp_path, monkeypatch, cover):
    path = tmp_path / "求职简历.docx"
    _write_document(path, [
        "某职业技术学院", cover, "联系人：测试同学",
        "教育经历：大数据技术专业参赛团队", "项目经历：展示数据清洗与可视化",
        "专业技能：Excel、Python、SQL", "一、活动背景：展示课程成果",
        "二、活动流程：签到、演示、评审", "三、经费预算：布置与材料",
    ])
    monkeypatch.setattr("app.services.analysis_pipeline.analyze_resume",
                        lambda *args, **kwargs: pytest.fail("策划案进入了评分"))
    with pytest.raises(ValueError, match="请上传个人求职简历"):
        run_analysis_pipeline(path, "", "", False)


def test_vocational_resume_without_numbers_scores_on_evidence_and_exports_comparison(tmp_path, monkeypatch):
    resume = tmp_path / "实训经历.docx"
    _write_document(resume, [
        "个人简历",
        "姓名：测试学生",
        "求职意向：数控加工操作员",
        "教育经历：某职业技术学院 数控技术专业",
        "专业技能：数控车床、机械识图、千分尺、尺寸检测",
        "实训项目：轴类零件加工",
        "操作数控车床完成轴类零件加工，按机械识图要求调试工装并交付试件。",
        "使用千分尺做尺寸检测，形成检测记录并通过验收。",
        "与质检员核对尺寸公差，向下一班组交接工装和检验记录。",
        "自我评价：沟通能力很强，工作态度良好。",
    ])
    monkeypatch.setenv("USE_SEMANTIC_MATCH", "true")
    monkeypatch.setenv("USE_SEMANTIC_MODEL", "false")
    monkeypatch.setattr("app.services.analysis_pipeline.select_job_for_resume", lambda *args: {
        "matched": True,
        "target_position": "数字化运营",
        "job_description": "自媒体策划",
    })
    result = run_analysis_pipeline(resume, "数控加工操作员", "数控车床、机械识图、千分尺、尺寸检测", False)["result"]
    assert result["total_score"] >= 85
    assert result["target_position"] == "数控加工操作员"
    assert result["job_market_match"]["adopted_as_target"] is False
    assert result["match_result"]["match_backend"] == "rules_fallback"
    assert result["match_result"]["semantic"]["backend"].startswith("jieba_tf_cosine")
    assert result["weights_used"]["experience_match"] + result["weights_used"]["job_match"] == 0.70
    assert result["weights_used"]["format_standardization"] == 0.03
    assert result["evidence"]["metric_line_count"] == 0
    assert result["evidence"]["hard_skill_evidence"]
    assert result["evidence"]["soft_skill_evidence"]
    assert not {"internship", "projects", "skills"} & set(result["missing_sections"])
    generic = run_analysis_pipeline(resume, "", "", False)["result"]
    assert "job_match" not in generic["scores"]
    assert generic["total_score"] >= 85

    report_path = tmp_path / "分析报告.docx"
    generate_docx_report(report_path, resume.name, result)
    monkeypatch.setattr("app.services.report.settings", SimpleNamespace(reports_dir=tmp_path))
    rewrite_path = generate_rewrite_report(1, resume.name, result["rewrite_preview"])
    advice_doc = Document(rewrite_path)
    advice_text = "\n".join(p.text for p in advice_doc.paragraphs)
    assert "诊断报告与建议" in advice_text
    assert "实习与实践量化建议" not in advice_text
    assert "优化稿正文" not in advice_text
    assert "沟通能力很强" not in advice_text
    for path in (report_path, rewrite_path):
        comparison = Document(path).tables[-1]
        assert [cell.text for cell in comparison.rows[0].cells] == ["修改前的语句", "修改后的建议"]
        assert any("沟通能力很强" in row.cells[0].text and "删除空泛评价" in row.cells[1].text for row in comparison.rows[1:])
