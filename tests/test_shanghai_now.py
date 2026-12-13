"""Fixed event and walking records exercise the research acceptance gates."""

from datetime import date, datetime
import json

import pytest

from research.shanghai_now.events import Claim, SHANGHAI, Source, date_mentions, reconcile, source_url
from research.shanghai_now.experiment import Experiment
from research.shanghai_now.providers import BudgetReached, ExperimentMaps, Ledger, ProviderError, publication
from research.shanghai_now.report import render
from research.shanghai_now.routes import Draft, PlacePool, exact_rows, feasible_slots, fit_half_day, public_companion, validate_draft


BASE = date(2026, 12, 28)
NOW = datetime(2026, 12, 28, 10, tzinfo=SHANGHAI)
ANCHOR = "amap:fixture-entrance"


def records(name="冬日造物展", begins="2026-12-28", ends="2027-01-05", url="https://wbmshanghai.com/test",
            hours="周二至周日 11:00-18:00，17:00停止入场（周一闭馆）", last_entry="17:00"):
    text = {
        "name": name, "venue": "沪迹试验馆北门",
        "dates": f"展期 {begins} 至 {ends}", "hours": hours,
        "admission": "凭门票入场，无需提前预约",
        "features": "以机械织物和数字图案展现制作过程",
    }
    source = Source(url=url, title=name, text="\n".join(text.values()), retrieved_at=NOW,
                    channels=["manual_public"], reading="manual_excerpt")
    claim = Claim(name=name, category="exhibition", venue={"name": "沪迹试验馆", "district": "徐汇区",
                                                         "entrance": "北门"},
                  dates={"starts": begins, "ends": ends},
                  schedule={"weekly": [{"weekdays": [1, 2, 3, 4, 5, 6], "opens": "11:00", "closes": "18:00",
                                        "last_entry": last_entry}]},
                  admission={"mode": "paid_ticket", "note": text["admission"], "reservation": "not_required"},
                  features=[text["features"]],
                  citations={field: [{"source_id": source.id, "quote": quote}] for field, quote in text.items()})
    return claim, source


def event_from(claim, source):
    events, failures = reconcile([claim], {source.id: source}, BASE, NOW)
    assert not failures, failures
    return events[0]


def draft_for(ids):
    return Draft.model_validate({
        "title_zh": "冬日造物路线", "title_en": "Winter Making",
        "description": "先沿河流查看城市结构，再去展览观察其中的纹样与材料，最后在街巷回望。",
        "preferred_start": "14:00",
        "stops": [
            {"place_id": ids[0], "role": "setting", "experience": "沿公共步道观察街道的视觉纹样", "stay_min": 25},
            {"place_id": ids[1], "role": "event_anchor", "experience": "比较展览中不同作品的制作方式", "stay_min": 70},
            {"place_id": ids[2], "role": "closing", "experience": "在公共街巷回看沿途材料的变化", "stay_min": 15},
        ],
        **{key: {"value": 80, "basis": "对应的实验评分依据"} for key in "TWAE"},
    })


def test_cross_year_grounding_case_dedup_and_window():
    claim, source = records()
    events, failures = reconcile([claim, claim], {source.id: source}, BASE, NOW)
    assert not failures
    assert len(events) == 1
    event = events[0]
    slots = feasible_slots(event, BASE, NOW, offset=45, dwell=70, total=140, preferred=930)
    assert slots[0]["date"] == "2026-12-29"  # Monday closed
    assert slots[0]["expected_event_arrival"] == "16:15"
    assert slots[0]["start_latest"] == "16:05"
    assert slots[-1]["date"] == "2027-01-05"
    assert all(row["date"] != "2027-01-04" for row in slots)
    assert event.place_id is None


def test_old_edition_cannot_be_relabelled_current():
    old, source = records(begins="2025-12-28", ends="2026-01-05")
    old.dates = old.dates.model_copy(update={"starts": BASE, "ends": date(2027, 1, 5)})
    events, rejected = reconcile([old], {source.id: source}, BASE, NOW)
    assert not events
    assert {row["reason"] for row in rejected} == {"dates_without_current_edition_evidence"}
    assert not date_mentions("2025年12月28日", BASE, edition=2026)


