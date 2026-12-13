"""Current landscape observations and their short recommendation horizon."""

from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
import re
from typing import ClassVar, Literal

from pydantic import Field, ValidationError, field_validator, model_validator

from .events import (Admission, Citation, CLOSURE, Schedule, SHANGHAI, SHORT, Strict, Venue,
                     WEEK, Weekly, date_mentions, identity, normalize, source_rank, supports_admission,
                     supports_hours, supports_junction, window_days)


SeasonFact = Literal["venue", "observation", "observed_date", "hours", "access", "admission", "end", "status"]
OBSERVED = re.compile(
    r"已经?转[红黄]|(?:已经?|开始)(?:红|黄|变色|褪绿|染色|开花|落叶)|红了|转红|泛红|转黄|"
    r"染[红黄]|金黄|橙红|层林尽染|落叶(?:铺|飘|满)|叶片飘落|花开|盛放|盛开|绽放|"
    r"(?:已|正值|进入).{0,6}(?:赏花期|观赏期|花期)|has turned|in full bloom", re.I)
PAST_OR_FORECAST = re.compile(r"往年|通常|预计|预报|将于|有望|一直以来|历年|常规花期|往届|"
                              r"has ended|last year|is expected", re.I)
UNVIEWABLE = re.compile(r"已经结束|观赏期结束|已凋谢|已经落尽|已全部落叶|不对外开放|仅对内部")
PUBLIC_ACCESS = re.compile(r"开放式街区|公共(?:道路|街道|步道|绿道)|全天开放|免费开放|开放街道|"
                           r"无需预约|随时可逛|向公众开放|行人可|可沿.{0,25}(?:路|步道).{0,15}(?:散步|漫步|步行)", re.I)


class ProposedViewingArea(Venue):
    @field_validator("name")
    @classmethod
    def venue_label(cls, value):
        # Keep access notes and addresses separate from the POI identity.
        match = re.fullmatch(r"(.+(?:公园|植物园|银杏园|景区|步道|绿道))\s*[(（]([^()（）]+)[)）]", value)
        if match and re.search(r"\d+号|(?:区|镇|村)[^()]{0,16}(?:路|号)|银杏|鸡爪槭|黄连木|观赏处|周边", match[2]):
            return match[1]
        return value

    @model_validator(mode="after")
    def valid_shape(self):
        # An unlocated street/entrance remains searchable until the gap pass.
        return self


class SeasonalClaim(Strict):
    name: SHORT
    landscape: SHORT
    venue: ProposedViewingArea | None = None
    observed_on: date | None = None
    state: Literal["viewable", "fading", "unconfirmed", "closed"] = "unconfirmed"
    access: Literal["public_path", "scheduled"] | None = None
    schedule: Schedule | None = None
    admission: Admission | None = None
    published_end: date | None = None
    citations: dict[SeasonFact, list[Citation]]


class SeasonalClaims(Strict):
    observations: list[SeasonalClaim] = Field(max_length=4)

    @field_validator("observations", mode="before")
    @classmethod
    def retain_valid_observations(cls, rows):
        if not isinstance(rows, list):
            return rows
        accepted = []
        for row in rows[:4]:
            try:
                accepted.append(SeasonalClaim.model_validate(row))
            except ValidationError:
                continue
        if rows and not accepted:
            raise ValueError("no_valid_observation_structure")
        return accepted


class SeasonalAnchor(Strict):
    anchor_role: ClassVar[str] = "seasonal_anchor"
    category: ClassVar[str] = "seasonal"
    id: str
    name: str
    district: str
    landscape: str
    state: Literal["viewable", "fading"]
    observed_on: date
    venue: Venue
    scheduling_basis: Literal["published_hours", "daylight_public_path"]
    schedule: Schedule
    admission: Admission | None
    valid_from: date
    valid_through: date
    citations: dict[SeasonFact, list[Citation]]
    place_id: str | None = None


