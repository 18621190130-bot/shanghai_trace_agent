"""Adapt a classic trip to the same verified walk workspace without changing its storage."""
from copy import deepcopy
import time

from research.lab_domain import add_mention, attribute, digest, evidence, now, uid, update_node
from research.lab_maps import location
from .models import RouteStop
from .walking_models import WalkingLeg, RouteWalking, merge_geometry


def stop_location(stop):
    coords=stop.get('estimated_coordinates')
    return location({'lat':coords[0],'lng':coords[1],'coordinate_system':'GCJ02'}) if coords else None


def interests(tags):
    aliases={'local_food':['snack','restaurant'],'food':['snack','restaurant'],
             'coffee':['cafe'],'coffee_and_dessert':['cafe','dessert'],'literature':['bookshop'],
             'local_life':['snack','restaurant','craft'],'shopping':['fashion','craft'],'shopping_lifestyle':['fashion','craft'],
             'modern_city':['architecture','photography'],'parks':['photography'],'waterfront':['photography'],'gardens':['photography'],
             'industrial_heritage':['architecture'],'music':['art']}
    from research.lab_maps import CATEGORY_TYPES
    return list(dict.fromkeys(c for tag in tags for c in aliases.get(tag,[tag]) if c in CATEGORY_TYPES))


def _carry_direction_confirmation(s,trip):
    """Smart Start may reverse a confirmed, unconstrained route, not edit it.

    The canonical TripState validates each whole-route reversal (including the
    stop facts). Only inherit across that exact version lineage; a new planner
    route or an Assistant mutation must never borrow an earlier confirmation.
    """
    if trip['status']!='PLANNED' or s['proposals'] or s.get('assistant_proposal') or s.get('extraction_review'):
        return False
    confirmed=next((v for v in s['versions'] if v['id']==s.get('preview_confirmed_version')),None)
    if not confirmed or not confirmed.get('classic_version'):return False
    previous=confirmed['classic_version']
    versions=trip['route_versions']
    index=next((i for i,v in enumerate(versions) if v['version_id']==previous),-1)
    if index<0 or index==len(versions)-1:return False
    for v in versions[index+1:]:
        if v['reason']!='SMART_START_DIRECTION' or v.get('parent_version_id')!=previous:return False
        previous=v['version_id']
    return True


