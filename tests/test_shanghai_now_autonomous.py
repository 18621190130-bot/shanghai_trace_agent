"""Synthetic evidence tests. No fixture or mock is used by the live experiment."""

from datetime import date, datetime

import pytest

from research.shanghai_now.autonomous import AutonomousExperiment, LIMITS, query_for_gap
from research.shanghai_now.events import Claim, Claims, SHANGHAI, Source
from research.shanghai_now.experiment import known_venue_closure
from research.shanghai_now.providers import BudgetReached, Ledger
from research.shanghai_now.routes import diverse_routes, feasible_slots
from research.shanghai_now.seasonal import SeasonalClaim, audit_observation


DAY = date(2026, 12, 11)
NOW = datetime(2026, 12, 11, 10, tzinfo=SHANGHAI)


def page(url, text, *, published=DAY):
    return Source(url=url, title=text.splitlines()[0], text=text, retrieved_at=NOW,
                  published_on=published, channels=["deepseek_search"], reading="deepseek_fetch")


def cite(source, quote):
    return {"source_id": source.id, "quote": quote}


def seasonal_record(*, published=DAY, text="记者实地看到，示例公园的落羽杉已经转红。", observed=DAY):
    source = page("https://www.shanghai.gov.cn/fixed-landscape-demo",
                  "示例公园\n" + text + "\n每日 08:00-17:00\n免费入园，无需预约\n示例公园12月12日临时闭园",
                  published=published)
    claim = SeasonalClaim.model_validate({
        "name": "示例公园红杉", "landscape": "落羽杉", "venue": {"name": "示例公园", "district": "青浦区", "kind": "area"},
        "observed_on": observed, "access": "scheduled", "state": "viewable",
        "schedule": {"weekly": [{"weekdays": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"],
                                 "opens": "08:00", "closes": "17:00"}], "overrides": {"2026-12-12": []}},
        "admission": {"mode": "free", "reservation": "not_required", "note": "免费入园，无需预约"},
        "citations": {"venue": [cite(source, "示例公园")], "observation": [cite(source, text)],
                      "hours": [cite(source, "每日 08:00-17:00"), cite(source, "示例公园12月12日临时闭园")],
                      "admission": [cite(source, "免费入园，无需预约")]},
    })
    return source, claim


def test_seasonal_observation_without_event_dates_expires_and_honors_closure():
    source, claim = seasonal_record()
    anchor, reasons = audit_observation(claim, {source.id: source}, DAY, NOW)
    assert not reasons
    assert anchor.anchor_role == "seasonal_anchor"
    assert not hasattr(anchor, "dates")
    assert anchor.valid_through == date(2026, 12, 17)
    slots = feasible_slots(anchor, DAY, NOW, offset=20, dwell=60, total=120, preferred=600)
    assert [row["date"] for row in slots] == ["2026-12-11", "2026-12-13", "2026-12-14",
                                              "2026-12-15", "2026-12-16", "2026-12-17"]
    assert known_venue_closure(anchor, source)
    assert not known_venue_closure(anchor, source.model_copy(update={"text": source.text + "\n示例公园12月15日临时闭园"}))


def test_official_regular_hours_and_ungrounded_gate_labels_are_treated_separately():
    source, claim = seasonal_record()
    site = page("https://www.shanghai.gov.cn/fixture-entry", "示例公园\n公园开放时间:08:00-17:00")
    claim.venue.entrance = "东门、南门"
    claim.citations["hours"].append(type(claim.citations["hours"][0])(**cite(site, "公园开放时间:08:00-17:00")))
    anchor, reasons = audit_observation(claim, {s.id: s for s in (source, site)}, DAY, NOW)
    assert not reasons and anchor.venue.kind == "area"
    assert anchor.venue.entrance is None
    # Keeping the Area never asserts a named or walkable entrance. That
    # spatial check remains the responsibility of the map verifier.
    assert anchor.place_id is None


@pytest.mark.parametrize("text,day", [
    ("预计月末会盛放。", DAY), ("往年这个月层林尽染。", DAY),
    ("示例公园目前正常开放。", DAY),
    ("记者实地看到，示例公园的落羽杉已经转红。", date(2026, 11, 30)),
])
def test_retrieval_timestamp_does_not_substitute_for_current_observation(text, day):
    source, claim = seasonal_record(published=day, text=text, observed=day)
    anchor, reasons = audit_observation(claim, {source.id: source}, DAY, NOW)
    assert anchor is None
    assert "missing_or_stale_observation_date" in reasons


def test_gap_queries_retarget_access_and_schedule():
    assert "开放时间" in query_for_gap("west_bund", DAY, ["missing_hours_evidence"], 1)
    dates = query_for_gap("west_bund", DAY, ["missing_dates_evidence"], 1)
    assert "计算万千世界" in dates and "日期 展期 当届" in dates
    query = query_for_gap("seasonal", DAY, ["missing_or_conflicting_access_hours"], 1, "示例公园")
    assert "示例公园" in query and "入" in query
    assert query != query_for_gap("seasonal", DAY, ["missing_or_stale_observation_date"], 2, "示例公园")


