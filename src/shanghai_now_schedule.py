"""Durable Shanghai Now jobs. All network work runs outside SQLite transactions."""
from datetime import datetime, timedelta, date
from hashlib import sha256
import json
import logging
import threading
import uuid

from research.shanghai_now.autonomous import AutonomousExperiment
from research.shanghai_now.events import SHANGHAI, event_key, identity
from research.shanghai_now.experiment import Experiment, recent_coverage
from research.shanghai_now.providers import LIMITS, Ledger, ProviderError, redact
from .shanghai_now import subject_model, check_bundle
from .shanghai_now_jobs import (
    UpdateJobs, current_seasons, report_bundles, background_photos, recover_candidates,
)

LOG = logging.getLogger("uvicorn.error")
RETRIES = (1, 3, 6)
LEASE = timedelta(minutes=5)


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def matching(subject, bundle, relocating=False):
    old = subject_model(bundle)
    if type(old) is not type(subject):
        return False
    if not relocating and identity(subject.venue.name) != identity(old.venue.name):
        return False
    if hasattr(subject, "landscape"):
        return (identity(subject.landscape) == identity(old.landscape) and
                old.valid_from <= subject.valid_through + timedelta(days=7) and
                subject.valid_from <= old.valid_through + timedelta(days=7))
    return (event_key(subject.name) == event_key(old.name) and subject.session_start == old.session_start
            and subject.dates.starts <= old.dates.ends and old.dates.starts <= subject.dates.ends)


class LeaseLost(RuntimeError):
    pass


