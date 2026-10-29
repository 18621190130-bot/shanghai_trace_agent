"""Editorial collections of existing POIs, using the shared planner and trip contract."""
import copy
import json
import math
from pathlib import Path
from .intent_models import RouteIntent, RouteMode, EntryResult
from .intent_adapter import intent_to_route_request
from .services.walking_route_service import WalkingRouteService

ROOT = Path(__file__).resolve().parents[1]


class CuratedWalks:
    def __init__(self, entry):
        self.entry = entry
        self.definitions = json.loads((ROOT / 'data/curated_walks.json').read_text(encoding='utf-8'))
        self.plans = {}
        snapshot_path = ROOT / 'data/curated_walking.json'
        self.snapshots = json.loads(snapshot_path.read_text(encoding='utf-8')) if snapshot_path.exists() else {}
        seen = set()
        for item in self.definitions:
            if item['id'] in seen:
                raise ValueError('Duplicate curated walk')
            seen.add(item['id'])
            ids = [s['poi_id'] for s in item['stops']]
            if len(ids) < 3 or len(set(ids)) != len(ids):
                raise ValueError('Invalid curated stops')
            if any(entry.repo.get_poi_by_id(pid).zone_id != item['zone_id'] for pid in ids):
                raise ValueError('Invalid curated zone')
            self.plans[item['id']] = self._plan(item)

    def _plan(self, item):
        ids = [s['poi_id'] for s in item['stops']]
        intent = RouteIntent(RouteMode.PLACES_IN_MIND, available_minutes=600,
                            must_go_poi_ids=ids, preferred_zone=item['zone_id'],
                            avoid_poi_ids=[p.id for p in self.entry.repo.get_all_pois() if p.id not in ids],
                            visit_mode_overrides={pid:'walk_stop' for pid in ids
                                if 'walk_stop' in self.entry.repo.get_poi_by_id(pid).visit_profile.supported_modes})
        plan = self.entry.engine.generate_route(intent_to_route_request(intent))
        if plan.status != 'success' or set(ids) != {p.poi_id for p in plan.ordered_pois}:
            raise ValueError('Curated route failed planner validation')
        stops = {p.poi_id:p for p in plan.ordered_pois}
        plan.ordered_pois = [stops[pid] for pid in ids]
        for i, stop in enumerate(plan.ordered_pois):
            km = self.entry.engine._distance(plan.ordered_pois[i-1].estimated_coordinates, stop.estimated_coordinates) if i else 0
            stop.estimated_distance_from_previous_stop_km = km
            stop.estimated_walking_minutes = km * 1000 / self.entry.engine.speed
        plan.total_estimated_distance_km = sum(s.estimated_distance_from_previous_stop_km for s in plan.ordered_pois)
        plan.total_estimated_walking_minutes = sum(s.estimated_walking_minutes for s in plan.ordered_pois)
        plan.total_estimated_minutes = plan.total_stay_minutes + plan.total_estimated_walking_minutes + plan.buffer_minutes
        intent.available_minutes = math.ceil(plan.total_estimated_minutes / 15) * 15
        # Exclusions are only used when building the editorial route, not for later walk edits.
        intent.avoid_poi_ids = []
        plan.request = vars(intent_to_route_request(intent))
        plan.remaining_minutes = intent.available_minutes - plan.total_estimated_minutes
        plan.time_utilization_ratio = plan.total_estimated_minutes / intent.available_minutes
        plan.estimated_max_single_leg_km = max(s.estimated_distance_from_previous_stop_km for s in plan.ordered_pois)
        plan.long_estimated_leg_warning = plan.estimated_max_single_leg_km > 2
        plan.explanation = 'An editorial walk through existing TraceMate places, in the displayed order. Stops use the catalogue visit profiles.'
        plan.warnings = [w for w in plan.warnings if not w.startswith(('Limited matching POIs','Estimated geometry'))]
        return plan, intent

    def catalogue(self, *, include_geometry=False):
        result = []
        for definition in self.definitions:
            item = copy.deepcopy(definition)
            plan, _ = self.plans[item['id']]
            route = WalkingRouteService().hydrate_dict(plan.to_dict())
            snapshot = self.snapshots.get(item['id'])
            coordinates = [list(s.estimated_coordinates) for s in plan.ordered_pois]
            if snapshot and snapshot['poi_ids'] == [s.poi_id for s in plan.ordered_pois] and snapshot['coordinates'] == coordinates:
                route.update(snapshot['walking'])
                item['map_image'] = snapshot['map_image']
                item['mapped_on'] = snapshot['mapped_on']
            if not include_geometry:
                # The collection uses static previews. Do not download navigation steps twice.
                route = {k:route[k] for k in ('total_estimated_distance_km','total_estimated_walking_minutes',
                    'total_estimated_minutes','total_stay_minutes','planning_distance_m','walking_distance_m',
                    'walking_duration_s','walking_data_status','walking_legs')}
                route['walking_legs'] = [{k:leg[k] for k in ('from_poi_id','to_poi_id','distance_m','duration_s','status')}
                                         for leg in route['walking_legs']]
            item['route'] = route
            result.append(item)
        return result

    def start(self, walk_id):
        if not isinstance(walk_id,str) or walk_id not in self.plans:
            raise ValueError('invalid_input')
        plan, intent = copy.deepcopy(self.plans[walk_id])
        plan = self.entry.walking_service.hydrate_walking_route(plan)
        total = plan.total_stay_minutes + (plan.walking_duration_s / 60 if plan.walking_duration_s is not None else plan.total_estimated_walking_minutes) + plan.buffer_minutes
        intent.available_minutes = max(intent.available_minutes, math.ceil(total / 15) * 15)
        plan.request['available_minutes'] = intent.available_minutes
        plan.remaining_minutes = intent.available_minutes - plan.total_estimated_minutes
        return EntryResult('success', intent, plan)
