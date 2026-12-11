"""Manual Phase 3 jobs. The public catalogue never calls providers."""

from datetime import date, datetime, timedelta
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, build_opener

from research.shanghai_now.autonomous import AutonomousExperiment, CASES, TERM_HINTS, query_for_gap
from research.shanghai_now.events import Claims, Source, event_key, identity, reconcile, source_rank, source_url
from research.shanghai_now.experiment import EXTRACT, Experiment, matches_closure
from research.shanghai_now.providers import NoForeignRedirects, ProviderError
from research.shanghai_now.routes import PlacePool, diverse_routes, route_theme
from research.shanghai_now.seasonal import SeasonalAnchor

from .http_api import WALK_PHOTO_SOURCES
from .shanghai_now import availability, subject_model


ROOT = Path(__file__).resolve().parents[1]
PHOTO_HOSTS = {urlsplit(url).hostname for url in WALK_PHOTO_SOURCES.split()}
GAP_FIELDS = ("dates", "venue", "hours", "admission", "features")
SEASON_HOURS = ("hours", "admission", "access")
SEASON_FEATURES = re.compile(r"银杏|黄连木|鸡爪槭|枫叶|红枫|梧桐|落羽杉|水杉|乌桕|桂花|樱花|荷花|腊梅|梅花|海棠|紫薇|杜鹃|玉兰|绣球|月季")


def report_bundles(report, *, require_notice_search=True):
    subjects = {row["id"]: row for row in [*report["events"], *report.get("seasonal_anchors", [])]}
    for route in report["routes"]:
        key = route.get("event_id") or route.get("seasonal_anchor_id")
        subject = subjects[key]
        review = report["rechecks"][key]
        if review["status"] != "confirmed" or require_notice_search and review["notice_search"] != "searched":
            continue
        if not route.get("description_en") or any(not node.get("experience_en") for node in route["nodes"]):
            continue
        description = {"zh": route["description"], "en": route["description_en"]}
        nodes = [{**node, "description": {"zh": node["experience"], "en": node["experience_en"]}} for node in route["nodes"]]
        yield {"id": "walk-" + key, "subject": subject, "route": {**route, "nodes": nodes}, "checked_at": review["checked_at"],
               "introduction": description, "description": description,
               "places": {stop["place_id"]: report["places"][stop["place_id"]] for stop in route["nodes"]},
               "sources": {sid: report["sources"][sid] for sid in route["source_ids"]}, "images": []}


class ArticleImage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.image = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and attrs.get("property") == "og:image" and not self.image:
            self.image = attrs.get("content")


def background_photos(bundle):
    """Select published references once, using rendered-place assets as fallback."""
    photos = []
    for row in bundle["sources"].values():
        url = source_url(row["url"])
        if not url or source_rank(url) < 3:
            continue
        try:
            with build_opener(NoForeignRedirects).open(Request(url, headers={"User-Agent": "TraceMate/1.0"}), timeout=6) as page:
                if page.headers.get_content_type() != "text/html":
                    continue
                parser = ArticleImage()
                parser.feed(page.read(500_000).decode(page.headers.get_content_charset() or "utf-8", errors="replace"))
                target = urljoin(page.geturl(), parser.image or "")
        except (OSError, ValueError, LookupError):
            continue
        image_url = urlsplit(target)
        if (image_url.scheme == "https" and image_url.hostname in PHOTO_HOSTS and not image_url.username and not image_url.password and
                not re.search(r"logo|favicon|qrcode|placeholder", image_url.path, re.I) and not any(image["src"] == target for image in photos)):
            photos.append({"src": target, "source_url": url, "alt": row["title"], "credit": row["title"],
                           "year": (row.get("published_on") or "")[:4] or None})
        if len(photos) >= 3:
            break
    manifest = json.loads((ROOT / "data" / "poi_images.json").read_text(encoding="utf-8"))["records"]
    catalogue_images = {row["poi_id"]: row["image_url"] for row in manifest
                        if row.get("reviewed") and str(row.get("image_url")).startswith("/assets/")}
    for place in bundle["places"].values():
        src = catalogue_images.get(place.get("core_poi_id"))
        if src and not any(image["src"] == src for image in photos):
            photos.append({"src": src, "alt": place["name"], "credit": "TraceMate", "place_id": place["place_id"]})
    return photos[:5]


