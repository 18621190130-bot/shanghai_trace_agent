"""Theme drafts use known IDs. The research engine owns all walking facts."""

from math import ceil, isfinite
import re
from typing import Annotated, Literal

from pydantic import Field

from research.lab_domain import Validator, add_mention, digest, evidence, task, update_node
from research.lab_maps import distance, verify_segment
from research.mine_verification import AutoVerifier, canonical, grounded_point, same_place
from src.models import RouteRequest
from src.poi_repository import POIRepository
from src.recommendation_engine import RecommendationEngine

from .events import BUND, CLOCK, SHANGHAI, SHORT, Strict, identity, minutes, window_days


class DraftStop(Strict):
    place_id: SHORT
    role: Literal["setting", "transition", "event_anchor", "seasonal_anchor", "closing"]
    experience: Annotated[str, Field(min_length=8, max_length=220)]
    experience_en: Annotated[str, Field(min_length=8, max_length=240)] | None = None
    stay_min: Annotated[int, Field(ge=0, le=130)]


class Rating(Strict):
    value: Annotated[int, Field(ge=0, le=100)]
    basis: SHORT


class Draft(Strict):
    title_zh: SHORT
    title_en: SHORT
    description: Annotated[str, Field(min_length=20, max_length=360)]
    description_en: Annotated[str, Field(min_length=20, max_length=500)] | None = None
    preferred_start: CLOCK
    stops: list[DraftStop] = Field(min_length=3, max_length=7)
    T: Rating
    W: Rating
    A: Rating
    E: Rating


class Drafts(Strict):
    routes: list[Draft] = Field(max_length=2)


THEME_TAGS = {
    "exhibition": {"art", "architecture", "contemporary_art", "museum", "industrial_heritage"},
    "market": {"photography", "architecture", "street_life", "historic_architecture"},
    "festival": {"street_life", "culture", "photography"},
    "pop_up": {"photography", "street_life", "architecture"},
    "seasonal": {"nature", "photography", "park", "riverside", "slow_walk", "historic_architecture", "architecture",
                 "street_life", "culture", "industrial_heritage"},
}
MAP_TERMS = {
    "exhibition": ("建筑", "滨江步道"),
    "market": ("历史建筑", "滨江步道"),
    "festival": ("街区", "广场"),
    "pop_up": ("历史建筑", "广场"),
    "seasonal": ("滨水步道", "园林"),
}
THEME_SHARES = {"festival": .40, "seasonal": .30, "whats_on": .30}
AUTONOMOUS_MAP_TERMS = {
    "festival": ("历史建筑", "桥", "滨江步道", "公共广场"),
    "seasonal": ("历史建筑", "文化活动中心", "街区", "地方书店", "步道"),
    "whats_on": ("建筑", "滨江步道", "城市公园", "文化广场", "历史建筑"),
}
DISTRICTS = ("黄浦区", "徐汇区", "静安区", "虹口区", "杨浦区", "普陀区", "长宁区",
             "浦东新区", "闵行区", "宝山区", "嘉定区", "青浦区", "松江区", "奉贤区", "金山区", "崇明区")
BUND_TERMS = ("外白渡桥", "上海邮政博物馆", "乍浦路桥", "外滩万国建筑博览群", "外滩-观景平台",
              "上海人民英雄纪念塔", "外滩-信号台")
TEMPORARY = re.compile(r"\s*[(（](?:暂停开放|临时闭馆|临时关闭|暂停营业)[)）]$")
# Amap can include a ferry in a walking result and label its step as 步行.
# Keep the Shanghai ferry identifiers separate from pedestrian road names.
FERRY_LINES = frozenset("东金线 东复线 泰公线 南陆线 塘董线 金定线 民丹线 杨复线 东嫩线 三淞线 "
                         "淞三线 草临线 庆定线 民安线 西闵线 周江线 耀鲁线 南南线 陆延线 其秦线 西宁线 东东线".split())
RIDE = re.compile(r"乘(?:坐)?(?:轮渡|渡轮|摆渡船|地铁|公交)|坐船|乘船|搭(?:乘)?(?:轮渡|渡轮|地铁|公交)|"
                  r"take (?:the |a )?(?:ferry|subway|bus)", re.I)


