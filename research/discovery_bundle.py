"""Pure, location-driven scheduling and independent member lifecycles.

No provider or model call belongs in this module. Exposure is reported by
the foreground UI in real milliseconds, independently of the walk clock.
"""
from copy import deepcopy

from .lab_domain import uid
from .lab_discovery import filter_candidate
from .mine_walk import business_time, usable_fix
from .lab_maps import distance
from .serendipity import references, score, time_context, value_filter, rerank, history_entry, detour_band
from .discovery_records import capture, preserve_records


def select_bundle(items,reference,clock,policy,config):
    if not items:return [],[]
    top=max(x['score'] for x in items)
    compatible=[x for x in items if x['score']>=policy.minimum_score and top-x['score']<=config.score_delta+1e-8]
    rejected=[{'poi_id':x['poi_id'],'name':x['row']['name'],'reason':'outside_bundle_score_delta'}
              for x in items if x not in compatible]
    # At very similar utility, present a verified opportunity which is about
    # to pass first. This affects selection, never the persisted quality S.
    selected,skipped=rerank(compatible,reference,clock,policy,config.max_bundle,
        selection_adjustment=lambda x:.012*max(0,1-max(0,x.get('decision_seconds',180)-30)/60),
        avoid_recent_bundle=True)
    rejected+=skipped
    # Coincident entrances and highly similar category choices are not three
    # independent opportunities. Keep alternatives that a user can distinguish.
    final=[]
    for item in selected:
        dest=item['detour'].get('destination') or item['row'].get('entry') or item['row']['location']
        if item['brand'].get('key') and not item.get('explicit_brand_request') and any(
                x['brand'].get('key')==item['brand']['key'] for x in final):
            rejected.append({'poi_id':item['poi_id'],'name':item['row']['name'],'reason':'duplicate_bundle_brand'});continue
        if any(item['category']==old['category'] and distance(dest,old['detour'].get('destination') or old['row'].get('entry') or old['row']['location'])<25 for old in final):
            rejected.append({'poi_id':item['poi_id'],'name':item['row']['name'],'reason':'same_spatial_experience'});continue
        final.append(item)
    return final,rejected


