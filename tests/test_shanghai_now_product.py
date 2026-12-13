from copy import deepcopy
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from research.lab_maps import Maps
from research.shanghai_now.events import Citation, SHANGHAI
from research.shanghai_now.routes import PlacePool
from src.account_store import Database
from src.fastapi_app import create_app
from src.shanghai_now import ShanghaiNow, availability, check_bundle, home_calendar, home_seasonal_highlight, subject_model
from src.shanghai_now_jobs import UpdateJobs
from src.shanghai_now_walk import check_theme


FRIDAY = datetime(2026, 12, 11, 18, tzinfo=SHANGHAI)
SATURDAY = FRIDAY.replace(day=12, hour=13)
GUILIN = "guilin-park-autumn-colour-2026"
MUSIC = "hongkou-melody-market-2026"


@pytest.fixture
def catalogue(tmp_path):
    database = Database(tmp_path / "catalogue.sqlite3")
    yield ShanghaiNow(database, clock=lambda: SATURDAY)
    database.conn.close()


def test_initial_pool_and_read_time_expiry_keep_published_history(catalogue):
    walks = catalogue.catalogue()
    assert len(walks) == 5
    assert sum(w["museum_exhibit"] for w in walks) == 2
    assert {w["theme"] for w in walks} == {"seasonal", "festival", "whats_on"}
    assert all(3 <= len(w["images"]) <= 5 for w in walks)
    original = catalogue.get(GUILIN)
    assert [place["kind"] for place in original["payload"]["places"].values()].count("segment") == 1
    assert catalogue.detail(GUILIN)["walking_distance_m"] == 1506
    catalogue.clock = lambda: SATURDAY + timedelta(days=7)
    assert catalogue.catalogue() == []
    assert catalogue.detail(GUILIN)["availability"]["status"] == "expired"
    assert catalogue.get(GUILIN)["payload"] == original["payload"]


def test_event_expires_exactly_seven_days_after_check_even_if_still_open(catalogue):
    bundle = catalogue.get("bund-christmas-2026")["payload"]
    expiry = datetime.fromisoformat(bundle["checked_at"]) + timedelta(days=7)
    before = expiry - timedelta(seconds=1)
    status, _ = availability(bundle, "published", before)
    assert status["can_preview"] and datetime.fromisoformat(status["evidence_expires_at"]) == expiry
    assert availability(bundle, "published", expiry)[0]["reason"] == "evidence_expired"
    bundle["checked_at"] = expiry.isoformat()
    assert availability(bundle, "published", expiry)[0]["can_preview"]
    assert not availability(bundle, "cancelled", expiry)[0]["can_preview"]
    bundle["checked_at"] = FRIDAY.replace(day=26).isoformat()
    assert availability(bundle, "published", FRIDAY.replace(day=28))[0]["reason"] == "activity_ended"


def test_seasonal_window_counts_observation_day_and_never_renews_on_recheck(catalogue):
    bundle = catalogue.get(GUILIN)["payload"]
    bundle["subject"]["valid_through"] = "2026-12-22"
    last_day = FRIDAY.replace(day=15, hour=8)
    status, slots = availability(bundle, "published", last_day)
    assert status["can_preview"] and slots[-1]["date"] == "2026-12-15"
    assert status["evidence_expires_at"] == "2026-12-16T00:00:00+08:00"
    bundle["checked_at"] = last_day.isoformat()
    assert not availability(bundle, "published", last_day.replace(day=16, hour=0))[0]["can_preview"]
    bundle["subject"]["valid_through"] = "2026-12-14"
    assert not availability(bundle, "published", last_day)[0]["can_preview"]


def test_node_photos_follow_verified_provider_identity(catalogue):
    bundle = catalogue.detail("bund-christmas-2026")
    museum = bundle["places"]["amap:B00155F9RW"]
    assert museum["photo"].startswith("https://store.is.autonavi.com/")
    pool = PlacePool(None)
    row = {"poi_id": museum["amap_poi_id"], "photo": museum["photo"]}
    candidate = {"place_id": museum["place_id"], "row": row}
    node = {"kind": "point", "provider_id": row["poi_id"], "spatial": {"entry": museum["entry"]}}
    pool.register(candidate, node)
    assert pool.places[museum["place_id"]]["photo"] == row["photo"]
    pool.register(candidate, {**node, "provider_id": "different"})
    assert "photo" not in pool.places[museum["place_id"]]