def exact_rows(name, rows, *, verified_future_reopening=False):
    key = identity(name)
    matches = {}
    for row in rows:
        label = row["name"]
        temporary = TEMPORARY.search(label)
        can_reopen = temporary and verified_future_reopening
        unavailable = temporary or row.get("open_status") == "closed"
        if not row.get("location") or (unavailable and not can_reopen):
            continue
        if temporary:
            row = {**row, "name": TEMPORARY.sub("", label), "open_status": "unknown",
                   "provider_reported_name": label}
        if identity(row["name"]) == key or same_place(name, row):
            matches[row["poi_id"]] = row
    return list(matches.values())


def public_companion(row):
    """A generic keyword can return companies and labels for entire roads."""
    label = row["name"]
    if re.search(r"公司|设备|物业|停车场|公交站|护理站|管理处|售票处|公寓出租", label):
        return False
    code = str(row.get("typecode") or "")
    if "190301" in code.split("|") or code.startswith(("1202", "170")) or TEMPORARY.search(label):
        return False
    return code.startswith(("11", "14")) or bool(re.search(
        r"路口|交叉口|桥$|塔$|广场|滨江|博物馆|美术馆|故居|书院|遗址|建筑|邮局|剧院|码头|公园|绿地|步道|弄$|洋行|"
        r"文化活动中心|文化空间|书店|街区|大学.*(?:门|校区)", label))


def urban_companion(row, place, center):
    """An independent urban stop, grounded outside the viewing venue."""
    name = row["name"]
    map_row = row.get("row") or {}
    address = (map_row.get("address") or row.get("address") or "")
    anchor = canonical(place["name"])
    if (anchor and (anchor in canonical(name) or anchor in canonical(address)) or
            (map_row.get("parent_id") and map_row.get("parent_id") == place.get("amap_poi_id"))):
        return False
    if distance(center, row["location"]) < 130 or re.search(r"入口|交叉口|公交站|地铁站|公园|绿地|草坪|码头停车", name):
        return False
    return bool(re.search(r"旧址|故居|建筑|博物馆|美术馆|邮局|剧院|洋行|书店|书院|历史|街区|文化(?:活动中心|空间)|大学|弄$|路$|桥$",
                          name) or set(row.get("tags", ())) & {"architecture", "historic_architecture", "street_life", "industrial_heritage"})


def valid_walk(leg):
    line = leg.get("polyline")
    numbers = (leg.get("distance_m"), leg.get("minutes"))
    return (leg.get("status") == "verified" and leg.get("basis") != "identical_coordinates"
            and all(type(value) in (int, float) and isfinite(value) and value > 0 for value in numbers)
            and line and len(line) >= 2 and len({tuple(point) for point in line}) >= 2)


def non_pedestrian_leg(leg):
    roads = {road.strip() for road in leg.get("roads", [])}
    if roads & FERRY_LINES or any(road.endswith("线轮渡") for road in roads):
        return True
    return any(RIDE.search(step.get("instruction") or "") for step in leg.get("steps", []))


class ShanghaiNowValidator(Validator):
    def walk(self, state, origin, target):
        if digest([origin, target]) in state["walking_cache"]:
            self.maps.ledger.add("routing", "amap", "amap", "validator_walk", "cache_hit")
        return super().walk(state, origin, target)


