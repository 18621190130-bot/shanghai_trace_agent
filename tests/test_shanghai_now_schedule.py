"""Offline scheduler acceptance, using production evidence in a temporary database."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from time import time

import pytest
from fastapi.testclient import TestClient

from research.shanghai_now.events import SHANGHAI
from research.shanghai_now.routes import diverse_routes
from scripts.trigger_shanghai_now import sign, PATH
from src.account_store import Database
from src.fastapi_app import create_app
from src.shanghai_now import ShanghaiNow, ranking_fields
from src.shanghai_now_jobs import UpdateJobs
from src.shanghai_now_schedule import Schedule, Run, LeaseLost

NOW = datetime(2026, 12, 12, 13, tzinfo=SHANGHAI)
BUND = "bund-christmas-2026"
MARKET = "hongkou-melody-market-2026"


@pytest.fixture
def library(tmp_path):
    db = Database(tmp_path / "roll.sqlite3")
    yield ShanghaiNow(db, clock=lambda: NOW)
    db.conn.close()


def test_iso_year_utc_catchup_once_and_restart(library, monkeypatch):
    calls = []
    for kind in ("weekly", "daily"):
        monkeypatch.setattr(Run, kind, lambda self: calls.append((self.kind, self.period)))
    utc = datetime(2027, 1, 3, 17, 59, tzinfo=timezone.utc)
    library.clock = lambda: utc
    jobs = Schedule(library)
    assert jobs.tick() == {}
    utc += timedelta(minutes=1)
    assert jobs.tick() == {"daily": "complete"}
    utc += timedelta(hours=1)
    jobs.tick()
    assert Schedule(library).tick("resume") == {"daily": "skipped", "weekly": "skipped"}
    assert calls == [("daily", "2027-01-04"), ("weekly", "2027-W01")]
    utc += timedelta(days=8)
    jobs.tick()
    assert all(item["result"]["below_target"] and item["result"]["home_count"] == 0 for item in jobs.status())
    assert calls[-2:] == [("daily", "2027-01-12"), ("weekly", "2027-W02")]


def test_expired_lease_fences_worker_and_retains_reserved_cost(library):
    jobs = Schedule(library)
    first = jobs.claim("weekly", "2026-W50", False)
    first.reserve([], dict(kind="model", attempted=True, stage="drafting", status="interrupted"))
    assert not jobs.claim("daily", "2026-12-12", True)
    library.clock = lambda: NOW + timedelta(minutes=6)
    new = Schedule(library).claim("weekly", "2026-W50", False)
    assert new.ledger.counts["model"] == 1
    with pytest.raises(LeaseLost):
        first.save("stale")


def test_backoff_and_no_reset(library, monkeypatch):
    now = NOW.replace(hour=3)
    library.clock = lambda: now
    jobs = Schedule(library)
    def failed(run):
        run.ledger.run("probe", "search", "fake", "notice", lambda: (1, {}))
        raise OSError("must not log provider response")
    monkeypatch.setattr(Run, "weekly", failed)
    for attempt, hours in enumerate((1, 3, 6), 1):
        assert jobs.tick("weekly")["weekly"] == "failed"
        row = jobs.status()[0]
        assert row["result"]["counts"] == {"search": attempt}
        assert jobs.tick("weekly")["weekly"] == "skipped"
        now += timedelta(hours=hours)
        assert row["retry_at"] == now.isoformat()
    assert jobs.tick("weekly")["weekly"] == "failed"
    assert jobs.status()[0]["retry_at"] is None
    assert jobs.tick("weekly")["weekly"] == "skipped"


def test_per_route_retry_and_manual_pause(library, monkeypatch):
    calls = []
    def inspect(run, row, hold):
        key = row["id"]
        calls.append(key)
        if key == MARKET and calls.count(key) == 1:
            return "retry", row["payload"], None
        return "confirmed", row["payload"], None
    monkeypatch.setattr("src.shanghai_now_review.inspect_route", inspect)
    UpdateJobs(library).change_state(BUND, "paused")
    jobs = Schedule(library, True)
    assert jobs.tick("daily") == {"daily": "partial"}
    assert jobs.tick("resume") == {"daily": "complete"}
    assert len(calls) == 5 and calls.count(MARKET) == 2 and BUND not in calls
    assert library.get(BUND)["state"] == "paused"


def test_notice_then_recovery_and_cancellation(library, monkeypatch):
    def review(exp, bundle):
        changes = []
        if bundle["id"] == MARKET and exp.base == NOW.date():
            changes = [{"reason": "closure_or_schedule_change"}]
        if bundle["id"] == BUND:
            changes = [{"reason": "possible_cancellation_notice"}]
        return {"changes": changes, "status": "confirmed", "notice_search": "searched",
                "checked_at": library.clock().isoformat()}
    monkeypatch.setattr("src.shanghai_now_review.successful_review", review)
    monkeypatch.setattr("src.shanghai_now_review.next_observation", lambda *args: None)
    monkeypatch.setattr("src.shanghai_now_review.confirmed_cancellation", lambda subject, _: "外滩源" in subject.name)
    jobs = Schedule(library, True)
    assert jobs.tick("daily")["daily"] == "complete"
    assert library.get(MARKET)["state"] == "paused" and jobs.hold(MARKET)
    assert library.get(BUND)["state"] == "cancelled"
    library.clock = lambda: NOW + timedelta(days=1)
    assert jobs.tick("daily")["daily"] == "complete"
    assert library.get(MARKET)["state"] == "published" and not jobs.hold(MARKET)
    assert library.get(BUND)["state"] == "cancelled"


def test_promotion_rollback_and_repeat(library, monkeypatch):
    payload = library.get(BUND)["payload"]
    library.save(payload, state="draft")
    jobs = Schedule(library, True)
    monkeypatch.setattr(Run, "weekly", lambda run: run.stage(payload))
    original = UpdateJobs.publish_ranked
    def crash(self, **kwargs):
        original(self, **kwargs)
        raise OSError()
    monkeypatch.setattr(UpdateJobs, "publish_ranked", crash)
    assert jobs.tick("weekly")["weekly"] == "failed"
    assert library.get(BUND)["state"] == "draft" and len(library.catalogue()) == 4
    monkeypatch.setattr(UpdateJobs, "publish_ranked", original)
    assert jobs.tick("resume")["weekly"] == "complete"
    assert jobs.tick("weekly")["weekly"] == "skipped"
    assert len(library.catalogue()) == 5


def test_attention_within_six_points_and_duplicate_suppression(library):
    b = library.get(BUND)["payload"]
    b["route"]["coverage"] = [{"publisher": host, "date": "2026-12-11"} for host in ("a", "b", "b")]
    fields = ranking_fields(b, NOW.date())
    assert fields["attention"] == 1
    assert ranking_fields(b, NOW.date() + timedelta(days=14))["attention"] == 0
    hot = dict(b["route"], **fields, score={"total": 84})
    other = dict(hot, event_id="second", attention=0, score={"total": 90}, anchor_id="elsewhere")
    duplicate = dict(hot, event_id="alias", attention=0)
    assert diverse_routes([other, duplicate, hot], 6) == [hot, other]
    other["score"]["total"] = 91
    assert diverse_routes([other, hot], 6)[0] == other


def test_signed_dispatch_and_legacy_database(tmp_path, monkeypatch):
    path = tmp_path / "legacy.db"
    db = Database(path)
    db.conn.execute("INSERT INTO people(id,nickname,created) VALUES('p','old',1)")
    db.conn.execute("INSERT INTO favorites VALUES('p','walk','old',1)")
    db.conn.execute("INSERT INTO walk_records VALUES('w','p','walk','{}',1)")
    db.conn.close()
    monkeypatch.setenv("RENDER_EXTERNAL_HOSTNAME", "tracemate.onrender.com")
    secret = "k" * 32
    monkeypatch.setenv("SHANGHAI_NOW_CRON_SECRET", secret)
    monkeypatch.setenv("SHANGHAI_NOW_ENABLED", "true")
    calls = []
    monkeypatch.setattr(Schedule, "tick", lambda self, action: calls.append(action))
    nonce = "a" * 32
    def headers(age):
        stamp = str(int(time()) - age)
        return {"x-time": stamp, "x-nonce": nonce, "x-signature": sign(secret, stamp, nonce)}
    for iteration in range(2):
        app = create_app(db_path=path)
        with TestClient(app, base_url="https://tracemate.onrender.com") as client:
            cron = app.state.now_cron
            cron.worker.join()
            assert client.post(PATH).status_code == 403
            assert client.post(PATH, headers=headers(601)).status_code == 403
            response = client.post(PATH, headers=headers(0))
            assert response.status_code == (409 if iteration else 202)
            cron.worker.join()
            for table in ("people", "favorites", "walk_records"):
                assert cron.schedule.db.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 1
    assert calls == ["bootstrap", "tick", "bootstrap"]



def test_live_snapshot_rollover_and_retiming(library, monkeypatch):
    from src.shanghai_now_schedule import matching
    from src.shanghai_now import subject_model, availability, check_bundle
    sample = Path(__file__).resolve().parents[1] / "examples/shanghai_now/phase5_20261212.json"
    snapshot = json.loads(sample.read_text(encoding="utf8"))
    bundle = snapshot["walk"]
    check_bundle(bundle)
    event = subject_model(bundle)
    assert matching(event, library.get(MARKET)["payload"])
    other = event.model_copy(deep=True)
    other.venue.name = "不同场馆"
    assert not matching(other, bundle)
    now = datetime.fromisoformat(snapshot["as_of"])
    assert availability(bundle, "published", now)[0]["can_preview"]
    assert availability(bundle, "published", now + timedelta(hours=48))[0]["can_preview"]
    assert availability(bundle, "published", now + timedelta(days=7))[0]["reason"] == "evidence_expired"
    library.clock = lambda: datetime(2026, 12, 24, 8, tzinfo=SHANGHAI)
    bundle["checked_at"] = library.clock().isoformat()
    slots = availability(bundle, "published", library.clock())[1]
    assert slots[0]["date"] == "2026-12-26" and any(slot["date"] == "2027-01-01" for slot in slots)
    isolated = ShanghaiNow(Database(library.db.path.with_name("isolated.db")), seed=None, clock=library.clock)
    isolated.save(bundle, state="published")
    def change(exp, prior, current):
        current["subject"]["schedule"]["weekly"][1]["opens"] = "14:00"
        return current, None
    monkeypatch.setattr("src.shanghai_now_review.repair", change)
    monkeypatch.setattr("src.shanghai_now_review.successful_review",
                        lambda *_: {"changes": [{"reason": "changed_primary_evidence"}]})
    assert Schedule(isolated, True).tick("daily")["daily"] == "complete"
    assert isolated.detail(bundle["id"])["slots"][0]["event_opens"] == "14:00"
    isolated.db.conn.close()


def test_weekly_new_draft_shared_budget_and_incremental_publication(library, monkeypatch):
    from research.shanghai_now.experiment import Experiment
    import src.shanghai_now_schedule as scheduler
    from research.shanghai_now.autonomous import AutonomousExperiment
    source = library.get(MARKET)["payload"]
    old = library.get(BUND)["payload"]
    cat = ShanghaiNow(Database(library.db.path.with_name("incremental.db")), seed=None, clock=library.clock)
    cat.save(old, state="published")
    def season(base, exp):
        assert isinstance(exp, AutonomousExperiment)
        exp.ledger.run("season", "search", "fake", "landscape", lambda: (1, {}))
        exp.sources = {"dummy": None}
        exp.save_progress = lambda: None
        return {"coverage": {}, "pending_or_rejected": ["unknown"], "events": [], "routes": []}
    def generate(exp):
        assert exp.ledger.counts["search"] == 1
        exp.sources = {"dummy": None}
        exp.save_progress = lambda: None
        return {"coverage": {}, "pending_or_rejected": [], "events": [source["subject"]], "routes": [source["route"]]}
    monkeypatch.setattr(scheduler, "current_seasons", season)
    monkeypatch.setattr(Experiment, "probe", lambda exp: exp.probes.update(search={"usable": True}))
    monkeypatch.setattr(Experiment, "collect", lambda exp: exp.stage_times.update(extraction=1))
    monkeypatch.setattr(Experiment, "generate", generate)
    monkeypatch.setattr(scheduler, "recover_candidates", lambda exp: None)
    monkeypatch.setattr(scheduler, "recent_coverage", lambda *_: [])
    monkeypatch.setattr(scheduler, "report_bundles", lambda report: [source] if report["routes"] else [])
    monkeypatch.setattr(scheduler, "background_photos", lambda b, _: b["images"])
    jobs = Schedule(cat, True)
    assert jobs.tick("weekly") == {"weekly": "complete"}
    assert {card["id"] for card in cat.catalogue()} == {BUND, MARKET}
    assert jobs.tick("weekly")["weekly"] == "skipped"
    cat.db.conn.close()



def test_live_generated_walk_preview_without_new_provider_calls(tmp_path, monkeypatch):
    from research.lab_maps import Maps
    monkeypatch.setattr(Maps, "walk", lambda *args: pytest.fail("live map call"))
    sample = Path(__file__).resolve().parents[1] / "examples/shanghai_now/phase5_20261212.json"
    snapshot = json.loads(sample.read_text(encoding="utf8"))
    bundle = snapshot["walk"]
    monkeypatch.setenv("SHANGHAI_NOW_ENABLED", "false")
    app = create_app(db_path=tmp_path / "app.sqlite3")
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        product = app.state.business.shanghai_now
        product.clock = lambda: datetime.fromisoformat(snapshot["as_of"])
        product.save(bundle, state="published")
        detail = product.detail(bundle["id"])
        assert len(detail["images"]) == 2
        response = client.post("/api/mine/shanghai-now/" + bundle["id"], json={})
        assert response.status_code == 200, response.text[:180]
        assert response.json()["versions"][0]["validation"]["distance_m"] == 1349


def test_hourly_signed_ticks_drive_due_work_once_across_restart(tmp_path, monkeypatch):
    # Keep the HTTP handler, worker, lease, checkpoint and publication real.
    # Only replace the clock and outbound research stages.
    path = tmp_path / "hourly.db"
    secret = "c" * 32
    monkeypatch.setenv("SHANGHAI_NOW_ENABLED", "true")
    monkeypatch.setenv("SHANGHAI_NOW_AUTO_PUBLISH", "true")
    monkeypatch.setenv("SHANGHAI_NOW_CRON_SECRET", secret)
    utc = datetime(2026, 12, 13, 17, tzinfo=timezone.utc)
    monkeypatch.setattr(Schedule, "now", lambda _: utc.astimezone(SHANGHAI))
    calls = []
    for kind in ("daily", "weekly"):
        monkeypatch.setattr(Run, kind, lambda run: calls.append((run.kind, run.period)))
    # A prior period marks this as an established deployment.
    db = Database(path)
    Schedule(ShanghaiNow(db, seed=None)).execute("weekly", "2026-W50")
    db.conn.close()
    calls.clear()
    for i in range(2):
        app = create_app(db_path=path)
        with TestClient(app, base_url="http://127.0.0.1:8765") as client:
            cron = app.state.now_cron
            cron.worker.join()
            for hour in (18, 19) if not i else (20,):
                utc = utc.replace(hour=hour)
                stamp, nonce = str(int(time())), f"{hour:032x}"
                headers = {"x-time": stamp, "x-nonce": nonce, "x-signature": sign(secret, stamp, nonce)}
                assert client.post(PATH, headers=headers).status_code == 202
                cron.worker.join()
                assert len(calls) == (1 if hour == 18 else 2)
    assert calls == [("daily", "2026-12-14"), ("weekly", "2026-W51")]