def test_anchors_and_actual_paths_are_required(catalogue):
    bundle = deepcopy(catalogue.get(GUILIN)["payload"])
    for node in bundle["route"]["nodes"]:
        node["urban_companion"] = False
    with pytest.raises(ValueError, match="seasonal_walk_needs_urban_companion"):
        check_bundle(bundle)
    bundle["route"]["nodes"][0]["urban_companion"] = True
    bundle["route"]["legs"][1]["status"] = "estimate"
    with pytest.raises(ValueError, match="unverified_walk_leg"):
        check_bundle(bundle)


def test_holiday_closure_opening_and_state_revisions(catalogue):
    row = catalogue.get(MUSIC)
    bundle = row["payload"]
    christmas = FRIDAY.replace(day=25, hour=16)
    bundle["checked_at"] = christmas.isoformat()
    status, slots = availability(bundle, "published", christmas)
    assert status["status"] == "upcoming"
    assert not any(slot["date"] == "2026-12-25" for slot in slots)
    assert next(slot for slot in slots if slot["date"] == "2027-01-01")["event_opens"] == "12:00"
    jobs = UpdateJobs(catalogue)
    assert jobs.change_state(MUSIC, "paused") == row["version"] + 1
    with pytest.raises(ValueError, match="stale_walk_version"):
        catalogue.save(bundle, expected_version=row["version"])
    assert MUSIC not in {card["id"] for card in catalogue.catalogue()}
    assert catalogue.detail(MUSIC)["availability"]["status"] == "paused"


def test_home_calendar_keeps_event_hours_separate_from_departures(catalogue):
    late = SATURDAY.replace(hour=17)
    rows = catalogue.catalogue(now=late)
    museum = next(card for card in rows if card["id"] == "west-bund-computer-worlds-2026")
    assert museum["availability"]["next_slot"]["date"] > late.date().isoformat()
    assert museum["home_calendar"]["days"]["2026-12-12"] == [["11:00", "18:00"]]
    catalogue.clock = lambda: late
    detail = catalogue.detail(museum["id"])
    assert detail["availability"]["status"] == "upcoming"
    assert detail["home_calendar"] == museum["home_calendar"]
    assert detail["as_of"] == late.isoformat()
    music = subject_model(catalogue.get(MUSIC)["payload"])
    days = home_calendar(music, FRIDAY.replace(day=23).date())["days"]
    assert days["2026-12-25"] == []
    assert days["2027-01-01"] == [["12:00", "21:00"]]


def test_home_seasonal_highlights_follow_the_current_anchor(catalogue):
    card = next(walk for walk in catalogue.catalogue() if walk["id"] == GUILIN)
    highlight = card["seasonal_highlight"]
    assert highlight["appearance"] == "foliage"
    assert [plant["zh"] for plant in highlight["plants"]] == ["银杏", "黄连木", "鸡爪槭"]
    assert catalogue.detail(GUILIN)["seasonal_highlight"] == highlight

    anchor = subject_model(catalogue.get(GUILIN)["payload"])
    for landscape, quote, appearance, plants in (
        ("樱花盛放，也提到玉兰", "步道旁樱花已经盛放", "bloom", ["樱花"]),
        ("林荫步道成片绿意", "本周步道树冠浓荫", "greenery", []),
        ("雪后庭园", "今日园路两侧仍有积雪", "snow", []),
    ):
        anchor = anchor.model_copy(update={"landscape": landscape, "citations": {"observation": [Citation(source_id="current", quote=quote)]}})
        highlight = home_seasonal_highlight(anchor, None)
        assert highlight["appearance"] == appearance
        assert [plant["zh"] for plant in highlight["plants"]] == plants
    assert home_seasonal_highlight(anchor.model_copy(update={"citations": {}}), None) is None