class PlacePool:
    """Link core IDs or normalized Amap evidence to separate Place records."""

    def __init__(self, maps, repository=None):
        self.maps = maps
        self.repo = repository or POIRepository()
        self.verifier = AutoVerifier(maps)
        self.state = task(180)
        self.places = {}
        self.nodes = {}

    def catalog(self, poi):
        profile = self.repo.get_spatial_profile(poi.id) or {}
        anchor = profile.get("route_anchor") or {}
        position = {k: anchor[k] for k in ("lat", "lng", "coordinate_system")} if anchor else {
            "lat": poi.coordinates[0], "lng": poi.coordinates[1], "coordinate_system": "GCJ02"}
        return dict(place_id="core:" + poi.id, name=poi.name_zh, name_en=poi.name_en, origin="tracemate",
                    core_poi_id=poi.id, kind={"AREA": "area", "LINEAR": "segment"}.get(profile.get("spatial_type"), "point"),
                    location=position, tags=[*poi.interest_tags, *poi.experience_tags, *poi.culture_tags],
                    entrance_name=anchor.get("name") if anchor.get("source") not in ("CORE_EXISTING", None) else None)

    def register(self, candidate, node):
        place_id = candidate["place_id"]
        self.nodes[place_id] = node
        place = {key: val for key, val in candidate.items() if key not in ("row", "tags")}
        space = node["spatial"]
        place.update(kind=node["kind"], entry=space["entry"], exit=space.get("exit", space["entry"]),
                     entry_basis=space.get("entry_basis", "amap_verified_segment"),
                     amap_poi_id=node.get("provider_id"), verified_at=node.get("verified_at"),
                     location=space.get("map_location", candidate.get("location")),
                     area_boundary="unknown" if node["kind"] == "area" else None)
        row = candidate.get("row") or {}
        if row.get("photo") and row.get("poi_id") == place["amap_poi_id"] and place["amap_poi_id"]:
            place["photo"] = row["photo"]
        self.places[place_id] = place
        return node

    def mention(self, name, kind, refs, source):
        eid = evidence(self.state, name, source=source, refs=refs)
        return add_mention(self.state, name, kind, eid, name)

    def grounded_catalog(self, candidate):
        node = self.mention(candidate["name"], candidate["kind"], [candidate["core_poi_id"]], "tracemate")
        node["classic_id"] = candidate["core_poi_id"]
        node["spatial"] = {"entry": candidate["location"], "entry_basis": "tracemate_route_anchor",
                           "boundary_status": "unknown"}
        update_node(self.state, node, "verified")
        return node

    @staticmethod
    def dynamic(row):
        outdoors = ("街区", "广场", "公园", "绿地", "滨江", "拱廊", "码头")
        kind = "area" if any(row["name"].endswith(word) for word in outdoors) else "point"
        return dict(place_id="amap:" + row["poi_id"], name=row["name"], name_en=row.get("official_name_en"),
                    kind=kind, origin="amap", row=row, address=row.get("address"), location=row["location"])

    def resolve_companion(self, candidate, context):
        pid = candidate["place_id"]
        if pid in self.nodes:
            return self.nodes[pid]
        if candidate["origin"] == "tracemate":
            return self.register(candidate, self.grounded_catalog(candidate))
        row = candidate["row"]
        node = self.mention(candidate["name"], candidate["kind"], [row["poi_id"]], "amap")
        if row.get("entry"):
            grounded_point(self.state, node, row, "provider_entrance")
        else:
            # Candidate IDs are pinned to a specific identity from Amap.
            # Use the walking geometry to establish that its exterior is reachable.
            node["candidates"] = [row]
            if not self.verifier.point(self.state, node, context=context):
                if row.get("typecode") == "150500" or not self.ground_map_arrival(node, row, context):
                    return None
        return self.register(candidate, node)

    def ground_map_arrival(self, node, row, context):
        from research.mine_verification import approach_path
        if not context or distance(context, row["location"]) < 15:
            return False
        path = approach_path(self.maps, context, row["location"])
        if not path or not valid_walk(path):
            return False
        node["source_refs"].append(evidence(self.state, str(path), "amap_walking", "objective"))
        grounded_point(self.state, node, row, "amap_walking_arrival_with_unique_identity")
        return True

    def junction(self, a, b):
        # The existing verifier requires a unique map result naming both streets.
        result = self.verifier.junction(self.state, a, b) or self.verifier.junction(self.state, b, a)
        if result:
            return result
        rows = [row for row in self.maps.search(a + " " + b)
                if a in row["name"] and b in row["name"] and ("交叉口" in row["name"] or "路口" in row["name"])]
        if rows and all(distance(rows[0]["location"], other["location"]) <= 20 for other in rows):
            row = rows[0]
            result = self.mention(row["name"], "point", [row["poi_id"]], "amap")
            grounded_point(self.state, result, row, "provider_named_street_junction")
            return result
        return None

    def anchor(self, event):
        venue = event.venue
        core = [p for p in self.repo.get_all_pois() if p.coordinates and
                identity(venue.name) in (identity(p.name_zh), identity(p.name_en))]
        if len(core) > 1:
            return None
        chosen = self.catalog(core[0]) if core else None
        refs = [ref.source_id for ref in event.citations["venue"]]
        entrance_crossing = re.fullmatch(r"(.+?路)近(.+?路)口", venue.entrance or "")
        if entrance_crossing:
            sites = exact_rows(venue.name, self.maps.search(venue.name))
            crossing = self.junction(*entrance_crossing.groups())
            if not crossing or len(sites) != 1:
                return None
            site = sites[0]
            entry = crossing["spatial"]["entry"]
            if (distance(entry, site["location"]) > 350 or
                    chosen and distance(entry, chosen["location"]) > 350 or
                    site.get("district") and site["district"] != event.district):
                return None
            chosen = chosen or self.dynamic(site)
            chosen.update(kind=venue.kind, entrance_name=crossing["name"], address=venue.address)
            node = self.mention(venue.name, venue.kind, refs, "event_venue_evidence")
            node["source_refs"].extend(crossing["source_refs"])
            node["provider_id"] = site["poi_id"]
            node["spatial"] = {"entry": entry, "entry_basis": "reported_location_at_verified_map_junction"}
            update_node(self.state, node, "verified")
        elif venue.junction:
            result = self.junction(*venue.junction)
            if not result:
                return None
            point = result["spatial"]["entry"]
            chosen = chosen or dict(place_id="amap:" + result["provider_id"], name=venue.name,
                                    origin="amap", location=point)
            chosen.update(kind="area", entrance_name=result["name"], address=venue.address)
            node = self.mention(venue.name, "area", refs, "event_venue_evidence")
            node["source_refs"].extend(result["source_refs"])
            node["provider_id"] = result["provider_id"]
            node["spatial"] = {"entry": point, "entry_basis": "reported_location_at_verified_map_junction",
                               "boundary_status": "unknown"}
            update_node(self.state, node, "verified")
        elif venue.kind == "segment":
            left, right = (self.junction(*pair) for pair in venue.segment_endpoints)
            if not left or not right:
                return None
            chosen = chosen or dict(place_id="segment:" + digest([venue.name, left["provider_id"], right["provider_id"]])[:16],
                                    name=venue.name, kind="segment", origin="amap", address=venue.address,
                                    location=left["spatial"]["entry"])
            node = self.mention(venue.name, "segment", refs, "event_venue_evidence")
            try:
                verify_segment(self.state, node["node_id"], left["node_id"], right["node_id"], [], self.maps)
            except ValueError:
                return None
        else:
            result = self.venue_point(event, chosen, refs)
            if result is None:
                return None
            chosen, node = result
        self.register(chosen, node)
        return chosen["place_id"]

    def venue_point(self, event, chosen, refs):
        venue = event.venue
        # A unique bilingual core match supplies the local search label only.
        # Keep the same POI, closure, entrance and distance checks below.
        name = venue.entrance or (chosen and chosen["name"]) or venue.name
        if venue.entrance and identity(venue.name) not in identity(venue.entrance):
            name = venue.name + venue.entrance
        rows = self.maps.search(name)
        if not rows and venue.address and not venue.entrance:
            rows = self.maps.search(venue.name + " " + venue.address)
        matches = exact_rows(name, rows, verified_future_reopening=bool(
            venue.closed_through and "venue_closure" in event.citations))
        if venue.address and len(matches) > 1:
            street = identity(venue.address)
            matches = [row for row in matches if street in identity(row.get("address") or "")]
        if len(matches) > 1 and event.district in DISTRICTS:
            matches = [row for row in matches if event.district == row.get("district")]
        if len(matches) != 1:
            # A catalog route anchor is enough for an outdoor companion;
            # an activity venue must have a current map arrival.
            return None
        row = matches[0]
        if chosen and distance(chosen["location"], row["location"]) > 350:
            return None
        kind = chosen["kind"] if chosen else venue.kind
        node = self.mention(name, kind, refs, "event_venue_evidence")
        node["candidates"] = [row]
        if venue.entrance:
            grounded_point(self.state, node, row, "provider_named_venue_entrance")
        elif row.get("entry"):
            grounded_point(self.state, node, row, "provider_entrance")
        else:
            position = row["location"]
            neighbours = self.maps.search_around(position, keywords="路口|地铁站|广场", radius=650, page_size=12)
            context = next((other["location"] for other in neighbours
                            if 70 <= distance(position, other["location"]) <= 600), None)
            if not self.verifier.point(self.state, node, context=context):
                if kind == "area" or not self.ground_map_arrival(node, row, context):
                    return None
        if kind == "area" and node["spatial"].get("entry_basis") == "amap_walking_arrival_with_unique_identity":
            return None  # an Area center cannot stand in for an entrance
        chosen = chosen or self.dynamic(row)
        chosen.update(name=venue.name, kind=kind, entrance_name=node["name"] if venue.entrance else None,
                      address=venue.address or row.get("address"), provider_reported_name=row.get("provider_reported_name"))
        return chosen, node

    def nearby(self, event, anchor_id, terms=(), *, autonomous=False):
        position = self.nodes[anchor_id]["spatial"]["entry"]
        recommendation = RecommendationEngine(self.repo)
        tags = THEME_TAGS[event.category]
        request = RouteRequest(available_minutes=180, **{
            group: [tag for tag in values if tag in tags] for group, values in self.repo.taxonomy.items()
        })
        ranked = []
        for poi in self.repo.get_all_pois():
            if not poi.coordinates or not poi.counts_as_route_stop:
                continue
            row = self.catalog(poi)
            km = distance(position, row["location"]) / 1000
            if .06 < km < 3.0 and row["kind"] != "segment":
                value = recommendation.score(poi, request, None, km)
                ranked.append((-value, km, poi.id, row))
        pool = {row["place_id"]: row for _, _, _, row in sorted(ranked)[:12]}
        manual_terms = [*terms]
        if event.name == BUND and not autonomous:
            manual_terms.extend(BUND_TERMS)
        discovered = []
        for term in dict.fromkeys(manual_terms[:12]):
            rows = self.maps.search(term)
            matches = exact_rows(term, rows)
            close = [row for row in matches if distance(position, row["location"]) <= 3000]
            if len(close) == 1:
                discovered.append(close[0])
        keywords = AUTONOMOUS_MAP_TERMS[route_theme(event.category)] if autonomous else MAP_TERMS[event.category]
        for term in keywords:
            try:
                discovered.extend(self.maps.search_around(position, keywords=term, radius=2100, page_size=12)[:7])
            except ValueError:
                # Keyword search failure should not hide verified Core POIs
                # and named locations from the other searches.
                continue
        for row in discovered:
            key = "amap:" + row["poi_id"]
            if (key == anchor_id or not row.get("location") or row.get("open_status") == "closed"
                    or not public_companion(row)
                    or not 65 < distance(position, row["location"]) < 3000 or
                    any(canonical(c["name"]) == canonical(row["name"]) for c in pool.values())):
                continue
            pool[key] = self.dynamic(row)
            if len(pool) >= 25:
                break
        pool.pop(anchor_id, None)
        if event.category == "seasonal":
            place = self.places[anchor_id]
            for row in pool.values():
                row["urban_companion"] = urban_companion(row, place, position)
        if autonomous:
            for row in pool.values():
                row["anchor_separation_m"] = round(distance(position, row["location"]))
        return pool