def sync_classic(lab,owner,trip):
    route=trip['active_route']
    with lab.lock:
        with lab.store.db() as conn:
            row=conn.execute("""SELECT t.id FROM lab_tasks t JOIN mine_owners o ON t.id=o.task_id
                WHERE o.owner=? AND json_extract(t.data,'$.classic_trip_id')=?
                AND json_extract(t.data,'$.simulation_of') IS NULL LIMIT 1""",(owner,trip['trip_id'])).fetchone()
        s=lab.store.get(row[0]) if row else lab.owned_new(owner)
        revision=trip['state_revision']
        if s['id'] in lab.busy or (s.get('classic_revision') or 0)>revision:return s
        carry_confirmation=_carry_direction_confirmation(s,trip)
        if s.get('classic_revision')==revision and s.get('preview_schema')==1:
            # Also repair already-persisted tasks affected by the old regression.
            if carry_confirmation and s.get('preview_confirmed_version')!=s['active_version']:
                current=next((v for v in s['versions'] if v['id']==s['active_version']),None)
                if current and current.get('classic_version')==trip['route_versions'][-1]['version_id']:
                    s['preview_confirmed_version']=s['active_version']
                    lab.store.save(s,s['revision'])
            return s
        by_poi={n.get('classic_id'):n for n in s['nodes'].values() if n.get('classic_id')}
        found={}
        for stop in route['ordered_pois']:
            pid=stop['poi_id'];loc=stop_location(stop)
            if not loc:raise ValueError('classic_location_unavailable')
            n=by_poi.get(pid)
            if not n:
                name=stop['name_zh'] or stop['name_en']
                ref=evidence(s,name,'classic_route','objective')
                n=add_mention(s,name,'point',ref,name)
                n['classic_id']=pid
                n['attributes']['name']=attribute(s,name,ref)
                if stop['name_en']:n['attributes']['official_name_en']=attribute(s,stop['name_en'],ref)
                n['spatial']={'entry':loc,'entry_basis':'classic_catalogue_route_anchor','map_location':loc}
                update_node(s,n,'verified')
            n['must_go']=pid in trip['current_intent'].get('must_go_poi_ids',[]) or bool(stop.get('must_go'))
            found[pid]=n['node_id']

        stops=[{'node_id':found[stop['poi_id']],'extra_stay_minutes':round(min(180,stop['estimated_stay_minutes'])),
                'direction':'forward'} for stop in route['ordered_pois']]
        done_ids=set(trip['visited_poi_ids']+trip['skipped_poi_ids'])
        # Classic routes retain their actual user-confirmed visit state.
        done=[n['node_id'] for n in by_poi.values() if n['classic_id'] in done_ids]
        done=list(dict.fromkeys([*done,*(x['node_id'] for x in stops if s['nodes'][x['node_id']]['classic_id'] in done_ids)]))
        recorded={item['node_id']:item for item in s.get('arrival_records',[])}
        s['arrival_records']=[recorded.get(nid,{'node_id':nid,'at':None,'source':'historical'}) for nid in done
                              if s['nodes'][nid]['classic_id'] in trip['visited_poi_ids']]
        leg_index={leg['to_poi_id']:leg for leg in route.get('walking_legs',[])}
        legs=[]
        for left,right in zip(route['ordered_pois'],route['ordered_pois'][1:]):
            a,b=stop_location(left),stop_location(right)
            leg=leg_index.get(right['poi_id'],{})
            verified=leg.get('status')=='AVAILABLE' and len(leg.get('polyline',[]))>=2
            entry={'to_node':found[right['poi_id']],'kind':'connector','status':'verified' if verified else 'estimate',
                   'distance_m':leg.get('distance_m') if verified else right['estimated_distance_from_previous_stop_km']*1000,
                   'minutes':leg['duration_s']/60 if verified else right['estimated_walking_minutes'],
                   'polyline':leg['polyline'] if verified else [[a['lng'],a['lat']],[b['lng'],b['lat']]],
                   'steps':leg.get('steps',[]) if verified else [],
                   'roads':[step['road'] for step in leg.get('steps',[]) if step.get('road')] if verified else [],
                   'retrieved_at':leg.get('fetched_at'),'basis':'amap_walking' if verified else 'planning_estimate'}
            legs.append(entry)
            if verified:
                proof={k:v for k,v in entry.items() if k not in ('to_node','kind')}
                s['walking_cache'][digest([a,b])]={'cached_at':time.time(),'result':proof}
        current=next((v for v in s['versions'] if v['id']==s['active_version']),None)
        current_id=trip['route_versions'][-1]['version_id']
        if not current or current.get('classic_version')!=current_id:
            validation={'passed':all(x['status']=='verified' for x in legs),'legs':legs,
                        'distance_m':sum(x['distance_m'] for x in legs),
                        'walking_minutes':sum(x['minutes'] for x in legs),
                        'total_minutes':sum(x['minutes'] for x in legs)+sum(x['extra_stay_minutes'] for x in stops)}
            version={'id':uid('version'),'classic_version':current_id,'stops':stops,'validation':validation,
                     'created_at':now(),'previous':s['active_version']}
            s['versions'].append(version)
            s.update(active_version=version['id'],proposals={},assistant_proposal=None,spine_progress_m=0.,motion={},last_discovery=None)
            if trip['status']=='PLANNED':
                s['preview_confirmed_version']=version['id'] if carry_confirmation else None
            s.pop('projection',None)
            s.pop('route_fix',None)
            lab.discovery.reset_route(s)
        if not s['original_sealed']:s.update(original=deepcopy(stops),original_sealed=True)
        intent=trip['current_intent']
        planning_tags=list(dict.fromkeys(intent.get('interest_tags',[])+intent.get('culture_tags',[])+intent.get('experience_tags',[])))
        if not s.get('classic_trip_id'):
            s['preferences']['include']=interests(planning_tags)
        s['planning_interests']=planning_tags
        from research.lab_maps import CATEGORY_TYPES
        s['preferences'].setdefault('route_exclude',deepcopy(s['preferences']['exclude']) if s.get('classic_trip_id') else [x for x in intent.get('avoid_tags',[]) if x in CATEGORY_TYPES])
        if 'avoid_terms' in s['preferences']:s['preferences'].setdefault('route_avoid_terms',deepcopy(s['preferences']['avoid_terms']))
        s['planning_constraints']={key:deepcopy(intent[key]) for key in ('avoid_poi_ids','avoid_tags','preferred_zone','travel_pace',
            'willing_to_buy_tickets','allow_mode_downgrade','visit_mode_overrides','environment_preference','avoid_crowds') if key in intent}
        policy=trip.get('interaction_policy') or {}
        constraints=route.get('composition_diagnostics',{})
        walking_km=trip['current_intent'].get('max_walking_km')
        s['preferences'].update(target_minutes=trip['remaining_minutes'],
                                hard_minutes=trip['remaining_minutes'] if policy.get('time_constraint_mode')=='hard' else None,
                                max_walking_m=1000*walking_km if walking_km is not None else None,
                                start_id=found.get(intent.get('start_poi_id')),
                                destination_id=found.get(constraints.get('walk_destination_poi_id')),
                                avoid_streets=constraints.get('walk_avoid_streets',[]))
        s.update(classic_trip_id=trip['trip_id'],classic_revision=trip['state_revision'],
                 classic_zone=route['selected_zone'],classic_visited=trip['visited_poi_ids'],
                 planning_mode=trip['current_intent'].get('route_mode'),preview_schema=1,
                 curated_walk_id=trip.get('curated_walk_id'),
                 mine_status='walking' if trip['status']=='ACTIVE' else 'ready',
                 progress=done, current_node=found.get(trip['current_poi_id']))
        from research.mine_walk import sync_route_progress
        if trip['status']=='ACTIVE':sync_route_progress(s)
        if trip['status']=='ACTIVE' and not s.get('walk_started_at'):s['walk_started_at']=time.time()
        lab.store.save(s,s['revision'])
        return s