def observation_refs(claim, sources, now):
    refs = {}
    if not claim.venue:
        return refs
    place = identity(claim.venue.name)
    for field, rows in claim.citations.items():
        matches = []
        for ref in rows:
            source = sources.get(ref.source_id)
            if (source and source_rank(source.url) >= 2 and
                    source.retrieved_at <= now + timedelta(minutes=5) and
                    (not source.published_on or source.published_on <= now.astimezone(SHANGHAI).date()) and
                    place in identity(source.title + source.text) and normalize(ref.quote) in normalize(source.text)):
                matches.append((source, ref))
        if matches:
            refs[field] = matches
    return refs


def observed_state(quote):
    return not UNVIEWABLE.search(quote) and any(
        OBSERVED.search(clause) and not PAST_OR_FORECAST.search(clause)
        for clause in re.split(r"[。；;，,\n]", quote))


def audit_observation(claim, sources, base, now):
    """Check observation recency separately from park/access rules."""
    refs = observation_refs(claim, sources, now)
    def text(field):
        return " ".join(ref.quote for _, ref in refs.get(field, []))

    reasons = []
    today = now.astimezone(SHANGHAI).date()
    facts = {}
    venue = claim.venue
    if venue:
        # "Road A (B–C)" identifies two intersections with A, never B ∩ C.
        # Require an exact quoted range and independently verify both ends on the map.
        if venue.kind == "segment" and len(venue.segment_endpoints) == 1:
            left, right = venue.segment_endpoints[0]
            road = venue.name
            span = rf"{re.escape(road)}\s*\(\s*{re.escape(left)}\s*(?:至|到|[-—–~])\s*{re.escape(right)}\s*\)"
            if (len({road, left, right}) == 3 and (not venue.junction or venue.junction == [left, right])
                    and any(re.search(span, normalize(q.quote)) for _, q in refs.get("venue", []))):
                venue = venue.model_copy(update={"junction": [], "segment_endpoints": [(road, left), (road, right)]})
        names = [venue.name, *venue.junction, *(road for pair in venue.segment_endpoints for road in pair)]
        cited_venue = identity(text("venue"))
        # A list of gates or an unsupported entrance must not become a
        # navigation target. For a verified Area, Amap must still establish
        # a real arrival entrance in the subsequent spatial check.
        if venue.entrance and (identity(venue.entrance) not in cited_venue or re.search(r"[,、/]", venue.entrance)):
            venue = venue.model_copy(update={"entrance": None})
        if venue.address and (identity(venue.address) not in cited_venue or "/" in venue.address):
            venue = venue.model_copy(update={"address": None})
        try:
            venue = Venue.model_validate(venue.model_dump())
        except ValidationError:
            venue = None
        fields_present = all(identity(name) in identity(text("venue")) for name in names)
        confirmed_address = bool(venue and venue.address and identity(venue.address) in identity(text("venue")) and
                                 all(identity(name) in identity(text("venue")) for name in names[1:]))
        if (venue and (fields_present or confirmed_address) and
                (not venue.junction or supports_junction(venue.junction, refs.get("venue", [])))):
            facts["venue"] = refs["venue"]
    if "venue" not in facts:
        reasons.append("missing_viewing_area_evidence")

    # A recent issue date can date a contemporaneous observation in the
    # same article. A fresh retrieval timestamp cannot date an observation.
    dated, witnessed = [], []
    for source, ref in refs.get("observation", []):
        if claim.state not in ("viewable", "fading") or not observed_state(ref.quote):
            continue
        witnessed.append((source, ref))
        if claim.observed_on is None:
            continue
        date_quotes = [(s, q) for s, q in refs.get("observed_date", [])
                       if s.id == source.id and date_mentions(q.quote, claim.observed_on,
                            edition=s.published_on.year if s.published_on else -1)]
        if source.published_on == claim.observed_on or date_quotes:
            dated.append(((source, ref), date_quotes))
    if not witnessed:
        reasons.append("missing_current_landscape_observation")
    if not dated or not today - timedelta(days=6) <= claim.observed_on <= today:
        reasons.append("missing_or_stale_observation_date")
    else:
        facts["observation"] = [pair for pair, _ in dated]
        date_refs = [pair for _, items in dated for pair in items]
        if date_refs:
            facts["observed_date"] = date_refs

    if any(CLOSURE.search(ref.quote) or UNVIEWABLE.search(ref.quote) for _, ref in refs.get("status", [])):
        reasons.append("viewing_area_closed_or_season_ended")
    # Public road viewing guidance can document pedestrian access without claiming
    # around-the-clock opening or extending that rule to a gated park.
    street_guide = venue and venue.kind == "segment" and any(
        source_rank(source.url) >= 3 and any(
            s.id == source.id and "落叶不扫" in q.quote for s, q in refs.get("venue", [])) and
        re.search(r"请.{0,6}(?:站在|走在|沿).{0,12}(?:路面|人行道|步道).{0,10}(?:取景|拍照|观赏|步行)", ref.quote)
        and not re.search(r"禁止通行|封路|禁止进入|临时封闭|禁止行人", source.text)
        for source, ref in refs.get("access", []))
    if claim.access == "public_path" and venue and venue.kind in ("point", "segment") and (
            PUBLIC_ACCESS.search(text("access")) or street_guide):
        facts["access"] = refs["access"]
        schedule = Schedule(weekly=[Weekly(weekdays=list(WEEK), opens="09:00", closes="17:00")])
        basis = "daylight_public_path"
    elif claim.access == "scheduled" and claim.schedule and supports_hours(claim, refs.get("hours", []), allow_regular_daily=True):
        facts["hours"] = refs["hours"]
        schedule, basis = claim.schedule, "published_hours"
        if not claim.admission or not supports_admission(claim.admission, text("admission")):
            reasons.append("missing_admission_evidence")
        else:
            facts["admission"] = refs["admission"]
    else:
        reasons.append("missing_or_conflicting_access_hours")
    first = max(base, today)
    if not claim.observed_on:
        return None, reasons
    last = min(window_days(base)[-1], claim.observed_on + timedelta(days=6))
    if claim.published_end and claim.published_end <= last:
        end_refs = [(s, q) for s, q in refs.get("end", []) if date_mentions(q.quote, claim.published_end,
                    edition=s.published_on.year if s.published_on else -1)]
        if end_refs:
            last = claim.published_end
            facts["end"] = end_refs
    if last < first and "end" in facts:
        reasons.append("no_open_day_in_observation_window")
    if reasons:
        return None, reasons
    if not any(first <= day <= last and schedule.for_day(day) for day in window_days(base)):
        return None, ["no_open_day_in_observation_window"]
    return SeasonalAnchor(
        id=sha256(("landscape:" + identity(venue.name) + ":" + identity(claim.landscape)).encode()).hexdigest()[:16],
        name=claim.name, district=venue.district, landscape=claim.landscape, state=claim.state,
        observed_on=claim.observed_on, venue=venue.model_copy(update={"closed_through": None}),
        scheduling_basis=basis, schedule=schedule, admission=claim.admission if basis == "published_hours" else None,
        valid_from=first, valid_through=last,
        citations={field: [ref for _, ref in rows] for field, rows in facts.items()}), []