def clock_label(value):
    return f"{value // 60:02d}:{value % 60:02d}"


def feasible_slots(event, base, now, *, offset, dwell, total, preferred):
    """Use the activity dates or the seasonal observation validity window."""
    slots = []
    local = now.astimezone(SHANGHAI)
    seasonal = getattr(event, "anchor_role", None) == "seasonal_anchor"
    first, last = (event.valid_from, event.valid_through) if seasonal else (event.dates.starts, event.dates.ends)
    for day in window_days(base):
        if not first <= day <= last or day < local.date():
            continue
        if event.venue.closed_through and day <= event.venue.closed_through:
            continue
        floor = local.hour * 60 + local.minute + bool(local.second or local.microsecond) if day == local.date() else 0
        for rule in event.schedule.for_day(day):
            earliest = max(floor, 7 * 60, minutes(rule.opens) - offset)
            last_entry = minutes(rule.last_entry or rule.closes)
            # Avoid turning a daylight recommendation into a night-time walk.
            end_of_walk = 17 * 60 if seasonal else 23 * 60
            latest = min(last_entry - offset, minutes(rule.closes) - offset - dwell, end_of_walk - total)
            if not seasonal and event.session_start:
                session = event.session_start.astimezone(SHANGHAI)
                if day != session.date():
                    continue
                session_start = session.hour * 60 + session.minute - offset
                earliest, latest = max(earliest, session_start), min(latest, session_start)
            if latest >= earliest:
                suggested = min(max(preferred, earliest), latest)
                slots.append(dict(date=day.isoformat(), start_earliest=clock_label(earliest),
                                  start_latest=clock_label(latest), suggested_start=clock_label(suggested),
                                  expected_event_arrival=clock_label(suggested + offset),
                                  suggested_finish=clock_label(suggested + total),
                                  event_opens=rule.opens, event_closes=rule.closes, event_last_entry=rule.last_entry))
    return slots