def test_latest_ticket_dates_and_same_authority_conflicts():
    a, sa = records()
    b, sb = records(url="https://wbmshanghai.com/test-update", hours="周二至周日 11:00-18:00，16:00停止入场",
                    last_entry="16:00")
    events, rejected = reconcile([a, b], {sa.id: sa, sb.id: sb}, BASE, NOW)
    assert not events
    assert rejected[0]["details"] == ["conflicting_last_entry"]
    other, alternate = records(url="https://example.com/unsupported")
    other.citations["hours"] = b.citations["hours"]
    a.citations.pop("hours")
    assert not reconcile([a], {sa.id: sa, alternate.id: alternate}, BASE, NOW)[0]


def test_citations_must_come_from_event_or_its_exhibition_venue():
    claim, source = records()
    wrong = Source(url="https://www.smartshanghai.com/event/different", title="Other Festival",
                   text=claim.citations["hours"][0].quote, retrieved_at=NOW, channels=["manual_public"],
                   reading="manual_excerpt")
    claim.citations["hours"][0].source_id = wrong.id
    events, rejected = reconcile([claim], {source.id: source, wrong.id: wrong}, BASE, NOW)
    assert not events
    assert "missing_hours_evidence" in rejected[0]["details"]


def test_explicit_closed_dates_and_last_entry():
    claim, source = records()
    event = event_from(claim, source)
    event.schedule.overrides[date(2026, 12, 31)] = []
    slots = feasible_slots(event, BASE, NOW, offset=45, dwell=20, total=140, preferred=1050)
    assert slots[0]["expected_event_arrival"] == "17:00"
    assert "2026-12-31" not in {item["date"] for item in slots}
    assert not feasible_slots(event, BASE, NOW, offset=0, dwell=500, total=700, preferred=720)


def test_budget_counts_failures_and_stops_at_hard_cap():
    ledger = Ledger()

    def send():
        raise ProviderError("http_429", 429)

    for _ in range(20):
        with pytest.raises(ProviderError, match="http_429"):
            ledger.run("collection", "search", "deepseek_standalone", "example", send)
    with pytest.raises(BudgetReached, match="soft_budget_search"):
        ledger.run("collection", "search", "deepseek_standalone", "example", send)
    for _ in range(20):
        with pytest.raises(ProviderError, match="http_429"):
            ledger.run("recheck", "search", "deepseek_standalone", "example", send, reason="activity check")
    with pytest.raises(BudgetReached, match="hard_budget_search"):
        ledger.run("recheck", "search", "deepseek_standalone", "example", send, reason="activity check")
    assert ledger.counts["search"] == 40
    assert ledger.snapshot()["by_stage"]["recheck"]["search"]["failed"] == 20


def test_probe_reports_search_failure_and_actual_hosted_evidence(monkeypatch):
    exp = Experiment(BASE)
    calls = []

    def standalone(kind, *_args):
        if kind == "search":
            raise ProviderError("http_403", 403)
        return {"content": "official content"}

    def hosted(*args):
        calls.append(args)
        return [], False, True

    monkeypatch.setattr(exp.web, "standalone", standalone)
    monkeypatch.setattr(exp.web, "hosted_probe", hosted)
    exp.probe()
    assert exp.probes["search"] == {"usable": False, "error": "http_403", "http_status": 403}
    assert exp.probes["official_web_tools"] == {"search_usable": False, "fetch_usable": True}
    assert len(calls) == 1
    assert source_url("https://www.xiaohongshu.com/explore/test") is None
    assert source_url("https://example.com@wbmshanghai.com/test") is None
    assert publication("https://sh.bendibao.com/tour/20261123/310552.shtm") == date(2026, 11, 23)