def test_rolling_run_key_retries_failure_and_deduplicates_success(catalogue):
    jobs = UpdateJobs(catalogue)

    def failed():
        raise ValueError("provider unavailable")

    with pytest.raises(ValueError, match="provider unavailable"):
        jobs.once("review", "2026-12-12", failed)
    assert len(catalogue.catalogue()) == 5
    assert jobs.once("review", "2026-12-12", lambda: {"confirmed": 5}) == {"confirmed": 5}
    assert jobs.once("review", "2026-12-12", failed) == {"already_completed": True, "confirmed": 5}


def test_shared_task_preview_and_timed_anchor_with_no_map_refetch(tmp_path, monkeypatch):
    def unexpected_map(*_args, **_kwargs):
        raise AssertionError("published paths should be reused")

    monkeypatch.setattr(Maps, "walk", unexpected_map)
    app = create_app(db_path=tmp_path / "web.sqlite3")
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        product = app.state.business.shanghai_now
        product.clock = lambda: SATURDAY
        assert len(client.get("/api/shanghai-now").json()["walks"]) == 5
        started = client.post("/api/mine/shanghai-now/" + GUILIN, json={})
        assert started.status_code == 200
        task = started.json()
        story = task["published_walk"]
        assert story["slots"][0] == story["availability"]["next_slot"]
        assert story["home_calendar"]["days"][SATURDAY.date().isoformat()]
        route = task["versions"][0]
        assert [leg["kind"] for leg in route["validation"]["legs"]] == ["connector", "segment", "connector", "connector"]
        assert route["validation"]["distance_m"] == 1506
        assert client.get("/api/bootstrap").json()["mine_task"] is None
        check_theme(product, task, route["stops"], route["validation"], immediate=True)
        product.clock = lambda: SATURDAY.replace(hour=17)
        with pytest.raises(ValueError, match="shanghai_now_arrival_outside_window"):
            check_theme(product, task, route["stops"], route["validation"], immediate=True)
        shortened = [stop for stop in route["stops"] if stop["node_id"] != task["published_walk"]["node_id"]]
        check_theme(product, task, shortened, route["validation"], immediate=True)
        assert task["published_walk"]["theme_detached"] is True
        by_other_guest = dict(client.cookies)
        client.cookies.clear()
        assert client.get("/api/mine/tasks/" + task["id"]).status_code == 404
        client.cookies.update(by_other_guest)
        assert client.post("/api/account/favorite", json={"kind": "shanghai_now", "target": GUILIN, "saved": True}).status_code == 200
        UpdateJobs(product).change_state(GUILIN, "archived")
        saved = client.get("/api/bootstrap").json()["account"]["favorite_now"]
        assert saved[0]["availability"]["status"] == "archived"
        assert client.get("/api/shanghai-now/" + GUILIN).status_code == 200


def test_bund_itinerary_photos_and_legacy_task_restore(tmp_path):
    from src.shanghai_now_walk import restore_itinerary_photos
    app = create_app(db_path=tmp_path / "walk.sqlite3")
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        catalogue = app.state.business.shanghai_now
        catalogue.clock = lambda: SATURDAY
        response = client.post("/api/mine/shanghai-now/bund-christmas-2026", json={})
        assert response.status_code == 200
        task = response.json()
        stops = [task["nodes"][stop["node_id"]] for stop in task["versions"][0]["stops"]]
        expected = [node["attributes"].pop("photo")["value"] for node in stops]
        assert len(set(expected)) == 6
        assert expected[2] == catalogue.detail("bund-christmas-2026")["images"][0]["src"]
        task["published_walk"].pop("photos_attached")
        changed = catalogue.get("bund-christmas-2026")["payload"]
        changed["images"] = []
        catalogue.save(changed, state="archived")
        restore_itinerary_photos(catalogue, task)
        assert [node["attributes"]["photo"]["value"] for node in stops] == expected