def confirmed_route(s,version,trip):
    """Convert only the verified future into the canonical classic route schema."""
    route=trip.active_route
    old={stop['poi_id']:stop for stop in route['ordered_pois']}
    future=[x for x in version['stops'] if x['node_id'] not in s['progress']]
    nodes=s['nodes'];links={leg['to_node']:leg for leg in version['validation']['legs']}
    stops=[];legs=[]
    previous=None
    for order,raw in enumerate(future,1):
        n=nodes[raw['node_id']]
        pid=n.get('classic_id') or 'amap:'+n['provider_id']
        loc=n['spatial']['entry']
        walk=links.get(n['node_id']) if previous else None
        if previous and (not walk or walk['status']!='verified'):raise ValueError('walking_unavailable')
        if walk:
            destination=loc
            origin=previous['estimated_coordinates']
            from .walking_models import Location
            legs.append(WalkingLeg(from_poi_id=previous['poi_id'],to_poi_id=pid,from_name=previous['name_zh'],to_name=n['name'],
                 origin=Location(origin[0],origin[1],'GCJ02'),destination=Location(**destination),
                 distance_m=walk['distance_m'],duration_s=walk['minutes']*60,polyline=walk['polyline'],
                 steps=walk.get('steps',()),data_source='amap',status='AVAILABLE',fetched_at=walk.get('retrieved_at'),fallback_used=False))
        defaults=RouteStop(poi_id=pid,display_order=order,poi_type='LOCAL_EXPERIENCE',name_zh=n['name'],
                  name_en=n['attributes'].get('official_name_en',{}).get('value') or n['name'],walk_zone=route['selected_zone'],
                  estimated_stay_minutes=0,estimated_distance_from_previous_stop_km=0,estimated_walking_minutes=0,
                  recommendation_score=0,matched_tags={},reason_for_recommendation='',must_go=False,
                  selected_visit_mode='walk_stop',travel_pace=trip.current_intent['travel_pace'],requested_visit_mode='walk_stop').__dict__
        leg_km=walk['distance_m']/1000 if walk else 0
        leg_min=walk['minutes'] if walk else 0
        stop={**old.get(pid,defaults),'display_order':order,'must_go':bool(n.get('must_go')),'estimated_coordinates':[loc['lat'],loc['lng']],
              'estimated_stay_minutes':raw['extra_stay_minutes'],'estimated_distance_from_previous_stop_km':leg_km,
              'estimated_distance_from_previous':leg_km,'estimated_walking_minutes':leg_min,'estimated_walking_minutes_from_previous':leg_min}
        stops.append(stop);previous=stop
        n['classic_id']=pid
    if not stops:raise ValueError('no_remaining_stops')
    metres=sum(leg.distance_m for leg in legs)
    duration=sum(leg.duration_s for leg in legs)
    stay=sum(stop['estimated_stay_minutes'] for stop in stops)
    total=stay+duration/60
    walking=RouteWalking('AVAILABLE',metres,duration,legs,merge_geometry(x.polyline for x in legs),
                         geometry_complete=True,geometry_segments=[x.polyline for x in legs]).to_dict()
    destination=s['preferences'].get('destination_id')
    return {**route,'ordered_pois':stops,'walking_legs':walking['legs'],'route_geometry':walking['geometry'],
            'composition_diagnostics':{**route['composition_diagnostics'],'direction_locked':True,
                'walk_destination_poi_id':nodes[destination].get('classic_id') if destination else None,
                'walk_avoid_streets':s['preferences'].get('avoid_streets',[])},
            'walking_distance_m':metres,'walking_duration_s':duration,'walking_data_status':'AVAILABLE','walking':walking,
            'planning_distance_m':metres,'planning_duration_min':duration/60,'total_estimated_distance_km':metres/1000,
            'total_estimated_walking_minutes':duration/60,'total_stay_minutes':stay,'buffer_minutes':0,
            'total_estimated_minutes':total,'remaining_minutes':trip.remaining_minutes-total}