def score(draft, validation, total, *, product=False):
    measures = {field: getattr(draft, field).model_dump() for field in "TWAE"}
    walk = validation["distance_m"]
    # Actual legs temper the editorial judgment. Out-of-profile itineraries
    # remain visible for review, with a lower W score.
    total_gap = max(120 - total, total - 180, 0)
    distance_gap = max(2000 - walk, walk - 5000, 0) if not product else 0
    if product:
        total_gap = max(0, total - 180)
    longest = max(leg["distance_m"] for leg in validation["legs"])
    measured = max(0, 100 - distance_gap / 30 - total_gap - max(0, longest - 1500) / 40)
    measures["W"]["editorial_value"] = draft.W.value
    measures["W"]["value"] = round(.60 * draft.W.value + .40 * measured, 1)
    measures["W"]["measured_basis"] = {"distance_m": walk, "experience_minutes": total, "longest_leg_m": longest}
    total_score = sum(measures[key]["value"] * weight for key, weight in zip("TWAE", (.30, .30, .25, .15)))
    return {"components": measures, "total": round(total_score, 2)}


def fit_half_day(stops, walk_minutes):
    """Fit a small overrun by shortening outdoor stops. Preserve the activity."""
    excess = max(0, ceil(walk_minutes + sum(stop.stay_min for stop in stops)) - 180)
    if not excess:
        return stops, 0
    capacity = [max(0, min(stop.stay_min // 4, stop.stay_min - 8))
                if stop.role not in ("event_anchor", "seasonal_anchor") else 0
                for stop in stops]
    if sum(capacity) < excess:
        return stops, 0
    fitted = list(stops)
    remaining = excess
    for index in sorted(range(len(stops)), key=lambda i: -capacity[i]):
        cut = min(remaining, capacity[index])
        if cut:
            fitted[index] = stops[index].model_copy(update={"stay_min": stops[index].stay_min - cut})
            remaining -= cut
        if not remaining:
            break
    return fitted, excess


def validate_draft(event, draft, pool, anchor_id, candidates, base, now, *, product=False):
    ids = [stop.place_id for stop in draft.stops]
    role = getattr(event, "anchor_role", "event_anchor")
    seasonal = role == "seasonal_anchor"
    anchors = [stop for stop in draft.stops if stop.role in ("event_anchor", "seasonal_anchor")]
    if (len(anchors) != 1 or anchors[0].role != role or anchors[0].place_id != anchor_id or
            anchors[0].stay_min < 20):
        return None, {"reason": "event_anchor_role_or_stay_invalid", "required_anchor": anchor_id}
    if len(ids) != len(set(ids)):
        return None, {"reason": "repeat_stop_not_allowed", "duplicated": sorted({pid for pid in ids if ids.count(pid) > 1})}
    invalid = [pid for pid in ids if pid != anchor_id and pid not in candidates]
    if invalid:
        return None, {"reason": "place_not_in_verified_candidate_pool", "remove_ids": invalid}
    if seasonal and product and not any(candidates.get(pid, {}).get("urban_companion") for pid in ids):
        return None, {"reason": "seasonal_walk_needs_urban_companion"}
    if (not any(stop.role == "setting" or stop.role == "closing" for stop in draft.stops)
            or len({stop.experience for stop in draft.stops}) != len(ids)):
        return None, {"reason": "missing_theme_progression"}
    context = pool.nodes[anchor_id]["spatial"]["entry"]
    nodes = []
    for stop in draft.stops:
        node = pool.nodes[anchor_id] if stop.place_id == anchor_id else pool.resolve_companion(candidates[stop.place_id], context)
        if not node:
            return None, {"reason": "unverified_companion", "place_id": stop.place_id}
        nodes.append(node)
    rows = [{"node_id": node["node_id"], "extra_stay_minutes": stop.stay_min} for stop, node in zip(draft.stops, nodes)]
    result = ShanghaiNowValidator(pool.maps).validate(pool.state, rows,
                                                      constraints={"required": [pool.nodes[anchor_id]["node_id"]]})
    if not result["passed"] or len(result["legs"]) != len(nodes) - 1 + sum(n["kind"] == "segment" for n in nodes):
        return None, {"reason": "walking_path_unverified", "details": [error["code"] for error in result["errors"]]}
    lookup = {node["node_id"]: pid for node, pid in zip(nodes, ids)}
    legs = []
    previous = None
    for leg in result["legs"]:
        if not valid_walk(leg):
            return None, {"reason": "walking_path_unverified", "details": ["missing_or_estimated_geometry"]}
        if non_pedestrian_leg(leg):
            return None, {"reason": "non_pedestrian_connection", "details": leg.get("roads", [])}
        target = lookup[leg["to_node"]]
        if leg["kind"] == "connector":
            # The provider can snap to a nearby walkway. Reject endpoints
            # that don't reach the actual verified stop.
            for point, endpoint, stop_id in ((leg["polyline"][0], leg["origin"], previous or ids[0]),
                                              (leg["polyline"][-1], leg["destination"], target)):
                if distance({"lng": point[0], "lat": point[1]}, endpoint) > 50:
                    return None, {"reason": "walking_endpoint_unverified", "place_id": stop_id}
        else:
            for point, key in ((leg["polyline"][0], "entry"), (leg["polyline"][-1], "exit")):
                if distance({"lng": point[0], "lat": point[1]}, pool.places[target][key]) > 50:
                    return None, {"reason": "segment_endpoint_unverified", "place_id": target}
        ends = {"origin": pool.places[target]["entry"], "destination": pool.places[target]["exit"]} if leg["kind"] == "segment" else {}
        legs.append({**{k: v for k, v in leg.items() if k != "to_node" and (product or k != "steps")}, **ends,
                     "from_place_id": previous if previous is not None else ids[0],
                     "to_place_id": target, "provider": "amap", "coordinate_system": "GCJ02"})
        previous = target
    walking = sum(leg["minutes"] for leg in legs)
    stops, shortened = (draft.stops, 0) if product else fit_half_day(draft.stops, walking)
    stay = sum(stop.stay_min for stop in stops)
    total = ceil(walking + stay)
    elapsed = 0.0
    for stop, node in zip(stops, nodes):
        elapsed += sum(leg["minutes"] for leg in result["legs"]
                       if leg["to_node"] == node["node_id"] and leg["kind"] == "connector")
        if stop.role == role:
            break
        elapsed += stop.stay_min + sum(leg["minutes"] for leg in result["legs"]
                                      if leg["to_node"] == node["node_id"] and leg["kind"] == "segment")
    event_walk = sum(leg["minutes"] for leg in result["legs"] if leg["kind"] == "segment" and
                     leg["to_node"] == pool.nodes[anchor_id]["node_id"])
    slots = feasible_slots(event, base, now, offset=ceil(elapsed), dwell=anchors[0].stay_min + ceil(event_walk),
                           total=total, preferred=minutes(draft.preferred_start))
    if not slots:
        return None, {"reason": "event_unreachable_in_open_hours"}
    rating = score(draft, result, total, product=product)
    if rating["components"]["A"]["value"] < 60 or rating["components"]["W"]["value"] < 60:
        return None, {"reason": "theme_or_walk_quality_too_low", "score": rating, "distance_m": result["distance_m"]}
    limitations = ["其他停靠点按公开可达的外部空间安排"]
    if seasonal:
        limitations.append("景观状态来自近期实况，变化后需要再次复核")
    else:
        limitations.append("活动现场排队时间未知")
        if event.ongoing:
            limitations.append("官方已确认在展，确切开幕日未公布，仅展示截止日期")
        if not event.features:
            limitations.append("活动具体亮点未核实，仅按已公布的主题安排")
    if result["internal_area_distance"] == "unknown":
        limitations.append("已计入到达核验入口的路径，场地内部步行距离未知")
    if event.admission and (event.admission.reservation != "not_required" or event.admission.mode != "free"):
        limitations.append("出发前通过正规渠道核对票量、预约和当日入场安排")
    if not product and (not 2000 <= result["distance_m"] <= 5000 or not 120 <= total <= 180):
        limitations.append("体验长度超出本轮半日目标范围")

    def public_stop(stop):
        text = stop.experience
        place = pool.places[stop.place_id]
        if seasonal and stop.role == role and not place.get("entrance_name"):
            text = re.sub(r"^(?:从|由)[^。；，,]{1,24}(?:入口|侧门|正门|东门|西门|南门|北门)"
                          r"(?:进园|入园|入场|进入)?[，,]", "从地图核验的入口入园后，", text)
        return {**stop.model_dump(exclude_none=True), "experience": text,
                **({"urban_companion": bool(candidates.get(stop.place_id, {}).get("urban_companion"))} if product and seasonal else {}),
                "event_id": event.id if stop.role == "event_anchor" else None,
                "seasonal_anchor_id": event.id if stop.role == "seasonal_anchor" else None}

    return {
        "event_id": None if seasonal else event.id, "seasonal_anchor_id": event.id if seasonal else None,
        "theme": route_theme(event.category), "district": event.district, "category": event.category,
        "museum_exhibit": event.category == "exhibition" and bool(re.search("博物馆|美术馆|科技馆", event.venue.name)),
        "title_zh": draft.title_zh, "title_en": draft.title_en, "description": draft.description,
        **({"description_en": draft.description_en} if draft.description_en else {}),
        "nodes": [public_stop(stop) for stop in stops], "legs": legs, "walking_distance_m": result["distance_m"],
        "walking_minutes": round(walking, 1), "stay_minutes": stay,
        "exterior_stay_minutes_shortened": shortened,
        "experience_minutes": total, "queue_minutes": None,
        "valid_from": slots[0]["date"], "valid_through": slots[-1]["date"], "experience_slots": slots,
        "source_ids": sorted({ref.source_id for refs in event.citations.values() for ref in refs}),
        "score": rating, "limitations": limitations,
    }, None


def route_theme(category):
    if category == "seasonal":
        return "seasonal"
    if category in ("festival", "market"):
        return "festival"
    return "whats_on"


def diverse_routes(routes, limit):
    """Rank qualified routes. Share targets break close scores, not gates."""
    if not 1 <= limit <= 6:
        raise ValueError("route limit must be 1–6")
    pool = sorted(routes, key=lambda row: -row["score"]["total"])
    picked = []
    while pool and len(picked) < limit:
        if limit >= 3 and sum(bool(row["museum_exhibit"]) for row in picked) >= 2:
            pool = [row for row in pool if not row["museum_exhibit"]]
        if not pool:
            break
        seasonal = [row for row in pool if row["theme"] == "seasonal"]
        if limit >= 3 and len(picked) == limit - 1 and seasonal and not any(row["theme"] == "seasonal" for row in picked):
            choice = seasonal[0]
        else:
            near = [row for row in pool if row["score"]["total"] >= pool[0]["score"]["total"] - 6]
            choice = max(near, key=lambda row: (
                row.get("attention", 0),
                THEME_SHARES[row["theme"]] * (len(picked) + 1) - sum(old["theme"] == row["theme"] for old in picked),
                -sum(old["district"] == row["district"] for old in picked), row["score"]["total"]))
        picked.append(choice)
        key = choice.get("event_id") or choice.get("seasonal_anchor_id")
        selected = set(choice.get("stop_ids", []))
        def distinct(row):
            if (row.get("event_id") or row.get("seasonal_anchor_id")) == key:
                return False
            if not selected or row.get("anchor_id") != choice.get("anchor_id"):
                return True
            other = set(row.get("stop_ids", []))
            return len(selected & other) < .8 * len(selected | other)
        pool = [row for row in pool if distinct(row)]
    return picked


def select_routes(routes, events, limit=5):
    """One route per activity, with district and theme diversity among near ties."""
    pending = sorted(routes, key=lambda route: (-route["score"]["total"], route["event_id"]))
    accepted = []
    while pending and len(accepted) < limit:
        names = {event.id: event.name for event in events}
        priority = next((row for row in pending if names[row["event_id"]] == BUND), None) if not accepted else None
        near = [row for row in pending if row["score"]["total"] >= pending[0]["score"]["total"] - 6]
        candidate = priority or min(near, key=lambda row: (
            sum(row["district"] == r["district"] for r in accepted),
            sum(row["category"] == r["category"] for r in accepted), -row["score"]["total"], row["event_id"]))
        accepted.append(candidate)
        pending = [row for row in pending if row["event_id"] != candidate["event_id"]]
    return accepted
