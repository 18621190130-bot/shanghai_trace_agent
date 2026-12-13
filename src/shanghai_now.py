"""Published Shanghai Now walks, backed by the application's SQLite database."""

from datetime import datetime, timedelta
import json
from math import ceil
from pathlib import Path
import re

from research.lab_domain import digest
from research.lab_maps import distance
from research.shanghai_now.events import Event, SHANGHAI, minutes, publisher_id, source_url, utcnow, window_days
from research.shanghai_now.routes import diverse_routes, feasible_slots, non_pedestrian_leg, valid_walk
from research.shanghai_now.seasonal import SeasonalAnchor


LAUNCH = Path(__file__).resolve().parents[1] / "data" / "shanghai_now_launch.json"
# Existing published snapshots predate photo capture. Match only by verified AMap ID.
LAUNCH_PHOTOS = json.loads(LAUNCH.with_name("shanghai_now_place_photos.json").read_text(encoding="utf-8"))
EVENT_EVIDENCE_TTL = timedelta(days=7)
STATES = {"draft", "published", "paused", "cancelled", "archived"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS shanghai_now_holds(id TEXT PRIMARY KEY, reason TEXT);
CREATE TABLE IF NOT EXISTS shanghai_now_subjects (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shanghai_now_places (
    id TEXT PRIMARY KEY, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shanghai_now_routes (
    id TEXT PRIMARY KEY, subject_id TEXT NOT NULL REFERENCES shanghai_now_subjects(id),
    version INTEGER NOT NULL, state TEXT NOT NULL, has_published INTEGER NOT NULL CHECK(has_published IN (0,1))
);
CREATE TABLE IF NOT EXISTS shanghai_now_versions (
    route_id TEXT NOT NULL REFERENCES shanghai_now_routes(id), version INTEGER NOT NULL,
    payload TEXT NOT NULL, digest TEXT NOT NULL, PRIMARY KEY (route_id, version)
);
CREATE TABLE IF NOT EXISTS shanghai_now_runs (
    kind TEXT NOT NULL, period TEXT NOT NULL, status TEXT NOT NULL,
    updated TEXT NOT NULL, result TEXT, PRIMARY KEY (kind, period)
);
"""


def subject_model(bundle):
    if not bundle["route"].get("seasonal_anchor_id"):
        return Event.model_validate(bundle["subject"])
    subject = SeasonalAnchor.model_validate(bundle["subject"])
    # Apply the observation cap even to imported snapshots and their departure slots.
    subject.valid_through = min(subject.valid_through, subject.observed_on + timedelta(days=6))
    return subject


def same_location(a, b):
    return all(point and point.get("coordinate_system") == "GCJ02" for point in (a, b)) and distance(a, b) <= 5


def check_bundle(bundle):
    route, places = bundle["route"], bundle["places"]
    subject = subject_model(bundle)
    expected_role = getattr(subject, "anchor_role", "event_anchor")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", bundle["id"]):
        raise ValueError("invalid_walk_id")
    if not route["title_zh"] or not route["title_en"] or not route["description"]:
        raise ValueError("missing_walk_editorial")
    # Keep the edition and spatial identity bound to the validated node.
    nodes = route["nodes"]
    anchors = [node for node in nodes if node["role"] in ("event_anchor", "seasonal_anchor")]
    ids = [node["place_id"] for node in nodes]
    if (len(anchors) != 1 or anchors[0]["role"] != expected_role or
            (route.get("seasonal_anchor_id") or route.get("event_id")) != subject.id or
            anchors[0]["place_id"] != subject.place_id or len(ids) < 3 or len(ids) != len(set(ids))):
        raise ValueError("invalid_walk_anchor")
    if expected_role == "seasonal_anchor" and not any(node.get("urban_companion") for node in nodes):
        raise ValueError("seasonal_walk_needs_urban_companion")
    remaining = iter(route["legs"])
    previous = None
    for pid in ids:
        place = places[pid]
        if place["kind"] not in ("point", "segment", "area") or not place["verified_at"]:
            raise ValueError("unverified_walk_place")
        if previous is not None:
            check_leg(next(remaining, None), "connector", previous, pid, places[previous]["exit"], place["entry"])
        if place["kind"] == "segment":
            check_leg(next(remaining, None), "segment", pid, pid, place["entry"], place["exit"])
        previous = pid
    if next(remaining, None):
        raise ValueError("extra_walk_leg")
    for refs in subject.citations.values():
        if any(not source_url(bundle["sources"][ref.source_id]["url"]) for ref in refs):
            raise ValueError("invalid_walk_source")
    if bundle.get("checked_at") and datetime.fromisoformat(bundle["checked_at"]).utcoffset() is None:
        raise ValueError("invalid_walk_review_timestamp")


def check_leg(leg, kind, origin, target, entry, exit_):
    if (not leg or leg["provider"] != "amap" or leg["kind"] != kind or leg["to_place_id"] != target or
            kind == "connector" and leg["from_place_id"] != origin or not valid_walk(leg) or non_pedestrian_leg(leg) or
            not same_location(entry, leg["origin"]) or not same_location(exit_, leg["destination"])):
        raise ValueError("unverified_walk_leg")


def timing(stops, legs, *, anchor, key, dwell_key):
    """Account for every connector, every segment traversal and all prior stays."""
    walk = sum(leg["minutes"] for leg in legs)
    stay = sum(stop[dwell_key] for stop in stops)
    offset, dwell = 0, 0
    for stop in stops:
        incoming = [leg for leg in legs if leg[key] == stop[key]]
        offset += sum(leg["minutes"] for leg in incoming if leg["kind"] == "connector")
        internal = sum(leg["minutes"] for leg in incoming if leg["kind"] == "segment")
        if stop[key] == anchor:
            dwell = stop[dwell_key] + internal
            break
        offset += stop[dwell_key] + internal
    return ceil(offset), ceil(dwell), ceil(walk + stay)


def availability(bundle, state, now, *, route_timing=None):
    subject = subject_model(bundle)
    local = now.astimezone(SHANGHAI)
    seasonal = isinstance(subject, SeasonalAnchor)
    starts, ends = (subject.valid_from, subject.valid_through) if seasonal else (subject.dates.starts, subject.dates.ends)
    checked_at = datetime.fromisoformat(bundle["checked_at"]) if bundle.get("checked_at") else None
    expiry = None
    if checked_at is not None:
        if seasonal:
            # Re-reading a report cannot renew the landscape observation.
            expiry = datetime.combine(ends + timedelta(days=1), datetime.min.time(), SHANGHAI)
        else:
            expiry = (checked_at + EVENT_EVIDENCE_TTL).astimezone(SHANGHAI)
    result = {"status": state, "can_preview": False, "next_slot": None,
              "activity_from": None if not seasonal and subject.ongoing else starts.isoformat(), "activity_through": ends.isoformat(),
              "checked_at": bundle.get("checked_at"), "evidence_expires_at": expiry.isoformat() if expiry else None}
    if state != "published":
        return result, []
    if local.date() > ends:
        return {**result, "status": "expired", "reason": "activity_ended"}, []
    if expiry is None or local >= expiry or checked_at > now + timedelta(minutes=5):
        return {**result, "status": "expired", "reason": "evidence_expired"}, []
    route = bundle["route"]
    if route_timing is None:
        legs = [{**leg, "place_id": leg["to_place_id"]} for leg in route["legs"]]
        route_timing = timing(route["nodes"], legs, anchor=subject.place_id, key="place_id", dwell_key="stay_min")
    offset, dwell, total = route_timing
    preferred = minutes(bundle.get("preferred_start", "13:30"))
    slots = feasible_slots(subject, local.date(), local, offset=offset, dwell=dwell, total=total, preferred=preferred)
    if not slots:
        return {**result, "status": "paused", "reason": "no_verified_dates"}, []
    return {**result, "status": "upcoming" if slots[0]["date"] > local.date().isoformat() else "active",
            "can_preview": True, "next_slot": slots[0]}, slots


def home_calendar(subject, today):
    """Publish opening facts separately from route departure slots."""
    seasonal = isinstance(subject, SeasonalAnchor)
    starts, ends = (subject.valid_from, subject.valid_through) if seasonal else (subject.dates.starts, subject.dates.ends)
    session = subject.session_start.astimezone(SHANGHAI) if not seasonal and subject.session_start else None
    days = {}
    for day in window_days(today):
        if not starts <= day <= ends:
            continue
        closed = (subject.venue.closed_through and day <= subject.venue.closed_through) or (session and day != session.date())
        days[day.isoformat()] = [] if closed else [[hours.opens, hours.closes] for hours in subject.schedule.for_day(day)]
    return {"days": days, "session_start": session.isoformat() if session else None,
            "basis": subject.scheduling_basis if seasonal else "published_hours"}


SEASON_APPEARANCES = (
    ("snow", re.compile(r"雪景|积雪|雪后|初雪|\b(?:snow|snowy|snowfall)\b", re.I)),
    ("foliage", re.compile(r"秋色|色叶|彩叶|红叶|落叶|枫红|叶片(?:变色|转红|转黄)|autumn colou?r|fall foliage|changing leaves", re.I)),
    ("bloom", re.compile(r"赏花|花开|开花|花期|花海|盛花|盛开|绽放|花.{0,4}盛放|blossom|in bloom", re.I)),
    ("greenery", re.compile(r"绿意|绿荫|树荫|浓荫|新绿|葱郁|常绿|greenery|lush|green leaves", re.I)),
)
SEASON_PLANT_NAMES = {
    "银杏": "Ginkgo", "黄连木": "Chinese pistache", "鸡爪槭": "Japanese maple",
    "落羽杉": "Bald cypress", "水杉": "Dawn redwood", "乌桕": "Chinese tallow",
    "樱花": "Cherry blossoms", "玉兰": "Magnolia", "梅花": "Plum blossoms",
    "荷花": "Lotus", "绣球": "Hydrangeas", "桂花": "Sweet osmanthus",
}


def home_seasonal_highlight(anchor, note):
    """Summarize the published anchor without supplying new observation facts."""
    landscape = anchor.landscape.strip()
    evidence = " ".join(ref.quote for ref in anchor.citations.get("observation", ()))
    if not landscape or not evidence:
        return None
    appearance = next((kind for kind, pattern in SEASON_APPEARANCES if pattern.search(landscape)), None)
    observed = evidence.casefold()
    matched = sorted((landscape.index(name), name, english) for name, english in SEASON_PLANT_NAMES.items()
                     if name in landscape and (name in evidence or english.casefold() in observed))
    return {"appearance": appearance, "landscape": landscape, "note": note,
            "plants": [{"zh": name, "en": english} for _, name, english in matched[:3]]}


def walk_presentation(bundle, today):
    subject = subject_model(bundle)
    fields = {"home_calendar": home_calendar(subject, today)}
    if isinstance(subject, SeasonalAnchor):
        fields["seasonal_highlight"] = home_seasonal_highlight(subject, bundle.get("season_note"))
    return fields


def ranking_fields(bundle, today):
    route = bundle["route"]
    subject = bundle["subject"]
    coverage = route.get("coverage")
    if coverage is None:
        names = {ref["source_id"] for ref in subject["citations"].get("name", [])}
        coverage = [{"publisher": publisher_id(source["url"]), "date": source.get("published_on")}
                    for sid, source in bundle["sources"].items() if sid in names]
    start = (today - timedelta(days=13)).isoformat()
    publishers = {item["publisher"] for item in coverage if start <= (item["date"] or "") <= today.isoformat()}
    # A single official listing is evidence of the activity, not evidence of high public interest.
    attention = min(3, max(0, len(publishers) - 1)) if route.get("event_id") else 0
    return {"attention": attention, "anchor_id": subject["place_id"],
            "stop_ids": [node["place_id"] for node in route["nodes"]]}


class ShanghaiNow:
    def __init__(self, database, *, seed=LAUNCH, clock=utcnow):
        self.db = database
        self.clock = clock
        with self.db.lock:
            self.db.conn.executescript(SCHEMA)
        if seed and seed.is_file():
            for bundle in json.loads(seed.read_text(encoding="utf-8"))["walks"]:
                self.save(bundle, state="published", new_only=True)

    def save(self, bundle, *, state=None, new_only=False, expected_version=None):
        check_bundle(bundle)
        if state is not None and state not in STATES:
            raise ValueError("invalid_publication_state")
        key, subject = bundle["id"], bundle["subject"]
        with self.db.transaction() as conn:
            current = conn.execute("SELECT * FROM shanghai_now_routes WHERE id=?", (key,)).fetchone()
            if current and new_only:
                return current["version"]
            if expected_version is not None and (not current or expected_version != current["version"]):
                raise ValueError("stale_walk_version")
            if current and current["subject_id"] != subject["id"]:
                raise ValueError("walk_edition_changed")
            state = state or (current["state"] if current else "draft")
            if state == "published" and not bundle.get("checked_at"):
                raise ValueError("walk_review_required")
            conn.execute("INSERT INTO shanghai_now_subjects VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                         (subject["id"], "seasonal" if bundle["route"].get("seasonal_anchor_id") else "event", json.dumps(subject, ensure_ascii=False)))
            for pid, place in bundle["places"].items():
                conn.execute("INSERT INTO shanghai_now_places VALUES(?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                             (pid, json.dumps(place, ensure_ascii=False)))
            signature = digest(bundle)
            if current:
                saved, = conn.execute("SELECT digest FROM shanghai_now_versions WHERE route_id=? AND version=?",
                                      (key, current["version"])).fetchone()
                version = current["version"] + (saved != signature or state != current["state"])
            else:
                version = 1
            published = bool(current and current["has_published"]) or state == "published"
            conn.execute("INSERT INTO shanghai_now_routes VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET version=excluded.version,state=excluded.state,has_published=excluded.has_published",
                         (key, subject["id"], version, state, published))
            if not current or version != current["version"]:
                conn.execute("INSERT INTO shanghai_now_versions VALUES(?,?,?,?)",
                             (key, version, json.dumps(bundle, ensure_ascii=False), signature))
            return version

    def rows(self, route_id=None, *, public=True):
        query = """SELECT r.id,r.subject_id,r.version,r.state,r.has_published,v.payload FROM shanghai_now_routes r
                   JOIN shanghai_now_versions v ON (v.route_id,v.version)=(r.id,r.version) WHERE 1"""
        if public:
            query += " AND r.has_published=1"
        if route_id is not None:
            query += " AND r.id=?"
        with self.db.lock:
            rows = self.db.conn.execute(query + " ORDER BY r.rowid", () if route_id is None else (route_id,)).fetchall()
        return [dict(row) | {"payload": json.loads(row["payload"])} for row in rows]

    def catalogue(self, *, now=None):
        now = now or self.clock()
        today = now.astimezone(SHANGHAI).date()
        result = []
        for row in self.rows():
            bundle = row["payload"]
            status, _ = availability(bundle, row["state"], now)
            if status["can_preview"]:
                route = bundle["route"]
                result.append({**self.card(bundle, status), **walk_presentation(bundle, today), **ranking_fields(bundle, today),
                               "event_id": route.get("event_id"), "seasonal_anchor_id": route.get("seasonal_anchor_id"),
                               "district": route["district"], "museum_exhibit": route["museum_exhibit"], "score": route["score"]})
        return [{key: value for key, value in row.items() if key not in ("stop_ids", "anchor_id", "attention")}
                for row in diverse_routes(result, 6)]

    def saved_cards(self, ids):
        targets = set(ids)
        now = self.clock()
        return [self.card(row["payload"], availability(row["payload"], row["state"], now)[0])
                for row in self.rows() if row["id"] in targets] if targets else []

    @staticmethod
    def card(bundle, status):
        route = bundle["route"]
        return {"id": bundle["id"], "theme": route["theme"], "title": {"zh": route["title_zh"], "en": route["title_en"]},
                "introduction": bundle["introduction"], "images": bundle.get("images", []),
                "walking_distance_m": route["walking_distance_m"], "walking_minutes": route["walking_minutes"],
                "experience_minutes": route["experience_minutes"], "stop_count": len(route["nodes"]), "availability": status}

    def detail(self, route_id):
        row = self.get(route_id)
        bundle = row["payload"]
        now = self.clock()
        status, slots = availability(bundle, row["state"], now)
        places = {key: {**place, "photo": place.get("photo") or LAUNCH_PHOTOS.get(place.get("amap_poi_id"))}
                  for key, place in bundle["places"].items()}
        return {**self.card(bundle, status), "subject": bundle["subject"], "description": bundle["description"],
                **walk_presentation(bundle, now.astimezone(SHANGHAI).date()), "as_of": now.isoformat(),
                "places": places, "nodes": bundle["route"]["nodes"], "slots": slots,
                "sources": bundle["sources"], "limitations": bundle["route"]["limitations"],
                **{field: bundle.get(field) for field in ("features", "admission_note", "season_note")}}

    def get(self, route_id, *, public=True):
        rows = self.rows(route_id, public=public)
        if not rows:
            raise KeyError(route_id)
        return rows[0]
