"""Handoff from a published recommendation to the existing owned walk task."""

from datetime import timedelta
import json
import time

from research.lab_domain import add_mention, attribute, digest, evidence, uid, update_node
from research.shanghai_now.events import SHANGHAI, minutes

from .shanghai_now import LAUNCH_PHOTOS, availability, home_calendar, same_location, subject_model, timing


def _preview_schedule(bundle, now, slots):
    return {"home_calendar": home_calendar(subject_model(bundle), now.astimezone(SHANGHAI).date()), "slots": slots}


def itinerary_photos(bundle):
    # Only explicitly linked images can represent a stop, including the main event.
    photos = {pid: place.get("photo") or LAUNCH_PHOTOS.get(place.get("amap_poi_id"))
              for pid, place in bundle["places"].items()}
    for image in reversed(bundle.get("images", [])):
        if image.get("place_id") in photos and image.get("src"):
            photos[image["place_id"]] = image["src"]
    return photos


def restore_itinerary_photos(catalogue, task):
    """Enrich legacy API responses from their original version, without changing saved walks."""
    ref = task.get("published_walk")
    if not ref or ref.get("photos_attached") or not catalogue:
        return
    with catalogue.db.lock:
        row = catalogue.db.conn.execute(
            "SELECT payload FROM shanghai_now_versions WHERE route_id=? AND version=?",
            (ref["id"], ref["version"])).fetchone()
    if not row:
        return
    photos = itinerary_photos(json.loads(row["payload"]))
    for node in task["nodes"].values():
        if not node.get("recommendation_role") or node["attributes"].get("photo"):
            continue
        key = ("core:" + node["core_poi_id"] if node.get("core_poi_id")
               else "amap:" + (node.get("provider_id") or ""))
        if photos.get(key):
            node["attributes"]["photo"] = {"value": photos[key], "source": "published_walk"}


def open_preview(lab, owner, catalogue, walk_id):
    row = catalogue.get(walk_id)
    bundle = row["payload"]
    now = catalogue.clock()
    status, slots = availability(bundle, row["state"], now)
    if not status["can_preview"]:
        raise ValueError("shanghai_now_unavailable")
    route = bundle["route"]
    with lab.lock:
        state = lab.owned_new(owner)
        nodes, stops = {}, []
        photos = itinerary_photos(bundle)
        for stop in route["nodes"]:
            place = bundle["places"][stop["place_id"]]
            node = add_verified_place(state, {**place, "photo": photos[stop["place_id"]]})
            node["recommendation_role"] = stop["role"]
            nodes[place["place_id"]] = node
            stops.append({"node_id": node["node_id"], "direction": "forward", "extra_stay_minutes": stop["stay_min"]})
        anchor = nodes[bundle["subject"]["place_id"]]
        for leg in route["legs"]:
            node = nodes[leg["to_place_id"]]
            proof = {key: value for key, value in leg.items() if key not in ("kind", "to_place_id", "from_place_id")}
            cached = state["walking_cache"]
            cached[digest([leg["origin"], leg["destination"]])] = {"cached_at": time.time(), "result": proof}
            if leg["kind"] == "segment":
                junctions = [add_verified_place(state, {**node["spatial"], "entry": point, "exit": point, "kind": "point",
                             "name": node["name"] + suffix, "entry_basis": "published_segment_endpoint"})
                             for point, suffix in ((leg["origin"], "起点"), (leg["destination"], "终点"))]
                node["spatial"].update(route=proof, anchor_ids=[point["node_id"] for point in junctions],
                                       anchor_revisions=[point["revision"] for point in junctions],
                                       target_street_verified=True, via_verified=True)
        state.update(original=stops, original_sealed=True, mine_status="ready", date=now.astimezone(SHANGHAI).date().isoformat(),
                     published_walk={"photos_attached": True, "id": walk_id, "version": row["version"], "node_id": anchor["node_id"],
                                     "subject_id": bundle["subject"]["id"],
                                     "entry": anchor["spatial"]["entry"], "title": {"zh": route["title_zh"], "en": route["title_en"]},
                                     "theme": route["theme"], "availability": status, "theme_detached": False,
                                     **_preview_schedule(bundle, now, slots)})
        # Seed the normal lab version before validating it so the original
        # traces are also available to map preview and route edits.
        version = {"id": uid("version"), "stops": stops, "previous": None, "constraints": {},
                   "created_at": now.isoformat(), "validation": {"legs": []}}
        state.update(versions=[version], active_version=version["id"])
        validation = lab.validator.validate(state, stops)
        if not validation["passed"]:
            raise ValueError("shanghai_now_geometry_unavailable")
        version["validation"] = validation
        lab.store.save(state, state["revision"])
        return state