def commit_classic(app,session,body):
    """Only the server calls this method after the shared validator approves."""
    with session['lock']:
        trip=app.store.get(session['trip_id'])
        if trip.state_revision!=body['revision'] or trip.status not in ('PLANNED','ACTIVE'):raise ValueError('stale_state_conflict')
        route=deepcopy(confirmed_route(body['task'],body['version'],trip))
        intent=trip.current_intent
        intent['must_go_poi_ids']=[stop['poi_id'] for stop in route['ordered_pois'] if stop['must_go']]
        route['request']['must_go_poi_ids']=list(intent['must_go_poi_ids'])
        constraints=body['version'].get('constraints',{})
        if 'start_id' in constraints:
            nid=constraints['start_id']
            intent['start_poi_id']=body['task']['nodes'][nid].get('classic_id') if nid else None
            route['request']['start_poi_id']=intent['start_poi_id']
        policy=trip.to_dict().get('interaction_policy') or {'time_constraint_mode':'soft','target_deadline':trip.original_minutes,'hard_deadline':None}
        if 'max_walking_m' in constraints:
            intent['max_walking_km']=constraints['max_walking_m']/1000
            route['request']['max_walking_km']=intent['max_walking_km']
        if 'target_minutes' in constraints:
            target=constraints['target_minutes']
            policy['target_deadline']=trip.elapsed_minutes+target
            intent['available_minutes']=max(1,round(target))
            route['request']['available_minutes']=intent['available_minutes']
        if 'hard_minutes' in constraints:
            policy.update(time_constraint_mode='hard',hard_deadline=trip.elapsed_minutes+constraints['hard_minutes'])
        trip.commit_mutation(route,intent,policy,reason='WALK_ASSISTANT',
                             diagnostics={'source':'confirmed_map_preview','updated_limits':sorted(constraints)},
                             allow_planned=trip.status=='PLANNED')
        app.store.save_if_revision(trip,body['revision'])
        return app.current_trip(session)


def commit_gps_progress(app,session,body):
    with session['lock']:
        trip=app.store.get(session['trip_id'])
        if trip.state_revision!=body['revision'] or trip.status!='ACTIVE':
            raise ValueError('stale_state_conflict')
        dispositions=body['dispositions']
        if not dispositions or [x['poi_id'] for x in dispositions]!=trip.remaining_poi_ids[:len(dispositions)]:
            raise ValueError('stale_state_conflict')
        for item in dispositions:
            method=trip.complete_stop if item['visited'] else trip.skip_stop
            method(item['poi_id'],defer_completion=True)
        app.store.save_if_revision(trip,body['revision'])
        return app.current_trip(session)
