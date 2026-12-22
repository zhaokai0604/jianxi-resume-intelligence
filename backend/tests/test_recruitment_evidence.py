from app.services import recruitment_evidence


def test_recruitment_reads_original_and_never_promotes_bachelor_or_listing(monkeypatch):
    title = "数据处理专员"
    boss = "https://www.zhipin.com/job_detail/123.html"
    official = "https://example.gov.cn/recruit/456"
    employer = "https://careers.example.com/jobs/789"
    mismatch = "https://www.zhipin.com/job_detail/999.html"
    aggregate = "https://www.zhipin.com/web/geek/job"
    ambiguous = "https://example.gov.cn/jobs/456"
    blocked = "https://www.zhipin.com/job_detail/403.html"
    pages = {
        boss: {"status": "ok", "text": f"{title}\n学历要求：大专及以上\n熟悉 SQL"},
        official: {"status": "ok", "text": f"{title}\n学历要求：专科及以上"},
        employer: {"status": "ok", "text": f"{title}\n学历不限", "job_posting": True},
        mismatch: {"status": "ok", "text": f"{title}\n学历要求：本科及以上"},
        aggregate: {"status": "ok", "text": f"{title}\n学历不限"},
        ambiguous: {"status": "ok", "text": f"{title}\n大专及以上\n另一个岗位：本科及以上"},
        blocked: {"status": "unavailable"},
    }
    monkeypatch.setattr(recruitment_evidence, "fetch_public_page", pages.__getitem__)
    items = [{"title": title, "url": url, "snippet": "大专及以上"} for url in
             [aggregate, boss, mismatch, blocked, official, employer, ambiguous]]
    result = recruitment_evidence.verify_recruitment(items, title, "大专")
    checked = {item["url"]: item for item in result["items"]}
    assert result["items"][0]["url"] == official
    assert checked[boss]["education_quote"] == "学历要求：大专及以上"
    assert checked[employer]["verification"] == "education_match"
    assert mismatch not in checked
    assert checked[blocked]["verification"] == checked[ambiguous]["verification"] == "unverified"
    lead = recruitment_evidence.verify_posting(items[0], title, "大专")
    assert lead["verification"] == "unverified"


def test_known_posting_can_show_education_without_assuming_student_degree(monkeypatch):
    monkeypatch.setattr(recruitment_evidence, "fetch_public_page", lambda url: {
        "status": "ok", "text": "数据标注员\n学历要求：本科",
    })
    item = {"title": "数据标注员", "url": "https://www.zhipin.com/job_detail/abc.html"}
    assert recruitment_evidence.verify_posting(item, "数据标注员", "")["verification"] == "education_found"
