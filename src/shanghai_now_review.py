"""Lightweight rechecks of published facts, with targeted repair for changed pages."""
import re
from datetime import timedelta

from research.shanghai_now.events import Claims, event_key, reconcile, source_rank
from research.shanghai_now.experiment import EXTRACT, matches_closure, recent_coverage
from research.shanghai_now.seasonal import SeasonalAnchor
from .shanghai_now import subject_model, availability
from .shanghai_now_jobs import successful_review, next_observation


def confirmed_cancellation(subject, sources):
    for page in sources.values():
        if source_rank(page.url) < 3:
            continue
        for line in page.text.splitlines():
            if (matches_closure(subject.name, line, "") and
                    re.search(r"取消举办|活动取消|\bcancelled\b|\bcanceled\b", line, re.I)):
                return True
    return False


def repair(exp, prior, bundle):
    pages = [{"source_id": page.id, "url": page.url, "title": page.title, "page_text": page.text[:9800]}
             for page in exp.sources.values() if page.id in bundle["sources"]]
    result = exp.structured("schedule_repair", "record_events", Claims,
                            {"focus": prior.name, "as_of": exp.base.isoformat(), "sources": pages}, EXTRACT,
                            reason="复核变更的活动日期、场所和开放规则")
    if not isinstance(result, Claims):
        return None, "retry"
    events, _ = reconcile(result.events, exp.sources, exp.base, exp.now)
    candidates = [ev for ev in events if event_key(ev.name) == event_key(prior.name)
                  and ev.dates.starts.year == prior.dates.starts.year and ev.session_start == prior.session_start]
    if len(candidates) != 1:
        return None, "schedule"
    event = candidates[0]
    if event.venue.model_dump(exclude={"closed_through"}) != prior.venue.model_dump(exclude={"closed_through"}):
        return None, "location"
    event.id, event.place_id = prior.id, prior.place_id
    review = exp.review(event)
    if review["status"] != "confirmed" or review["notice_search"] != "searched":
        return None, "schedule"
    refs = {ref.source_id for items in event.citations.values() for ref in items}
    sources = exp.report()["sources"]
    return {**bundle, "subject": event.model_dump(mode="json"), "checked_at": review["checked_at"],
            "sources": {key: sources[key] for key in refs}, "admission_note": None}, None


def inspect_route(run, row, hold):
    base, bundle = run.base, row["payload"]
    subject = subject_model(bundle)
    seasonal = isinstance(subject, SeasonalAnchor)
    end = subject.valid_through if seasonal else subject.dates.ends
    if end < base - timedelta(days=30):
        return "archived", bundle, None
    if end < base and (not seasonal or end < base - timedelta(days=7)):
        return "expired", bundle, None
    exp = run.experiment("audit:" + row["id"])
    exp.probes = {"search": {"usable": True}, "fetch": {"usable": True}}
    review = successful_review(exp, bundle)
    reasons = {change["reason"] for change in review["changes"]}
    changed = "changed_primary_evidence" in reasons
    notice = reasons.intersection({"closure_or_schedule_change", "possible_cancellation_notice"})
    if notice or changed:
        notices = {change.get("url") for change in review["changes"] if change.get("readable")}
        affected = {change.get("source_id") for change in review["changes"]
                    if change["reason"] in ("changed_primary_evidence", "closure_or_schedule_change")}
        current = {sid: page for sid, page in exp.sources.items() if sid in affected or page.url in notices}
        if not seasonal and confirmed_cancellation(subject, current):
            return "cancelled", bundle, None
        if notice:
            return "paused", bundle, "retry" if any(c.get("readable") is False for c in review["changes"]) else "notice"
        if seasonal:
            updated = next_observation(bundle, base, run.experiment("observation:" + row["id"], True))
            if not updated:
                return "paused", bundle, "schedule"
        elif reasons != {"changed_primary_evidence"}:
            return "paused", bundle, "retry"
        else:
            updated, reason = repair(exp, subject, bundle)
            if reason:
                return "paused", bundle, reason
    elif review["status"] != "confirmed" or review["notice_search"] != "searched":
        return "retry", bundle, hold
    else:
        updated = {**bundle, "checked_at": review["checked_at"]}
    if seasonal and not changed and end <= base + timedelta(days=2):
        newer = next_observation(updated, base, run.experiment("observation:" + row["id"], True))
        if newer:
            newer["route"] = {**newer["route"], "seasonal_anchor_id": subject.id}
            updated = newer
    if not seasonal:
        old = {item["publisher"]: item for item in updated["route"].get("coverage", [])
               if (base - timedelta(days=13)).isoformat() <= item["date"] <= base.isoformat()}
        for item in recent_coverage(subject_model(updated), exp.sources, base):
            old[item["publisher"]] = item
        updated["route"] = {**updated["route"], "coverage": list(old.values())}
    status, slots = availability(updated, "published", run.catalogue.clock())
    if not slots:
        return ("expired" if status["reason"] == "activity_ended" else "paused"), updated, "schedule"
    updated["route"] = {**updated["route"], "experience_slots": slots, "valid_from": slots[0]["date"],
                        "valid_through": slots[-1]["date"], "source_ids": sorted(updated["sources"])}
    return "confirmed", updated, None
