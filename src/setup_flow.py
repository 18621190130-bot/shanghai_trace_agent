"""Web setup provenance and bounded questions around the existing entry service."""
import copy
import math
import secrets
from .intent_models import RouteIntent, RouteMode, EntryResult, ClarificationRequest, ClarificationOption
from .intent_schema import validate_json, route_intent_schema


FIELDS = {'route_mode','available_minutes','interest_tags','culture_tags','experience_tags','travel_pace',
          'must_go_poi_ids','preferred_zone','start_poi_id','start_lat','start_lng','start_coordinate_system','surprise_seed'}
EXPLICIT = {'available_minutes','preferred_zone','travel_pace'}


def question(field, values, label):
    return ClarificationRequest(field, label, 'single_choice',
                                [ClarificationOption(str(v), v) for v in dict.fromkeys(values)])


def prepare_setup(app, session, body):
    text = body.get('text', '')
    if not isinstance(text, str) or len(text) > 2000:
        raise ValueError('invalid_input')
    form = body.get('intent', {'route_mode':'plan_for_me'})
    if not isinstance(form, dict) or set(form)-FIELDS:
        raise ValueError('invalid_input')
    validate_json(form, route_intent_schema(app.repo))
    selected = RouteIntent.from_dict(form)
    explicit = body.get('explicit_fields', [])
    if not isinstance(explicit, list) or any(not isinstance(f,str) or f not in EXPLICIT for f in explicit):
        raise ValueError('invalid_input')
    questions = []
    if text.strip():
        if selected.route_mode != RouteMode.PLAN_FOR_ME:
            raise ValueError('invalid_input')
        if app.entry.parser is None:
            raise ValueError('natural_language_unavailable')
        # Parse the user's words only: synthetic defaults must not become stated constraints.
        intent = app.entry.parse_plan(text)
        parsed_zone = intent.preferred_zone
        for field in EXPLICIT:
            parsed, chosen = getattr(intent, field), getattr(selected, field)
            stated = field in intent.explicit_fields
            if field in explicit and chosen is not None:
                if stated and parsed != chosen:
                    questions.append(question(field, [parsed,chosen], 'Choose which requirement to use.'))
                else:
                    setattr(intent,field,chosen)
            elif parsed is None or (field=='travel_pace' and not stated and parsed=='standard'):
                setattr(intent,field,chosen)
        for field in ('interest_tags','culture_tags','experience_tags'):
            setattr(intent,field,list(dict.fromkeys([*getattr(intent,field),
                *(v for v in getattr(selected,field) if v not in intent.avoid_tags)])))
        intent.must_go_poi_ids=list(dict.fromkeys([*selected.must_go_poi_ids,*intent.must_go_poi_ids]))
        required_zones = {app.repo.get_poi_by_id(pid).zone_id for pid in intent.must_go_poi_ids}
        if len(required_zones)==1 and parsed_zone is None and 'preferred_zone' not in explicit:
            intent.preferred_zone=next(iter(required_zones))
        if not any((intent.interest_tags,intent.culture_tags,intent.experience_tags)):
            # Open-ended prose is valid. Broad local-life fallback is a default, not an inferred hard constraint.
            intent.interest_tags = [t for t in ('architecture','local_life') if t not in intent.avoid_tags] or [
                t for t in app.repo.taxonomy['interest_tags'] if t not in intent.avoid_tags][:1]
    else:
        intent = selected
    if intent.route_mode == RouteMode.PLAN_FOR_ME and intent.available_minutes is None:
        intent.available_minutes = 180
    if intent.route_mode == RouteMode.SURPRISE_ME:
        if intent.available_minutes is None:intent.available_minutes = 120
        if 'surprise_seed' not in form:intent.surprise_seed = secrets.randbelow(2**31)
    session['setup_context'] = dict(text=text, form=copy.deepcopy(form), explicit_fields=list(explicit))
    session['setup_questions'] = []
    if questions:
        return pending_setup(app,session,intent,questions,'setupConflict')
    return continue_setup(app,session,intent)


def pending_setup(app,session,intent,questions,reason):
    session['setup_questions'] = questions[:2]
    session['setup_remaining'] = questions[2:]
    session['setup_reason'] = reason
    intent = copy.deepcopy(intent)
    intent.needs_clarification = True
    intent.clarification_requests = questions[:2]
    intent.missing_fields = [q.field for q in questions]
    return EntryResult('needs_clarification',intent)


def continue_setup(app,session,intent):
    intent = app.entry.clarification.prepare(intent)
    zones = {app.repo.get_poi_by_id(pid).zone_id for pid in intent.must_go_poi_ids}
    if len(zones)>1 or (zones and intent.preferred_zone and intent.preferred_zone not in zones):
        choices = sorted(zones | ({intent.preferred_zone} if intent.preferred_zone else set()))
        return pending_setup(app,session,intent,[question('preferred_zone',choices,'Choose one area; places outside it will be removed.')],'setupAreaConflict')
    if zones:intent.preferred_zone=next(iter(zones))
    result = app.entry.generate(intent)
    if result.feasibility and not result.feasibility.feasible:
        check = result.feasibility
        if check.estimated_candidate_minutes and check.estimated_candidate_minutes>intent.available_minutes:
            return pending_setup(app,session,result.intent,[question('available_minutes',
                [math.ceil(check.estimated_candidate_minutes)],'Allow the estimated time, or go back to edit places.')],'setupTimeConflict')
    return result


def answer_setup(app,session,answers):
    questions = session['setup_questions']
    if not isinstance(answers,dict) or set(answers)!={q.field for q in questions}:
        raise ValueError('invalid_input')
    intent = copy.deepcopy(session['pending'].intent)
    for q in questions:
        value = answers[q.field]
        if value not in [o.value for o in q.options]:raise ValueError('invalid_input')
        setattr(intent,q.field,value)
        if q.field=='preferred_zone' and session.get('setup_reason')=='setupAreaConflict':
            intent.must_go_poi_ids=[pid for pid in intent.must_go_poi_ids if app.repo.get_poi_by_id(pid).zone_id==value]
    remaining = session.pop('setup_remaining',[])
    session['setup_questions']=[]
    if remaining:return pending_setup(app,session,intent,remaining,'setupConflict')
    return continue_setup(app,session,intent)
