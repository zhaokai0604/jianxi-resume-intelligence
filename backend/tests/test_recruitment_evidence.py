from datetime import datetime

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
    assert blocked not in checked and result["unavailable_count"] == 1
    assert checked[ambiguous]["verification"] == "unverified"
    assert checked[boss]["recruitment_status"] == "pending"
    lead = recruitment_evidence.verify_posting(items[0], title, "大专")
    assert lead["verification"] == "unverified"


def test_known_posting_can_show_education_without_assuming_student_degree(monkeypatch):
    monkeypatch.setattr(recruitment_evidence, "fetch_public_page", lambda url: {
        "status": "ok", "text": "数据标注员\n学历要求：本科",
    })
    item = {"title": "数据标注员", "url": "https://www.zhipin.com/job_detail/abc.html"}
    assert recruitment_evidence.verify_posting(item, "数据标注员", "")["verification"] == "education_found"


def test_recruitment_verifies_freshness_and_filters_expired_originals(monkeypatch):
    now = datetime(2026, 12, 22, 15, tzinfo=recruitment_evidence.CHINA_TIME)
    assert recruitment_evidence.recruitment_window(now)[0].isoformat() == "2026-11-23"
    official = "https://example.gov.cn/recruit/fresh"
    boss = "https://www.zhipin.com/job_detail/fresh.html"
    expired = "https://example.gov.cn/recruit/closed"
    stale = "https://example.gov.cn/recruit/older"
    stale_without_status = "https://example.gov.cn/recruit/older-no-status"
    future_window = "https://example.gov.cn/recruit/upcoming"
    lines = "杭州数据标注员\n学历要求：大专及以上"
    pages = {
        official: {"status": "ok", "text": lines + "\n发布日期：2026年12月20日\n报名截止2026年12月26日 17:30"},
        boss: {"status": "ok", "text": lines, "posting": {
            "title": "数据标注员", "datePosted": "2026-11-23", "validThrough": "2026-12-23T09:00:00+08:00",
        }},
        expired: {"status": "ok", "text": lines + "\n发布日期：2026-12-15\n截止日期：2026-12-22 14:59"},
        stale: {"status": "ok", "text": lines + "\n发布时间：2026-11-22\n招聘状态：在招"},
        stale_without_status: {"status": "ok", "text": lines + "\n发布时间：2026-11-22"},
        future_window: {"status": "ok", "text": lines + "\n发布时间：2026-12-22\n报名时间：2026-12-25至2027-01-12"},
    }
    monkeypatch.setattr(recruitment_evidence, "fetch_public_page", pages.__getitem__)
    items = [{"title": "数据标注员", "url": url, "checked_at": "2026-12-22"}
             for url in [stale, expired, boss, official, future_window, stale_without_status]]
    result = recruitment_evidence.verify_recruitment(items, "数据标注员", "大专", region="杭州", now=now)
    assert [item["url"] for item in result["items"][:2]] == [official, boss]
    assert result["closed_count"] == 1
    checked = {item["url"]: item for item in result["items"]}
    assert checked[official]["published_at"] == "2026-12-20"
    assert checked[official]["application_deadline"] == "2026-12-26T17:30+08:00"
    assert checked[boss]["recruitment_status"] == "open"
    assert checked[stale]["freshness"] == "older" and checked[stale]["recruitment_status"] == "pending"
    assert stale_without_status not in checked
    assert checked[future_window]["recruitment_status"] == "pending"


def test_page_metadata_only_uses_one_structured_job():
    from app.services.employment_web import posting_metadata

    node = '{"@type":"JobPosting","title":"杭州数据标注员","datePosted":"2026-12-20","validThrough":"2026-12-27"}'
    page = f'<script type="application/ld+json">{{"@graph":[{{"@type":"Organization"}},{node}]}}</script>'
    assert posting_metadata(page)["datePosted"] == "2026-12-20"
    assert posting_metadata(page + page) is None


def test_refresh_date_is_not_publication_and_conflicting_education_is_rejected(monkeypatch):
    intern = "https://www.shixiseng.com/intern/inn_123"
    school = "https://example.edu.cn/module/position_details/id-42"
    pages = {
        intern: {"status": "ok", "title": "数据标注/AI训练师（实习）", "text":
                 "数据标注/AI训练师（实习）\n2026-12-18 14:46:39 刷新\n杭州\n"
                 "任职要求：学历门槛宽松，中专、大专、应届生、实习生均可。\n截止日期：2027-01-18"},
        school: {"status": "ok", "title": "杭州数据标注员", "text":
                 "杭州数据标注员\n学历要求：本科\n2026/12/21 发布于用人单位\n"
                 "任职要求：大专及以上学历"},
    }
    monkeypatch.setattr(recruitment_evidence, "fetch_public_page", pages.__getitem__)
    now = datetime(2026, 12, 22, 15, tzinfo=recruitment_evidence.CHINA_TIME)
    result = recruitment_evidence.verify_posting({"url": intern}, "数据标注员", "大专", region="杭州", now=now)
    assert result["published_at"] is None
    assert result["application_deadline"] == "2027-01-18"
    assert result["verification"] == "education_match"
    assert result["recruitment_status"] == "pending"
    assert recruitment_evidence.verify_posting({"url": school}, "数据标注员", "大专", now=now)[
        "verification"
    ] == "education_mismatch"