def event_gaps(exp):
    """One focused retry for each of a small number of promising candidates."""
    _, gaps = reconcile(exp.claims, exp.sources, exp.base, exp.now)
    attempted = set()
    for pending in gaps:
        name = pending.get("event", "")
        reasons = pending.get("details") or []
        fields = [key for key in GAP_FIELDS if any(key in reason for reason in reasons)]
        if not name or not fields or name in attempted or len(attempted) >= 3:
            continue
        attempted.add(name)
        query = "上海 " + name[:42] + " " + " ".join(TERM_HINTS[k] for k in fields[:3])
        try:
            leads = exp.web.search(query[:110], stage="evidence_gap_search")
        except ProviderError:
            continue
        originals = [source for source in exp.sources.values() if name in source.text][:3]
        for lead in sorted(leads, key=lambda row: -source_rank(row["url"]))[:3]:
            if not source_rank(lead["url"]):
                continue
            try:
                source = exp.web.fetch(lead, stage="evidence_gap_search")
            except ProviderError:
                continue
            if source:
                exp.merge_lead(lead, name)
                exp.sources[source.id] = source
                if source not in originals:
                    originals.append(source)
        if not originals:
            continue
        result = exp.structured("evidence_gap_search", "record_events", Claims, {
            "as_of": exp.base.isoformat(), "focus": name, "evidence_gaps": reasons,
            "sources": [{"source_id": row.id, "url": row.url, "title": row.title, "page_text": row.text[:7600]}
                        for row in originals],
        }, EXTRACT)
        if isinstance(result, Claims):
            exp.claims.extend(claim for claim in result.events if event_key(claim.name) == event_key(name))


def current_seasons(base):
    exp = AutonomousExperiment(base)
    exp.cases = {"seasonal": {"goal": CASES["seasonal"], "rounds": []}}
    exp.research()
    anchors, gaps = exp.outcomes("seasonal")
    pool = PlacePool(exp.maps)
    routes = []
    for anchor in anchors[:2]:
        try:
            pid = pool.anchor(anchor)
            if not pid:
                continue
            anchor.place_id = pid
            options = pool.nearby(anchor, pid, autonomous=True)
            drafts, _ = exp.propose(anchor, pool, options, {}, rounds_limit=2)
            if not drafts:
                continue
            exp.review(anchor)
            routes.extend(drafts)
        except (ProviderError, ValueError):
            continue
    report = exp.report((), gaps, diverse_routes(routes, 1), pool.places, "complete")
    report["seasonal_anchors"] = [row.model_dump(mode="json") for row in anchors]
    return report


def successful_review(exp, bundle):
    """Refresh all evidence quotes and the current change search."""
    subject = subject_model(bundle)
    for field_refs in subject.citations.values():
        for ref in field_refs:
            if ref.source_id in exp.sources:
                continue
            metadata = bundle["sources"][ref.source_id]
            published = date.fromisoformat(metadata["published_on"]) if metadata.get("published_on") else None
            exp.sources[ref.source_id] = Source(
                url=metadata["url"], title=metadata["title"], published_on=published,
                retrieved_at=datetime.fromisoformat(bundle["checked_at"]) if bundle.get("checked_at") else exp.now,
                channels=metadata.get("channels", []), reading=metadata.get("reading", "deepseek_fetch"),
                text="\n".join(item.quote for refs in subject.citations.values() for item in refs if item.source_id == ref.source_id),
            )
    exp.rechecks.pop(subject.id, None)
    return exp.review(subject)


def next_observation(bundle, base):
    """Seek a newer report for the same verified viewing area."""
    prior = subject_model(bundle)
    exp = AutonomousExperiment(base)
    stage = "seasonal_access_search"
    case = "seasonal"
    venue = prior.venue.name
    # Carry only previously confirmed opening/entry pages into the narrow
    # refresh. The new observation itself must come from a fresh search.
    ids = {ref.source_id for key in SEASON_HOURS for ref in prior.citations.get(key, [])}
    for sid in ids:
        row = bundle["sources"][sid]
        lead = {"url": row["url"], "title": row["title"], "channels": ["deepseek_search"], "topics": [case]}
        exp.merge_lead(lead, case)
        source = exp.web.fetch(exp.leads[lead["url"]], stage=stage)
        if source:
            exp.sources[source.id] = source
            exp.attempted_urls.add(lead["url"])
    exp.cases[case]["gap_venue"] = venue
    exp.search(case, query_for_gap(case, base, ("missing_current_landscape_observation",), 2, venue), stage)
    added = exp.retrieve(case, stage, 3, venue=venue)
    exp.extract(case, stage, added, ("missing_current_landscape_observation",))
    anchors, _ = exp.outcomes(case)
    known = set(SEASON_FEATURES.findall(prior.landscape))
    newer = next((row for row in anchors if identity(row.venue.name) == identity(venue) and row.observed_on > prior.observed_on and
                  (identity(row.landscape) == identity(prior.landscape) or known and known <= set(SEASON_FEATURES.findall(row.landscape)))), None)
    if not newer:
        return None
    newer.id, newer.place_id = prior.id, prior.place_id
    exp.probes = {"search": {"usable": True}, "fetch": {"usable": True}}
    review = exp.review(newer)
    if review["status"] != "confirmed" or review["notice_search"] != "searched":
        return None
    source_ids = {ref.source_id for refs in newer.citations.values() for ref in refs}
    report = exp.report()
    return {**bundle, "subject": newer.model_dump(mode="json"), "checked_at": review["checked_at"],
            "sources": {sid: report["sources"][sid] for sid in source_ids}, "season_note": None}