class Run:
    def __init__(self, schedule, kind, period, token, data):
        self.schedule = schedule
        self.catalogue = schedule.catalogue
        self.kind, self.period, self.token = kind, period, token
        self.data = data
        self.base = date.fromisoformat(data["base"])
        self.ledger = Ledger(data.get("ledger", []))
        self.ledger.reserve = self.reserve
        self.result = data.setdefault("result", {})
        self.result.pop("error", None)
        self.retry = False

    def guard(self, conn):
        if not conn.execute("SELECT 1 FROM shanghai_now_work WHERE token=?", (self.token,)).fetchone():
            raise LeaseLost()

    def save(self, stage, pending=None):
        self.data.update(stage=stage, ledger=pending if pending is not None else self.ledger.rows)
        payload = encode(self.data)
        with self.catalogue.db.transaction() as conn:
            self.guard(conn)
            conn.execute("UPDATE shanghai_now_work SET checkpoint=? WHERE token=?", (payload, self.token))

    def reserve(self, rows, attempt):
        self.save(attempt["stage"], [*rows, redact(attempt)])

    def experiment(self, key, seasonal=False):
        capture = self.data.get(key)
        def checkpoint(snapshot):
            self.data[key] = snapshot
            self.save(key)
        factory = AutonomousExperiment if seasonal else Experiment
        base = self.schedule.now().date() if seasonal else self.base
        exp = factory(base, capture=capture, checkpoint=checkpoint)
        exp.product = True
        exp.maps.checkpoint = exp.save_progress
        for obj in (exp, exp.web, exp.model, exp.maps, exp.maps.client):
            obj.ledger = self.ledger
        return exp

    def daily(self):
        from .shanghai_now_review import inspect_route
        outcomes = self.result.setdefault("reviews", {})
        for row in self.catalogue.rows(public=False):
            key = row["id"]
            hold = self.schedule.hold(key)
            if row["state"] in ("cancelled", "archived") or row["state"] == "paused" and not hold:
                continue
            if (key in outcomes and outcomes[key] != "retry") or hold == "location":
                continue
            try:
                outcome, bundle, reason = inspect_route(self, row, hold)
                with self.catalogue.db.transaction() as conn:
                    self.guard(conn)
                    if outcome in ("cancelled", "paused", "archived", "confirmed"):
                        state = outcome
                        if outcome == "confirmed":
                            state = row["state"]
                            if hold:
                                state = "published" if self.schedule.publish and row["has_published"] else "draft"
                        self.catalogue.save(bundle, state=state, expected_version=row["version"])
                        if outcome == "paused":
                            conn.execute("INSERT OR REPLACE INTO shanghai_now_holds VALUES(?,?)", (key, reason))
                        else:
                            conn.execute("DELETE FROM shanghai_now_holds WHERE id=?", (key,))
                    outcomes[key] = "retry" if reason == "retry" else outcome
                    self.save("review")
            except LeaseLost:
                raise
            except Exception as exc:
                self.result.setdefault("issues", {})[key] = type(exc).__name__
                outcomes[key] = "retry"
                self.save("review")
            if outcomes[key] == "retry":
                self.retry = True

    def weekly(self):
        existing = self.catalogue.rows(public=False)

        def known(subject, update_coverage=True):
            for row in existing:
                bundle = row["payload"]
                if not matching(subject, bundle) or self.schedule.rebuild(row["id"]):
                    continue
                if update_coverage and row["state"] in ("published", "draft") and key == "events":
                    # A new story can change interest in an existing route without a new map call.
                    coverage = recent_coverage(subject, exp.sources, self.base)
                    if coverage:
                        bundle["route"]["coverage"] = coverage
                        with self.catalogue.db.transaction() as conn:
                            self.guard(conn)
                            self.catalogue.save(bundle, expected_version=row["version"])
                return True
            return False

        for key in ("season", "events"):
            if key in self.data.get("done", []):
                continue
            before = len(self.ledger.rows)
            exp = self.experiment(key, key == "season")
            exp.existing = known
            try:
                if key == "season":
                    report = current_seasons(exp.base, exp)
                else:
                    if not exp.probes.get("search", {}).get("usable"):
                        exp.probe()
                        exp.save_progress()
                    if not exp.probes.get("search", {}).get("usable"):
                        raise ValueError("search_provider_unavailable")
                    if "extraction" not in exp.stage_times:
                        exp.collect()
                    exp.already_listed = lambda subject: known(subject, update_coverage=False)
                    recover_candidates(exp)
                    report = exp.generate()
                repairs = exp.collection.get("repair_rounds", []) if key == "events" else []
                extraction_issues = [error.get("reason") for error in exp.collection.get("extraction_errors", [])]
                self.result[key] = {"coverage": report["coverage"],
                                    "extraction_issues": extraction_issues,
                                    "repair_rounds": len(repairs),
                                    "repaired": sum(bool(r.get("verified")) for r in repairs), "rejected": report["pending_or_rejected"],
                                    "candidates": len(report["events"] or report.get("seasonal_anchors", [])),
                                    "verified": len(report["routes"])}
                if not exp.sources:
                    raise ValueError("missing_pages")
                for bundle in sorted(report_bundles(report), key=lambda b: -b["route"]["score"]["total"]):
                    subject = subject_model(bundle)
                    if key == "events":
                        bundle["route"]["coverage"] = recent_coverage(subject, exp.sources, self.base)
                    self.stage(bundle)
                interrupted = any(row["status"] in ("error", "missing_key") and row["kind"] in ("model", "amap")
                                  for row in self.ledger.rows[before:])
                incomplete = key == "events" and "extraction" not in exp.stage_times and self.ledger.counts["model"] < LIMITS["model"][0]
                if interrupted or incomplete or any(f.get("reason") == "invalid_model_output"
                       for rejected in report["pending_or_rejected"] if isinstance(rejected, dict)
                       for f in rejected.get("details", []) if isinstance(f, dict)):
                    self.retry = True
                else:
                    self.data.setdefault("done", []).append(key)
            except LeaseLost:
                raise
            except Exception as exc:
                self.result.setdefault(key, {})["issue"] = getattr(exc, "code", type(exc).__name__)
                self.retry = True
            finally:
                if exp.sources:
                    exp.save_progress()
                else:
                    self.data.pop(key, None)

    def publish(self):
        if self.schedule.publish:
            with self.catalogue.db.transaction() as conn:
                self.guard(conn)
                published = UpdateJobs(self.catalogue).publish_ranked(reserves=True)
                self.result.setdefault("published", {}).update(published)
                self.save("published")

    def stage(self, bundle):
        subject = subject_model(bundle)
        rows = self.catalogue.rows(public=False)
        for row in rows:
            if matching(subject, row["payload"], self.schedule.rebuild(row["id"])):
                if not self.schedule.rebuild(row["id"]):
                    return
                break
        else:
            row = None
        if row or any(old["subject_id"] == subject.id for old in rows):
            edition = getattr(subject, "valid_from", None) or subject.dates.starts
            key = f"{subject.id}:{identity(subject.venue.name)}:{edition}"
            sid = row["subject_id"] if row else sha256(key.encode()).hexdigest()[:16]
            bundle["id"] = row["id"] if row else "walk-" + sid
            bundle["subject"]["id"] = sid
            for item in [bundle["route"], *bundle["route"]["nodes"]]:
                for field in ("event_id", "seasonal_anchor_id"):
                    if item.get(field):
                        item[field] = sid
        check_bundle(bundle)
        bundle["images"] = background_photos(bundle, self.ledger)
        if not bundle["images"]:
            self.result.setdefault("missing_images", []).append(bundle["id"])
            return
        with self.catalogue.db.transaction() as conn:
            self.guard(conn)
            if row:
                self.catalogue.save(bundle, state="draft", expected_version=row["version"])
                conn.execute("DELETE FROM shanghai_now_holds WHERE id=?", (row["id"],))
            else:
                self.catalogue.save(bundle, state="draft", new_only=True)
            self.result.setdefault("drafts", []).append(bundle["id"])
            self.save("draft")