def test_actual_walking_required_event_role_and_weighted_score(monkeypatch):
    claim, source = records()
    event = event_from(claim, source)
    maps = ExperimentMaps(Ledger(), records={})
    pool = PlacePool(maps)
    candidates = {}
    ids = ("core:alpha", ANCHOR, "core:omega")
    for idx, place_id in enumerate(ids):
        place = {"place_id": place_id, "name": place_id, "kind": "point", "origin": "tracemate",
                 "core_poi_id": place_id, "location": {"lat": 31.2, "lng": 121.4 + idx * .01, "coordinate_system": "GCJ02"}}
        candidates[place_id] = place
        pool.register(place, pool.grounded_catalog(place))

    def path(a, b):
        return {"status": "verified", "distance_m": 1100, "minutes": 15,
                "polyline": [[a["lng"], a["lat"]], [b["lng"], b["lat"]]], "roads": ["示例路"]}

    monkeypatch.setattr(maps, "walk", path)
    route, failure = validate_draft(event, draft_for(ids), pool, ANCHOR, candidates, BASE, NOW)
    assert failure is None
    assert route["walking_distance_m"] == 2200
    assert route["walking_minutes"] == 30
    assert route["experience_minutes"] == 140
    assert route["nodes"][1]["event_id"] == event.id and route["nodes"][1]["place_id"] == ANCHOR
    assert route["score"]["total"] == 82.4
    pool.state["walking_cache"].clear()
    monkeypatch.setattr(maps, "walk", lambda a, b: {**path(a, b), "status": "estimate"})
    assert validate_draft(event, draft_for(ids), pool, ANCHOR, candidates, BASE, NOW)[1]["reason"] == "walking_path_unverified"
    pool.state["walking_cache"].clear()
    monkeypatch.setattr(maps, "walk", lambda a, b: {
        **path(a, b), "roads": ["泰公线"], "steps": [{"instruction": "沿泰公线向北步行660米直行"}]})
    assert validate_draft(event, draft_for(ids), pool, ANCHOR, candidates, BASE, NOW)[1]["reason"] == "non_pedestrian_connection"


def test_half_day_fit_preserves_activity_and_only_trims_small_exterior_overruns():
    draft = draft_for(["bridge", "event-hall", "public-square"])
    stops, removed = fit_half_day(draft.stops, 74)
    assert removed == 4
    assert [stop.stay_min for stop in stops] == [21, 70, 15]
    assert fit_half_day(draft.stops, 95) == (draft.stops, 0)


def test_same_name_venues_remain_ambiguous(monkeypatch):
    claim, source = records()
    event = event_from(claim, source)
    maps = ExperimentMaps(Ledger(), records={})
    pool = PlacePool(maps)
    monkeypatch.setattr(maps, "search", lambda name: [
        {"poi_id": str(idx), "name": name, "location": {"lat": idx, "lng": 121.41, "coordinate_system": "GCJ02"},
         "district": "徐汇区"} for idx in (31.2, 31.25)
    ])
    assert pool.anchor(event) is None


def test_future_reopening_has_a_cited_end_and_filters_days():
    claim, main = records()
    line = "沪迹试验馆将于2026年12月27日至2026年12月30日临时闭馆"
    notice = Source(url="https://cmp.whlyj.sh.gov.cn/notices/test", title="场馆临时闭馆",
                    text=claim.name + "\n" + line, retrieved_at=NOW, channels=["manual_public"],
                    reading="manual_excerpt")
    claim.venue.closed_through = date(2026, 12, 30)
    claim.citations["venue_closure"] = [type(claim.citations["dates"][0])(source_id=notice.id, quote=line)]
    events, rejected = reconcile([claim], {s.id: s for s in (main, notice)}, BASE, NOW)
    assert not rejected and events[0].venue.closed_through == date(2026, 12, 30)
    assert feasible_slots(events[0], BASE, NOW, offset=25, dwell=50, total=135, preferred=750)[0]["date"] == "2026-12-31"
    loc = {"lat": 31.25, "lng": 121.4, "coordinate_system": "GCJ02"}
    row = {"poi_id": "abc", "name": "沪迹试验馆(暂停开放)", "location": loc, "open_status": "closed"}
    assert not exact_rows("沪迹试验馆", [row])
    assert exact_rows("沪迹试验馆", [row], verified_future_reopening=True)[0]["name"] == "沪迹试验馆"
    claim.venue.closed_through = date(2026, 12, 27)
    assert reconcile([claim], {s.id: s for s in (main, notice)}, BASE, NOW)[0][0].venue.closed_through is None


def test_keyword_discovery_does_not_treat_companies_or_road_labels_as_places():
    assert not public_companion({"name": "建筑装潢工程有限公司", "typecode": "170204"})
    assert not public_companion({"name": "试验路", "typecode": "190301"})
    assert public_companion({"name": "试验路二号桥", "typecode": "190307"})