class UpdateJobs:
    def __init__(self, catalogue):
        self.catalogue = catalogue

    def once(self, kind, period, action):
        db = self.catalogue.db
        now = self.catalogue.clock()
        with db.transaction() as conn:
            row = conn.execute("SELECT * FROM shanghai_now_runs WHERE kind=? AND period=?", (kind, period)).fetchone()
            if row and row["status"] == "complete":
                return {"already_completed": True, **json.loads(row["result"])}
            if row and row["status"] == "running" and now - datetime.fromisoformat(row["updated"]) < timedelta(minutes=30):
                raise ValueError("update_already_running")
            conn.execute("INSERT OR REPLACE INTO shanghai_now_runs VALUES(?,?,?,?,?)", (kind, period, "running", now.isoformat(), None))
        try:
            result = action()
        except Exception:
            self.finish(kind, period, "failed", {})
            raise
        self.finish(kind, period, "complete", result)
        return result

    def finish(self, kind, period, state, result):
        with self.catalogue.db.transaction() as conn:
            conn.execute("UPDATE shanghai_now_runs SET status=?,updated=?,result=? WHERE kind=? AND period=?",
                         (state, self.catalogue.clock().isoformat(), json.dumps(result, ensure_ascii=False), kind, period))

    def discover(self, base):
        def collect():
            exp = Experiment(base)
            exp.product = True
            exp.probe()
            if not exp.probes.get("search", {}).get("usable"):
                raise ValueError("search_provider_unavailable")
            exp.collect()
            event_gaps(exp)
            reports = (exp.generate(), current_seasons(base))
            found = []
            already = {row["payload"]["subject"]["id"] for row in self.catalogue.rows(public=False)}
            for report in reports:
                for bundle in report_bundles(report):
                    if bundle["subject"]["id"] in already:
                        continue
                    bundle["images"] = background_photos(bundle)
                    self.catalogue.save(bundle, state="draft", new_only=True)
                    already.add(bundle["subject"]["id"])
                    found.append(bundle["id"])
            return {"drafts": found}
        week = base.isocalendar()
        return self.once("discover", f"{week.year}-W{week.week:02d}", collect)

    def review(self, base, route_id=None):
        def check():
            exp = Experiment(base)
            exp.product = True
            exp.probes = {"search": {"usable": True}, "fetch": {"usable": True}}
            output = {}
            for row in self.catalogue.rows(route_id, public=False):
                if row["state"] in ("cancelled", "archived"):
                    continue
                bundle, key = row["payload"], row["id"]
                subject = subject_model(bundle)
                if not isinstance(subject, SeasonalAnchor) and subject.dates.ends < base:
                    output[key] = "expired"
                    continue
                try:
                    review = successful_review(exp, bundle)
                    if review["status"] == "confirmed" and review["notice_search"] == "searched":
                        updated = {**bundle, "checked_at": review["checked_at"]}
                        if isinstance(subject, SeasonalAnchor) and subject.valid_through <= base + timedelta(days=2):
                            updated = next_observation(updated, base) or updated
                        self.catalogue.save(updated, expected_version=row["version"])
                        output[key] = "confirmed"
                    elif any(change["reason"] in ("possible_cancellation_notice", "closure_or_schedule_change", "changed_primary_evidence")
                             for change in review["changes"]):
                        evidence = [page for page in exp.sources.values()
                                    if matches_closure(subject.name, page.text, page.title) and
                                    re.search(r"取消举办|活动取消|\bcancelled\b|\bcanceled\b", page.text, re.I)]
                        state = "cancelled" if evidence and row["state"] == "published" else "paused"
                        self.catalogue.save(bundle, state=state, expected_version=row["version"])
                        output[key] = state
                    else:
                        output[key] = "previous_evidence_retained"
                except (ValueError, ProviderError):
                    output[key] = "previous_evidence_retained"
            return output
        return self.once("review", base.isoformat(), check) if route_id is None else check()

    def change_state(self, route_id, state):
        current = self.catalogue.get(route_id, public=False)
        bundle = current["payload"]
        if state == "published" and current["state"] in ("cancelled", "archived"):
            raise ValueError("walk_no_longer_publishable")
        if state == "published" and not availability(bundle, state, self.catalogue.clock())[0]["can_preview"]:
            raise ValueError("walk_review_required")
        return self.catalogue.save(bundle, state=state, expected_version=current["version"])

    def publish_ranked(self):
        now = self.catalogue.clock()
        rows = [row for row in self.catalogue.rows(public=False) if row["state"] in ("published", "draft")]
        eligible = [{**row["payload"]["route"], "id": row["id"]} for row in rows
                    if availability(row["payload"], "published", now)[0]["can_preview"]]
        chosen = {row["id"] for row in diverse_routes(eligible, 6)}
        return {row["id"]: self.catalogue.save(row["payload"], state="published", expected_version=row["version"])
                for row in rows if row["id"] in chosen and row["state"] == "draft"}
