"""Immutable end-of-walk records, independent of the live itinerary.

The original settlement UI consumes these facts for every planning mode.
Missing measured movement remains unknown, never a planned-distance estimate.
"""
from copy import deepcopy
from datetime import datetime
import math


TERMINAL = ('COMPLETED', 'ABANDONED')


def timestamp(value):
    if isinstance(value, (int, float)) and math.isfinite(value):
        return float(value)
    try:
        return datetime.fromisoformat(value).timestamp()
    except (TypeError, ValueError):
        return None


def measured(value):
    return round(value) if isinstance(value, (int, float)) and math.isfinite(value) and value >= 0 else None


def trip_stops(trip):
    """Classic mutations store the future only; recover the disposed prefix."""
    visited, skipped = set(trip['visited_poi_ids']), set(trip['skipped_poi_ids'])
    known = {}
    for version in trip.get('route_versions', []):
        for stop in version['route_snapshot']['ordered_pois']:
            known[stop['poi_id']] = stop
    active = trip['active_route']['ordered_pois']
    present = {stop['poi_id'] for stop in active}
    disposed = list(dict.fromkeys(event.get('payload', {}).get('poi_id') for event in trip['event_history']
                                 if event.get('event_type', event.get('kind')) in ('stop_completed', 'stop_skipped')))
    prefix = [known[pid] for pid in [*disposed, *trip['visited_poi_ids'], *trip['skipped_poi_ids']]
              if pid in known and pid not in present]
    order = {stop['poi_id']: stop for stop in [*prefix, *active]}
    return [{**deepcopy(stop), 'id': pid, 'classic_id': pid,
             'name_zh': stop.get('name_zh') or stop.get('name_en') or pid,
             'name_en': stop.get('name_en') or stop.get('name_zh') or pid,
             'visit_status': 'visited' if pid in visited else 'skipped' if pid in skipped else 'not_visited'}
            for pid, stop in order.items()]


def counts(stops):
    visited = sum(stop['visit_status'] == 'visited' for stop in stops)
    total = len(stops)
    return {'visited_count': visited, 'total_stops': total,
            'completion_rate': int(100 * visited / total + .5) if total else 0}


def core_visits(stops):
    # Core IDs are stable catalogue identities; Amap IDs are not Core POIs.
    from .poi_repository import POIRepository
    known = {poi.id for poi in POIRepository().get_all_pois()}
    return list(dict.fromkeys(x['classic_id'] for x in stops if x['visit_status'] == 'visited'
                              and x.get('classic_id') in known))


def trip_times(trip):
    events = trip.get('event_history', [])
    start = next((e for e in events if e.get('event_type', e.get('kind')) == 'trip_started'), {})
    end = next((e for e in reversed(events) if e.get('event_type', e.get('kind')) in
                ('trip_completed', 'trip_abandoned')), {})
    started = timestamp(start.get('timestamp', start.get('at')))
    ended = timestamp(end.get('timestamp', end.get('at'))) or timestamp(trip.get('updated_at'))
    return started,ended


def trip_record(trip):
    started,ended=trip_times(trip)
    stops = trip_stops(trip)
    return {'id': 'trip:' + trip['trip_id'], 'kind': 'classic', 'trip_id': trip['trip_id'],
            'mode': trip.get('current_intent', {}).get('route_mode'), 'status': trip['status'],
            'curated_id': trip.get('curated_walk_id'), 'started_at': started, 'ended_at': ended,
            'elapsed_seconds': int(max(0, ended - started)) if started is not None and ended is not None else None,
            'distance_m': None, 'walking_seconds': None, **counts(stops), 'core_visited': core_visits(stops),
            'discoveries': 0, 'discovery_records': {},
            'route_snapshot': {'version_id': trip['route_versions'][-1]['version_id'], 'stops': stops,
                               'legs': deepcopy(trip['active_route'].get('walking_legs', []))}}