def test_probe_report_escaped_and_replay_makes_no_provider_requests(monkeypatch):
    def network(*args, **kwargs):
        raise AssertionError("network during replay")

    monkeypatch.setattr("research.shanghai_now.providers.urlopen", network)
    claim, source = records("<script>冬日造物展</script>")
    snapshot = {"as_of": NOW.isoformat(), "sources": [source.model_dump(mode="json")],
                "claims": [claim.model_dump(mode="json")], "map_records": {}}
    replay = Experiment(BASE, capture=snapshot, replay=True)
    result = replay.generate()
    assert result["mode"] == "historical_replay"
    assert result["ledger"]["counts"] == {}
    assert result["routes"] == []
    assert "&lt;script&gt;" in render(result) and "<script>" not in render(result)
    # JSON consumers can load datetimes and evidence without custom decoding.
    assert json.loads(json.dumps(result))["date_window"] == ["2026-12-28", "2027-01-10"]


def test_optional_highlights_never_fill_a_critical_gap():
    claim, source = records()
    claim.citations.pop("features")
    event = event_from(claim, source)
    assert not event.features and "features" not in event.citations
    for field in ("venue", "hours", "dates", "admission"):
        partial = claim.model_copy(deep=True)
        partial.citations.pop(field)
        assert not reconcile([partial], {source.id: source}, BASE, NOW)[0]


def test_wrapped_official_hours_and_no_media_default():
    claim, source = records(hours="周二至周日\n11:00-18:00，17:00停止入场（周一闭馆）")
    assert event_from(claim, source).schedule.for_day(BASE) == []
    for url, allowed in [("https://wbmshanghai.com/test", True), ("https://www.shine.cn/test", False)]:
        claim, source = records(url=url, hours="Opening Hours\n11:00-18:00 (last admission 17:00)")
        from research.shanghai_now.events import WEEK
        claim.schedule.weekly[0].weekdays = list(WEEK)
        assert bool(reconcile([claim], {source.id: source}, BASE, NOW)[0]) == allowed


def test_weekly_loop_replans_after_partial_repair(monkeypatch):
    from research.shanghai_now.events import Claims
    from src.shanghai_now_jobs import recover_candidates
    import research.shanghai_now.events as facts
    monkeypatch.setattr(facts, "utcnow", lambda: NOW)
    exp = Experiment(BASE)
    claim, source = records()
    partial = claim.model_copy(deep=True)
    partial.citations.pop("hours")
    partial.citations.pop("admission")
    exp.sources[source.id] = source
    exp.claims.append(partial)
    searches = []
    def search(query, **kwargs):
        searches.append(query)
        return [dict(url="https://wbmshanghai.com/extra" + str(len(searches)), title=claim.name,
                     channels=["deepseek_search"])]
    def extract(*args, **kwargs):
        new = claim.model_copy(deep=True)
        if len(searches) == 1:
            new.citations.pop("admission")
        return Claims(events=[new])
    monkeypatch.setattr(exp.web, "search", search)
    monkeypatch.setattr(exp.web, "fetch", lambda lead, **kw: source.model_copy(update={"url": lead["url"]}))
    monkeypatch.setattr(exp, "structured", extract)
    recover_candidates(exp)
    recover_candidates(exp)
    first, second = exp.collection["repair_rounds"]
    assert len(set(searches)) == 2
    assert first["after"] == second["before"] == ["missing_admission_evidence"]
    assert second["verified"] and not second["after"]


def test_ongoing_requires_dated_official_section():
    claim, source = records()
    ref = claim.citations["dates"][0]
    quote = "展期:即日起至2027年1月5日"
    source.published_on = BASE
    source.text = "2026-12-28\n" + source.text.replace(ref.quote, quote)
    ref.quote = quote
    claim.dates = None
    event = event_from(claim, source)
    assert event.ongoing and event.dates.starts == BASE and event.dates.ends == date(2027, 1, 5)
    source.published_on = None
    assert not reconcile([claim], {source.id: source}, BASE, NOW)[0]
    source.published_on = BASE
    source.text = source.text.replace(quote, "展期：其他展览\n" + quote)
    assert not reconcile([claim], {source.id: source}, BASE, NOW)[0]