def resolve_observations(claims, sources, base, now):
    qualified = defaultdict(list)
    pending = []
    for claim in claims:
        anchor, reasons = audit_observation(claim, sources, base, now)
        if anchor:
            rank = max(source_rank(sources[ref.source_id].url) for ref in anchor.citations["observation"])
            qualified[anchor.id].append((anchor, rank))
        else:
            pending.append({"event": claim.name, "venue": claim.venue.name if claim.venue else None,
                            "reason": "seasonal_evidence_pending", "details": reasons})
    results = []
    for group in qualified.values():
        group.sort(key=lambda item: (item[0].observed_on, item[1]), reverse=True)
        candidate, rank = group[0]
        if any(row["venue"] == candidate.venue.name and "viewing_area_closed_or_season_ended" in row["details"] for row in pending):
            continue
        for other, second_rank in group[1:]:
            # Fresh visual reports and reliable opening facts are both needed.
            if (rank == second_rank and other.observed_on == candidate.observed_on and
                    other.schedule != candidate.schedule):
                pending.append({"event": candidate.name, "venue": candidate.venue.name,
                                "reason": "seasonal_evidence_pending", "details": ["conflicting_access_hours"]})
                break
        else:
            results.append(candidate)
    return sorted(results, key=lambda item: (item.state == "viewable", item.observed_on), reverse=True), pending