def task_record(s, *, canonical=None, ended_at=None):
    """Record the final confirmed route, actual arrivals and measured motion."""
    from research.lab_domain import active_stops
    from research.discovery_records import preserve_records
    if s.get('settlement'):
        return deepcopy(s['settlement'])
    preserve_records(s)
    simulated = bool(s.get('simulation_of'))
    kind = 'simulation' if simulated else 'classic' if s.get('classic_trip_id') else 'mine'
    record_id = ('trip:' + s['classic_trip_id']) if kind == 'classic' else kind + ':' + s['id']
    arrivals = {r['node_id']: r for r in s.get('arrival_records', [])}
    progress = set(s.get('progress', []))
    canonical_visited = set(canonical['visited_poi_ids']) if canonical and not simulated else set()
    canonical_skipped = set(canonical['skipped_poi_ids']) if canonical and not simulated else set()
    stops = []
    for item in active_stops(s):
        nid = item['node_id']; node = s['nodes'][nid]; attrs = node.get('attributes', {})
        pid = node.get('classic_id')
        status = ('visited' if nid in arrivals or pid in canonical_visited else
                  'skipped' if nid in progress or pid in canonical_skipped else 'not_visited')
        stops.append({'id': nid, 'node_id': nid, 'classic_id': pid, 'poi_id': node.get('provider_id'),
                      'name_zh': node['name'], 'name_en': attrs.get('official_name_en', {}).get('value') or node['name'],
                      'kind': node['kind'], 'visit_status': status, 'arrival': deepcopy(arrivals.get(nid)),
                      'stay_minutes': item.get('extra_stay_minutes', 0), 'direction': item.get('direction', 'forward'),
                      'entry': deepcopy(node.get('spatial', {}).get('entry')),
                      'photo': attrs.get('photo', {}).get('value')})
    if canonical and not simulated:
        # A legacy Classic session may have been attached only after a replan.
        represented = {x.get('classic_id') for x in stops}
        stops = [x for x in trip_stops(canonical) if x['classic_id'] not in represented and
                 x['visit_status'] != 'not_visited'] + stops
    version = next((x for x in s['versions'] if x['id'] == s['active_version']), {})
    legacy = s.get('summary') or {}
    ended = timestamp(ended_at) if ended_at is not None else timestamp(legacy.get('ended_at'))
    if ended is None:
        if s.get('mine_status')=='ended':
            ended=timestamp(s.get('clock',{}).get('now')) if simulated else timestamp((s.get('job') or {}).get('started_at'))
        else:
            from research.mine_walk import business_time
            ended = business_time(s)
    started = timestamp(s.get('walk_started_at'))
    if canonical and not simulated and canonical['status'] in TERMINAL:
        real_start,real_end=trip_times(canonical)
        started=real_start if real_start is not None else started
        ended=real_end if real_end is not None else ended
    elapsed = int(max(0, ended - started)) if started is not None and ended is not None else measured(
        legacy['elapsed_minutes'] * 60) if isinstance(legacy.get('elapsed_minutes'), (int, float)) else None
    metrics = s.get('walk_metrics') or {}
    discovered = len({h['node_id'] for h in s.get('history', []) if h.get('action') == 'accept' and
                      h.get('intent', 'experience') == 'experience'})
    if not s.get('history') and isinstance(legacy.get('discoveries'), int):
        discovered = legacy['discoveries']
    status = 'COMPLETED' if stops and stops[-1]['visit_status'] == 'visited' and all(
        x['visit_status'] != 'not_visited' for x in stops) else 'ABANDONED'
    if canonical and not simulated and canonical['status'] in TERMINAL:
        status = canonical['status']
    return {'id': record_id, 'kind': kind, 'task_id': s['id'], 'trip_id': s.get('classic_trip_id'),
            'simulation_of': s.get('simulation_of'), 'published_walk': deepcopy(s.get('published_walk')),
            'mode': (canonical or {}).get('current_intent', {}).get('route_mode')
            or s.get('planning_mode') or ('make_it_mine' if not s.get('classic_trip_id') else None),
            'status': status, 'started_at': started, 'ended_at': ended, 'elapsed_seconds': elapsed,
            'distance_m': measured(metrics.get('distance_m')), 'walking_seconds': measured(metrics.get('seconds')),
            **counts(stops), 'core_visited': [] if simulated else core_visits(stops),
            'discoveries': discovered, 'discovery_records': deepcopy(s.get('discovery_log', {})),
            'route_snapshot': {'version_id': s['active_version'], 'stops': stops,
                              'legs': deepcopy(version.get('validation', {}).get('legs', []))}}


def summary(record):
    """Compact history index; route geometry and discovery details load on selection."""
    stops = record['route_snapshot']['stops']
    elapsed = record.get('elapsed_seconds')
    return {k: record.get(k) for k in ('id','kind','mode','status','task_id','trip_id','simulation_of','ended_at','published_walk',
                'elapsed_seconds','distance_m','walking_seconds','visited_count','total_stops','completion_rate','discoveries')} | {
            'elapsed_minutes': round(elapsed / 60) if elapsed is not None else None,
            'progress_m': record.get('distance_m'), 'stops': [x['name_zh'] for x in stops],
            'route_names': [{'zh':x['name_zh'],'en':x['name_en']} for x in stops],
            'visited_stops': [x['name_zh'] for x in stops if x['visit_status'] == 'visited']}