class DiscoveryBundleMixin:
    def bundle(self,s):return s.get('discovery_bundle')

    def record_event(self,s,items,front,manual=False):
        """One event, 1–3 members, immutable initial exposure requirement."""
        if not items:return
        c=self.config;clock=business_time(s)
        event_id=uid('bundle')
        required=c.visible_base_ms+c.visible_per_additional_ms*(len(items)-1)
        event={'id':event_id,'initial_count':len(items),'member_ids':[x['node_id'] for x in items],
               'required_ms':required,'status':'expanded','shown_at':clock,'shown_real':self.real_clock(),
               'displayed_m':front,'displayed_location':deepcopy((s.get('position') or {}).get('location')),
               'manual':manual,'route_version':s['active_version'],'context_key':self.context_key(s)}
        s['discovery_bundle']=event
        s.setdefault('discovery_events',{})[event_id]=deepcopy(event)
        s['last_discovery_event_at']=clock
        s['recommendations']=items
        s['discovery_status']='shown'
        for index,item in enumerate(items):
            item['bundle_id']=event_id;item['shown_real']=event['shown_real']
            plan=item['detour'].get('timing',{})
            s.setdefault('discovery_log',{})[item['node_id']]={**history_entry(item,'shown',clock),'status':'shown',
                'snapshot':capture(s,item),
                'bundle_id':event_id,'bundle_index':index,'candidate_found_m':plan.get('front_m'),'displayed_m':front,
                'displayed_location':event['displayed_location'],'decision_seconds':item.get('decision_seconds'),
                'turn_m':plan.get('turn_m'),'score':item['score'],'metrics':item['metrics'],
                'novelty_components':item.get('novelty_components'),'time_context':item.get('time_context'),
                'brand':item.get('brand'),'diversity':item.get('diversity'),'visible_required_ms':required}

    def update_event(self,s,**changes):
        event=self.bundle(s)
        if not event:return
        event.update(changes)
        stored=s.setdefault('discovery_events',{}).setdefault(event['id'],deepcopy(event))
        stored.update(deepcopy(changes))

    def close_if_empty(self,s):
        if not s.get('recommendations') and self.bundle(s):
            self.update_event(s,status='finished',finished_at=business_time(s))
            s['discovery_bundle']=None
            s['discovery_status']='upcoming'

    def remove_member(self,s,item,reason,visible_ms=0,*,archive=True):
        preserve_records(s)
        nid=item['node_id']
        s['recommendations']=[x for x in s.get('recommendations',[]) if x['node_id']!=nid]
        s['discovery_hints']=[x for x in s.get('discovery_hints',[]) if x['node_id']!=nid]
        if archive:
            log=s.setdefault('discovery_log',{}).setdefault(nid,{'node_id':nid,'poi_id':item.get('poi_id'),'extra_minutes':item['detour']['extra_minutes']})
            if 'snapshot' not in log:log['snapshot']=capture(s,item)
            log.update(status='passed' if reason.startswith('passed') else 'no_longer_on_route',
                       reason=reason,expired_at=business_time(s),expired_m=self.forward_progress(s),
                       visible_ms=max(visible_ms,log.get('visible_ms',0)))
        self.close_if_empty(s)

    def move_to_hints(self,s):
        """Keep previous valid places accessible without blocking a new event."""
        previous=s.get('recommendations',[])
        hints=s.setdefault('discovery_hints',[])
        known={x['node_id'] for x in hints}
        for item in previous:
            if item.get('off_route'):self.remove_member(s,item,item['off_route']['reason']);continue
            if item['node_id'] not in known:hints.append(item)
            if log:=s.get('discovery_log',{}).get(item['node_id']):log['status']='collapsed'
        s['discovery_hints']=hints[-6:]
        s['recommendations']=[]
        self.close_if_empty(s)

    def finalize_bundle(self,s,visible_ms=0,member_ms=None):
        event=self.bundle(s)
        if not event:return False
        member_ms=member_ms or {}
        old=event.get('visible_ms',0)
        if visible_ms>old:self.update_event(s,visible_ms=visible_ms)
        changed=visible_ms>old
        for nid,ms in member_ms.items():
            if record:=s.get('discovery_log',{}).get(nid):
                if ms>record.get('visible_ms',0):record['visible_ms']=ms;changed=True
        if visible_ms<event['required_ms'] or event['status']=='deferred':return changed
        if event['status']=='expanded':
            self.update_event(s,status='collapsed',collapsed_at=business_time(s));changed=True
        for item in list(s.get('recommendations',[])):
            if off:=item.get('off_route'):
                self.remove_member(s,item,off['reason'],member_ms.get(item['node_id'],0));changed=True
            else:
                record=s['discovery_log'][item['node_id']]
                if record['status']=='shown':record['status']='collapsed';changed=True
        if s.get('recommendations'):s['discovery_status']='collapsed'
        self.close_if_empty(s)
        return changed

    def accept_bundle_member(self,s,nid):
        s['recommendations']=[x for x in s.get('recommendations',[]) if x['node_id']!=nid]
        if s['recommendations']:
            self.update_event(s,status='deferred')
            for other in s['recommendations']:
                if log:=s.get('discovery_log',{}).get(other['node_id']):log['status']='deferred'
        else:self.close_if_empty(s)
        s['discovery_hints']=[x for x in s.get('discovery_hints',[]) if x['node_id']!=nid]

    def resume_bundle(self,s):
        if self.bundle(s) and self.bundle(s)['status']=='deferred':
            self.update_event(s,status='collapsed',resumed_at=business_time(s))
            for item in s.get('recommendations',[]):
                if log:=s.get('discovery_log',{}).get(item['node_id']):log['status']='collapsed'

    def expire_old_cards(self,s):
        # V2 decisions can't be reused with the new direction/window geometry.
        old=[x for x in s.get('recommendations',[]) if x.get('algorithm')!=self.VERSION]
        if old:
            for item in old:
                self.remove_member(s,item,'stale_discovery_algorithm')
            s['last_discovery']=None

    def actual_plans(self,item):
        d=item['detour']
        return d.get('alternatives') or ([{k:v for k,v in d.items() if k!='alternatives'}] if d.get('timing') else [])

    def plan_value(self,s,item,plan,front,prefs,reference):
        clock=business_time(s);d=deepcopy(plan)
        if not d.get('timing') or d['timing'].get('direction',1)!=self.state(s)['direction']:return None,'direction_changed'
        timing=d['timing'];seconds=(timing['turn_m']-front)/self.speed(s)
        eta=max(0,d['legs'][0]['minutes']+(timing.get('probe_origin_m',timing['turn_m'])-front)/self.speed(s)/60)
        row={**item['row'],'route_context':{**item['row'].get('route_context',{}),'access_geometry':d.get('access_geometry')}}
        context=time_context(row,prefs,clock,eta,item.get('semantic'),basis='updated_verified_walk_eta')
        parts=score(row,prefs,item.get('semantic'),reference,d['extra_minutes'],policy=self.policy,context=context)
        reason=value_filter(row,parts,prefs,d['extra_minutes'],self.policy)
        if not reason and (hard:=prefs.get('hard_minutes')) is not None:
            remaining=item.get('remaining_estimate_minutes')
            elapsed=max(0,(clock-s.get('walk_started_at',clock))/60)
            walked=max(0,front-timing.get('front_m',front))/self.speed(s)/60
            if remaining is None or elapsed+max(d['extra_minutes'],remaining-walked)>hard:
                reason='hard_remaining_budget_unverified_or_exceeded'
        if reason:return None,reason
        d['alternatives']=deepcopy(self.actual_plans(item))
        d['timing']={**timing,'decision_seconds':round(seconds)}
        return {**item,**parts,'algorithm':self.VERSION,'row':row,'detour':d,'decision_seconds':round(seconds),
                'detour_band':detour_band(d['extra_minutes'],self.policy),
                'timing_score':self.timing_score(seconds,timing.get('on_spine',False))},None

    def is_urgent(self,item):
        return item['score']>=self.config.urgent_score and item['metrics']['relevance']>=self.config.urgent_relevance

    def evaluate_pool_item(self,s,item,front,prefs,reference):
        c=self.config;clock=business_time(s)
        if item.get('algorithm')!=self.VERSION:return None,'stale_discovery_algorithm',False
        if item.get('context_key')!=self.context_key(s):return None,'route_or_preferences_changed',False
        if self.real_clock()-item.get('verified_real',0)>=c.path_ttl_real_s:return None,'candidate_expired',False
        reason=filter_candidate(item['row'],s,clock,prefs)
        if reason:return None,reason,False
        available=[];reasons=[]
        for plan in self.actual_plans(item):
            p=plan['timing'];seconds=(p['turn_m']-front)/self.speed(s)
            minimum=c.on_spine_minimum_s if p.get('on_spine') else c.minimum_window_s
            if seconds<minimum:reasons.append('decision_window_passed');continue
            value,reason=self.plan_value(s,item,plan,front,prefs,reference)
            if reason:reasons.append(reason);continue
            if seconds<c.preferred_window_min_s and not self.is_urgent(value):
                reasons.append('too_late_for_ordinary_candidate');continue
            available.append(value)
        if not available:return None,(next((r for r in reasons if r not in ('decision_window_passed','too_late_for_ordinary_candidate')),None) or (reasons[0] if reasons else 'no_verified_path')),False
        # A later verified departure can keep a candidate valid after the
        # cheapest/first one has passed. Prefer actual in-window alternatives.
        eligible=[x for x in available if x['decision_seconds']<=c.preferred_window_max_s]
        choices=eligible or available
        selected=max(choices,key=lambda x:(x['score']-x.get('brand_penalty',0),x['timing_score'], -x['detour']['extra_minutes']))
        return selected,None,bool(eligible)

    def estimated_return_cost(self,s,item,front):
        d=item['detour'];p=d.get('timing',{})
        if front is None or s.get('projection',{}).get('gap',999)>60 or p.get('direction',1)!=self.state(s)['direction']:return None
        if 'probe_origin_m' not in p or 'reentry_m' not in p or d.get('inserted_minutes') is None:return None
        start,reentry=p['probe_origin_m'],p['reentry_m']
        end=max(front,reentry)
        a=self.interval_minutes(s,front,start,p.get('direction',1))
        b=self.interval_minutes(s,reentry,end,p.get('direction',1))
        base=self.interval_minutes(s,front,end,p.get('direction',1))
        if any(x is None for x in (a,b,base)):return None
        return max(0,round(a+d['inserted_minutes']+b-base,1))

    def assess_member(self,s,item,front,protected):
        """Two reliable fixes establish spatial invalidity; keep protection independent."""
        if not usable_fix(s,35) or not s.get('projection'):return
        fix=s['position'];clock=business_time(s);p=s['projection'];log=s.get('discovery_log',{}).get(item['node_id'],{})
        prefs=self.preferences(s)
        own_ref=[x for x in references(s) if x.get('poi_id')!=item.get('poi_id')]
        # Explicit user rejection/acceptance removes a member elsewhere.
        view={**s,'discovery_log':{k:v for k,v in s.get('discovery_log',{}).items() if k!=item['node_id']}}
        blocked=filter_candidate(item['row'],view,clock,prefs)
        reason=None
        if blocked:reason=blocked
        elif item.get('context_key') and item['context_key'][0]!=s['active_version']:reason='route_changed'
        elif item.get('context_key') and item['context_key'][3]!=self.state(s)['direction']:reason='direction_changed'
        elif self.real_clock()-item.get('verified_real',self.real_clock())>=self.config.path_ttl_real_s:reason='candidate_expired'
        elif p['gap']>self.config.deviation_enter_m:reason='left_route_corridor'
        elif front is not None:
            tolerance=max(28,fix['accuracy']+12)
            plans=self.actual_plans(item);valid=[];reasons=[]
            for plan in plans:
                if plan['timing']['turn_m']<front-tolerance:continue
                val,why=self.plan_value(s,item,plan,front,prefs,own_ref)
                if why:reasons.append(why)
                if val:valid.append(val)
            if valid:
                best=max(valid,key=lambda x:(x['decision_seconds']>=0,x['score'],x['decision_seconds']))
                item.update(detour=best['detour'],time_context=best['time_context'],decision_seconds=best['decision_seconds'])
            elif 'known_closed_at_arrival' in reasons:reason='known_closed_at_arrival'
            elif plans and all(front>pl['timing']['turn_m']+tolerance for pl in plans):reason='passed_departure_after_consistent_fixes'
            elif reasons:reason=reasons[0]
            elif not plans:
                # Explicit manual finds have a verified direct path, not an
                # invented future turn. Age or movement makes it historical.
                d=item['detour']
                context=time_context(item['row'],prefs,clock,d['legs'][0]['minutes'],item.get('semantic'))
                item['time_context']=context
                if context['open_at_arrival']=='closed':reason='known_closed_at_arrival'
                elif d.get('origin') and distance(fix['location'],d['origin'])>250:reason='left_manual_search_area'
        if not reason:
            item.pop('pass_confirmations',None)
            if front is not None and p['gap']<self.config.deviation_exit_m and (
                not item['detour'].get('timing') or item['detour']['timing']['turn_m']>=front+15
            ):
                item.pop('off_route',None)
            return
        previous=item.get('pass_confirmations',{})
        if previous.get('reason')!=reason:previous={'count':0,'at':clock-3}
        if clock-previous['at']>=3:
            previous={'count':previous['count']+1,'at':clock,'reason':reason}
            item['pass_confirmations']=previous
        if previous['count']<self.config.pass_samples:return
        # Never synchronously query a new path on GPS updates.
        estimate=self.estimated_return_cost(s,item,front) if reason.startswith('passed') else None
        item['off_route']={'reason':reason,'extra_minutes':estimate,'cost_basis':'verified_cached_spine_estimate' if estimate is not None else 'revalidation_required'}
        log.update(invalidity_reason=reason,passed_at=log.get('passed_at',clock),passed_m=front,updated_extra_minutes=estimate)
        if not protected:self.remove_member(s,item,reason,log.get('visible_ms',0))

    def schedule(self,s,visible_ms=0):
        self.sync_context(s)
        self.expire_old_cards(s)
        if s.get('branch') or s.get('route_completion') or not s.get('active_discovery'):return
        event=self.bundle(s);front=self.forward_progress(s);clock=business_time(s)
        if event and event['status']=='deferred':self.resume_bundle(s)
        event=self.bundle(s)
        protected=bool(event and event['status']=='expanded' and visible_ms<event['required_ms'])
        for item in list(s.get('recommendations',[])):
            self.assess_member(s,item,front,protected)
        for hint in list(s.get('discovery_hints',[])):
            self.assess_member(s,hint,front,False)
        self.finalize_bundle(s,visible_ms)
        if front is None:return
        state=self.state(s);pool=state['candidates'];prefs=self.preferences(s);ref=references(s)
        eligible=[];rejections=[]
        for nid,item in list(pool.items()):
            value,reason,within=self.evaluate_pool_item(s,item,front,prefs,ref)
            if reason:
                record={'node_id':nid,'poi_id':item['poi_id'],'name':item['row']['name'],'reason':reason,
                        'front_m':front,'turn_m':item['detour']['timing']['turn_m'],'at':clock,'last_eligible_at':item.get('last_eligible_at')}
                rejections.append(record)
                if reason in ('decision_window_passed','too_late_for_ordinary_candidate'):
                    state.setdefault('missed_windows',[]).append(record);state['missed_windows']=state['missed_windows'][-120:]
                del pool[nid];continue
            pool[nid]=value
            if within:
                value['last_eligible_at']=clock;eligible.append(value)
        event=self.bundle(s)
        blocked=None
        if s.get('discovery_paused_ui'):blocked='interaction_paused'
        elif s.get('motion',{}).get('status')!='moving':blocked='not_moving'
        elif s.get('visit_state') in ('eating','area_exploration','heading_to_discovery'):blocked='activity_paused'
        elif event and event['status']=='expanded':blocked='event_in_progress'
        chosen=[];diversity=[]
        if not blocked and eligible:
            chosen,diversity=select_bundle(eligible,ref,clock,self.policy,self.config)
            interval=clock-s.get('last_discovery_event_at',-1e12)
            remaining_cooldown=self.config.event_cooldown_s-interval
            # Do not deliberately wait until an excellent place is <60 s
            # away. If regular cooldown would consume its ideal window,
            # allow the exceptional push while there is still time to decide.
            imminent=any(self.is_urgent(x) and
                max(0,x['decision_seconds']-self.config.preferred_window_min_s)<=remaining_cooldown
                for x in chosen)
            if remaining_cooldown>0 and not (imminent and interval>=self.config.urgent_cooldown_s):
                chosen=[];blocked='event_cooldown'
        state['last_schedule']={'at':clock,'front_m':front,'eligible':[{'node_id':x['node_id'],'score':x['score'],'decision_seconds':x['decision_seconds'],'turn_m':x['detour']['timing']['turn_m']} for x in eligible],
            'rejections':rejections+diversity,'blocked':blocked,'selected':[x['node_id'] for x in chosen]}
        if chosen:
            if s.get('recommendations'):self.move_to_hints(s)
            for item in chosen:pool.pop(item['node_id'],None)
            self.record_event(s,chosen,round(front,1))
        elif not s.get('recommendations'):
            s['discovery_status']='upcoming' if pool else 'no_suitable_candidates'