def test_real_case_loop_fetches_new_hours_and_resolves_west_bund_gap(monkeypatch):
    monkeypatch.setattr("research.shanghai_now.autonomous.utcnow", lambda: NOW)
    monkeypatch.setattr("research.shanghai_now.experiment.utcnow", lambda: NOW)
    museum = page("https://wbmshanghai.com/fixture-show",
                  "计算万千世界\n地点：西岸美术馆\n2026-11-01至2027-01-11\n展览展示数字图像和工艺。")
    visit = page("https://wbmshanghai.com/fixture-visit",
                 "参观指南\n周二至周日 11:00-18:00（周一闭馆）\n最晚入场17:00\n凭展览门票参观，无需预约")
    source_by_url = {s.url: s for s in (museum, visit)}
    exp = AutonomousExperiment(DAY)
    exp.cases = {"west_bund": {"goal": "展览补查", "rounds": []}}
    queries = []

    def search(query, **kwargs):
        queries.append(query)
        source = visit if "参观指南" in query else museum
        return [{"url": source.url, "title": source.title, "channels": ["deepseek_search"]}]

    def extract(*args, **kwargs):
        payload = args[3]
        ids = {source["source_id"] for source in payload["sources"]}
        claim = Claim(name="计算万千世界", category="exhibition", venue={"name": "西岸美术馆", "district": "徐汇区"},
                      dates={"starts": "2026-11-01", "ends": "2027-01-11"}, features=["数字图像"],
                      citations={"name": [cite(museum, "计算万千世界")],
                                 "venue": [cite(museum, "西岸美术馆")],
                                 "dates": [cite(museum, "2026-11-01至2027-01-11")],
                                 "features": [cite(museum, "展览展示数字图像和工艺。")]})
        if visit.id in ids:
            from research.shanghai_now.events import Schedule, Admission, Citation
            claim.schedule = Schedule(weekly=[{"weekdays": ["周二", "周三", "周四", "周五", "周六", "周日"],
                                               "opens": "11:00", "closes": "18:00", "last_entry": "17:00"}])
            claim.admission = Admission(mode="venue_ticket", note="凭票参观", reservation="not_required")
            claim.citations.update(hours=[Citation(**cite(visit, "周二至周日 11:00-18:00（周一闭馆）\n最晚入场17:00"))],
                                   admission=[Citation(**cite(visit, "凭展览门票参观，无需预约"))])
        return Claims(events=[claim])

    monkeypatch.setattr(exp.web, "search", search)
    monkeypatch.setattr(exp.web, "fetch", lambda lead, **kwargs: source_by_url[lead["url"]])
    monkeypatch.setattr(exp, "structured", extract)
    exp.research()
    assert len(queries) == 2
    first, repair = exp.cases["west_bund"]["rounds"]
    assert set(first["gaps_after"]) == {"missing_hours_evidence", "missing_admission_evidence"}
    assert repair["stage"] == "evidence_gap_search" and repair["new_source_ids"] == [visit.id]
    assert not repair["gaps_after"] and exp.outcomes("west_bund")[0]


def test_phase_budget_cannot_expand_with_a_reason():
    ledger = Ledger(limits=LIMITS)
    for _ in range(15):
        ledger.run("discovery", "search", "fixture", "query", lambda: (None, {}))
    with pytest.raises(BudgetReached, match="hard_budget_search"):
        ledger.run("gap", "search", "fixture", "query", lambda: (None, {}), reason="missing evidence")
    assert ledger.counts["search"] == 15


def test_museum_cap_and_seasonal_reservation_only_apply_to_qualified_routes():
    def route(i, theme, score, museum=False):
        return {"event_id": str(i), "theme": theme, "score": {"total": score}, "museum_exhibit": museum,
                "district": "黄浦区" if museum else "静安区"}
    museums = [route(i, "whats_on", 98 - i, True) for i in range(3)]
    seasonal, festival = route(4, "seasonal", 78), route(5, "festival", 86)
    picked = diverse_routes([*museums, seasonal, festival], 3)
    assert seasonal in picked and sum(row["museum_exhibit"] for row in picked) <= 2
    assert len(diverse_routes(museums, 5)) == 2


def test_autonomous_rejects_legacy_capture_and_cli_materials():
    from scripts.run_shanghai_now import main
    with pytest.raises(ValueError, match="starts empty"):
        AutonomousExperiment(DAY, capture={"schema_version": 1}, replay=True)
    with pytest.raises(SystemExit) as exc:
        main(["autonomous", "--materials", "legacy-sources.json"])
    assert exc.value.code == 2


def test_public_road_has_two_distinct_intersections_and_access_evidence():
    area = "落叶不扫：示例路（甲路—乙路）"
    observation = "示例路的银杏已经转黄"
    access = "请站在人行道上取景"
    source = page("https://www.shanghai.gov.cn/demo", "\n".join([area, observation, access]))
    claim = SeasonalClaim.model_validate({
        "name": "示例路银杏", "landscape": "银杏", "observed_on": DAY, "state": "viewable",
        "venue": {"name": "示例路", "kind": "segment", "district": "青浦区",
                  "segment_endpoints": [["甲路", "乙路"]]},
        "access": "public_path",
        "citations": {k: [cite(source, v)] for k, v in
                      {"venue": area, "observation": observation, "access": access}.items()},
    })
    anchor, reasons = audit_observation(claim, {source.id: source}, DAY, NOW)
    assert not reasons
    assert anchor.venue.segment_endpoints == [("示例路", "甲路"), ("示例路", "乙路")]
    source.text += "临时封闭"
    assert not audit_observation(claim, {source.id: source}, DAY, NOW)[0]