class Schedule:
    def __init__(self, catalogue, publish=False):
        self.catalogue = catalogue
        self.publish = publish
        self.db = catalogue.db
        with self.db.lock:
            self.db.conn.executescript("""
            CREATE TABLE IF NOT EXISTS shanghai_now_work(
              kind TEXT, period TEXT, token TEXT, heartbeat TEXT, attempts INTEGER,
              retry_at TEXT, checkpoint TEXT, PRIMARY KEY(kind,period));
            CREATE TABLE IF NOT EXISTS shanghai_now_holds(id TEXT PRIMARY KEY, reason TEXT);
            CREATE TABLE IF NOT EXISTS shanghai_now_nonce(id TEXT PRIMARY KEY, expires INTEGER);
            """)

    def status(self):
        with self.db.lock:
            rows = self.db.conn.execute("""
                SELECT r.*, w.heartbeat, w.attempts, w.retry_at,
                       CASE WHEN w.token IS NOT NULL THEN w.checkpoint END live
                FROM shanghai_now_runs r
                LEFT JOIN shanghai_now_work w USING(kind,period) ORDER BY r.updated DESC LIMIT 20
            """).fetchall()
        output = []
        for row in rows:
            item = {k: row[k] for k in ("kind", "period", "status", "heartbeat", "attempts", "updated", "retry_at")}
            result = json.loads(row["result"] or "{}")
            if row["live"]:
                data = json.loads(row["live"])
                result = {"stage": data.get("stage"), "counts": dict(Ledger(data.get("ledger", [])).counts)}
            output.append({**item, "result": result})
        return output

    def info(self):
        now = self.now()
        daily = now.replace(hour=2, minute=0, second=0, microsecond=0)
        weekly = daily.replace(hour=3) - timedelta(days=now.weekday())
        return {"timezone": "Asia/Shanghai", "auto_publish": self.publish,
                "next_daily": (daily if daily > now else daily + timedelta(days=1)).isoformat(),
                "next_weekly": (weekly if weekly > now else weekly + timedelta(days=7)).isoformat(),
                "runs": self.status()}

    def hold(self, key):
        with self.db.lock:
            row = self.db.conn.execute("SELECT reason FROM shanghai_now_holds WHERE id=?", (key,)).fetchone()
            return row[0] if row else None

    def rebuild(self, key):
        with self.db.lock:
            return bool(self.db.conn.execute("SELECT 1 FROM shanghai_now_holds WHERE id=? AND reason='location'", (key,)).fetchone())

    def now(self):
        return self.catalogue.clock().astimezone(SHANGHAI)

    def claim(self, kind, period, resume):
        now = self.now()
        with self.db.transaction() as conn:
            for active in conn.execute("SELECT * FROM shanghai_now_work WHERE token IS NOT NULL"):
                if now - datetime.fromisoformat(active["heartbeat"]) < LEASE:
                    return None
                conn.execute("UPDATE shanghai_now_work SET token=NULL WHERE token=?", (active["token"],))
            row = conn.execute("SELECT * FROM shanghai_now_work WHERE kind=? AND period=?", (kind, period)).fetchone()
            if row:
                prior = conn.execute("SELECT status FROM shanghai_now_runs WHERE kind=? AND period=?", (kind, period)).fetchone()
                if prior[0] in ("complete", "budget_exhausted"):
                    return None
                if not resume and (row["attempts"] > len(RETRIES) or row["retry_at"] and now.isoformat() < row["retry_at"]):
                    return None
            attempts = row["attempts"] + 1 if row else 1
            data = json.loads(row["checkpoint"]) if row else {}
            if not data:
                data = {"base": now.date().isoformat()}
            elif data.get("last_day", data["base"]) != now.date().isoformat():
                # Retain completed work and the original 14-day window across midnight.
                # Seasonal research is tied to its observation day and must be refreshed.
                data.pop("season", None)
            data["last_day"] = now.date().isoformat()
            # Keep version history and summaries. Old raw research pages are no longer resumable.
            conn.execute("""UPDATE shanghai_now_work SET checkpoint='{}'
                WHERE token IS NULL AND heartbeat < ? AND checkpoint <> '{}' """,
                ((now - timedelta(days=14)).isoformat(),))
            token = uuid.uuid4().hex
            conn.execute("INSERT OR REPLACE INTO shanghai_now_work VALUES(?,?,?,?,?,?,?)",
                         (kind, period, token, now.isoformat(), attempts, None, encode(data)))
            conn.execute("INSERT OR REPLACE INTO shanghai_now_runs VALUES(?,?,?,?,?)",
                         (kind, period, "running", now.isoformat(), None))
            return Run(self, kind, period, token, data)

    def execute(self, kind, period, resume=False):
        run = self.claim(kind, period, resume)
        if not run:
            return "skipped"
        stop = threading.Event()
        def beat():
            while not stop.wait(30):
                with self.db.transaction() as conn:
                    conn.execute("UPDATE shanghai_now_work SET heartbeat=? WHERE token=?", (self.now().isoformat(), run.token))
        worker = threading.Thread(target=beat, daemon=True)
        worker.start()
        try:
            getattr(run, kind)()
            run.publish()
            count = len(self.catalogue.catalogue())
            run.result.update(home_count=count, below_target=count < 3)
            status = "partial" if run.retry else "complete"
        except LeaseLost:
            return "superseded"
        except Exception as exc:
            LOG.error("Shanghai Now job failed: %s", type(exc).__name__)
            status = "failed"
            run.result["error"] = type(exc).__name__
        finally:
            stop.set()
            worker.join()
        if any(run.ledger.counts[k] >= hard for k, (_, hard) in LIMITS.items()):
            status = "budget_exhausted"
        now = self.now()
        with self.db.transaction() as conn:
            run.guard(conn)
            attempt = conn.execute("SELECT attempts FROM shanghai_now_work WHERE token=?", (run.token,)).fetchone()[0]
            retry = None
            if status in ("partial", "failed") and attempt <= len(RETRIES):
                retry = (now + timedelta(hours=RETRIES[attempt-1])).isoformat()
            costs = [r["estimated_usd"] for r in run.ledger.rows if r.get("estimated_usd") is not None]
            run.result.update(by_stage=run.ledger.snapshot()["by_stage"], actual_bill_usd=None, counts=dict(run.ledger.counts), retry_at=retry, attempt=attempt,
                              estimated_usd=round(sum(costs), 6) if costs else None)
            run.save(status)
            conn.execute("UPDATE shanghai_now_work SET token=NULL,retry_at=? WHERE token=?", (retry, run.token))
            conn.execute("UPDATE shanghai_now_runs SET status=?,updated=?,result=? WHERE kind=? AND period=?",
                         (status, now.isoformat(), encode(run.result), kind, period))
        print(encode(dict(job=kind, period=period, status=status, counts=run.result["counts"], retry=retry,
                          estimated_usd=run.result["estimated_usd"], published=list(run.result.get("published", {})),
                          home_count=run.result.get("home_count"), below_target=run.result.get("below_target"),
                          reviews=run.result.get("reviews"), error=run.result.get("error"),
                          discovery={k: {field: run.result[k].get(field) for field in ("candidates", "verified", "repair_rounds", "repaired", "extraction_issues", "issue")}
                                     for k in ("events", "season") if k in run.result})), flush=True)
        return status

    def tick(self, action="tick"):
        now = self.now()
        today = now.date()
        week = today.strftime("%G-W%V")
        result = {}
        if action == "resume":
            active = {(r["kind"], r["period"]) for r in self.status()}
            return {kind: self.execute(kind, period, True) for kind, period in
                    (("daily", today.isoformat()), ("weekly", week)) if (kind, period) in active}
        if action in ("daily", "bootstrap") or action == "tick" and now.hour >= 2:
            result["daily"] = self.execute("daily", today.isoformat())
        if action in ("weekly", "bootstrap") or action == "tick" and (today.weekday() or now.hour >= 3):
            result["weekly"] = self.execute("weekly", week)
        return result