def add_verified_place(state, place):
    name = place["name"]
    ref = evidence(state, name, source="published_walk_spatial_proof", nature="objective",
                   place_id=place.get("place_id"), verified_at=place.get("verified_at"))
    node = add_mention(state, name, place["kind"], ref, name)
    node["attributes"]["name"] = attribute(state, name, ref)
    if place.get("name_en"):
        node["attributes"]["official_name_en"] = attribute(state, place["name_en"], ref)
    if place.get("photo"):
        node["attributes"]["photo"] = attribute(state, place["photo"], ref)
    if place.get("core_poi_id"):
        node["core_poi_id"] = place["core_poi_id"]
    node["provider_id"] = place.get("amap_poi_id")
    node["spatial"] = {"entry": place["entry"], "exit": place["exit"], "entry_basis": place["entry_basis"],
                       "map_location": place.get("location", place["entry"])}
    update_node(state, node, "verified")
    return node


def check_theme(catalogue, state, stops, validation, *, immediate=False):
    reference = state.get("published_walk")
    if not reference or state.get("simulation_of"):
        return
    anchor = reference["node_id"]
    if not any(stop["node_id"] == anchor for stop in stops):
        reference["theme_detached"] = True
        return
    if anchor in state.get("progress", []) or anchor in state.get("arrived_nodes", []):
        return
    reference["theme_detached"] = False
    try:
        row = catalogue.get(reference["id"])
    except KeyError as exc:
        raise ValueError("shanghai_now_unavailable") from exc
    bundle = row["payload"]
    subject = bundle["subject"]
    if subject["id"] != reference["subject_id"] or not same_location(reference["entry"], bundle["places"][subject["place_id"]]["entry"]):
        raise ValueError("shanghai_now_unavailable")
    when = catalogue.clock()
    # The start command can be sent midway through a minute. Evaluate that
    # minute and reserve the fractional remainder in the closing-time check.
    local = when.astimezone(SHANGHAI)
    remaining = [stop for stop in stops if stop["node_id"] not in state.get("progress", [])]
    ids = {stop["node_id"] for stop in remaining}
    legs = [leg for leg in validation["legs"] if leg["to_node"] in ids]
    estimate = timing(remaining, [dict(leg, node_id=leg["to_node"]) for leg in legs],
                      anchor=anchor, key="node_id", dwell_key="extra_stay_minutes")
    immediate = immediate or state["mine_status"] == "walking"
    if immediate and local != local.replace(second=0, microsecond=0):
        when = local.replace(second=0, microsecond=0)
        estimate = estimate[0], estimate[1] + 1, estimate[2] + 1
    status, slots = availability(bundle, row["state"], when, route_timing=estimate)
    reference["availability"] = status
    if not slots:
        raise ValueError("shanghai_now_unavailable")
    if immediate:
        minute = local.hour * 60 + local.minute
        if not any(slot["date"] == local.date().isoformat() and minutes(slot["start_earliest"]) <= minute <=
                   minutes(slot["start_latest"]) for slot in slots):
            raise ValueError("shanghai_now_arrival_outside_window")
    else:
        reference.update(_preview_schedule(bundle, when, slots))
