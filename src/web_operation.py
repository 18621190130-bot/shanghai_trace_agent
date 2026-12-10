"""Prepare against isolated snapshots, then atomically commit after version checks."""
import copy
import threading
from .trip_store import InMemoryTripStore, TripService, StaleStateConflict
from .trip_conversation import InMemoryTripConversationStore


class PendingAttachment:
    def __init__(self):self.value=None;self.archive=None
    def attach(self,session,trip_id,curated_id):
        self.value=(trip_id,curated_id);session.update(mine_task=None,settlement_id=None)
    def archive_walk(self,session,record,*,clear_trip=None,clear_mine=None,select=True):
        self.archive=(record,clear_trip,clear_mine,select)
        if session.get('trip_id')==clear_trip:session['trip_id']=None
        if session.get('mine_task')==clear_mine:session['mine_task']=None
        if select:session['settlement_id']=record['id']
        return record


def route_operation(app,session,method,body,expected_trip_id=...):
    if not app.accounts:return getattr(app,method)(session,body)
    # The session, old trip and conversation are copied while SQLite is locked.
    with app.database.lock:
        app.accounts.sync(session)
        trip_id=session['trip_id']
        mine_task=session.get('mine_task')
        if expected_trip_id is not ... and expected_trip_id!=trip_id:
            raise StaleStateConflict('stale_state_conflict')
        epoch=session.get('_route_epoch',0)
        owner_epoch=app._route_epochs.get(session['owner'],0)
        history=copy.deepcopy(session.get('change_history',[]))
        local={k:copy.deepcopy(v) for k,v in session.items() if k!='lock'}
        local['lock']=threading.RLock()
        before=app.store.get(trip_id) if trip_id else None
        conversation=app.conversations.get(trip_id) if trip_id else None

    worker=copy.copy(app)
    worker.store=InMemoryTripStore()
    if before:worker.store.create(before)
    worker.trips=TripService(worker.store)
    worker.replans=copy.copy(app.replans);worker.replans.store=worker.store
    worker.accounts=PendingAttachment()
    worker.conversations=InMemoryTripConversationStore()
    if conversation is not None:worker.conversations.set(trip_id,conversation)
    # No database connection or transaction is used during provider waits.
    result=getattr(worker,method)(local,body)

    with app.database.lock:
        with app.database.transaction():
            current={'owner':session['owner'],'token_hash':session['token_hash']}
            app.accounts.sync(current)  # Recheck authentication, including logout/guest merge.
            if (current.get('mine_task')!=mine_task or current['trip_id']!=trip_id or session.get('_route_epoch',0)!=epoch
                    or app._route_epochs.get(session['owner'],0)!=owner_epoch):
                raise StaleStateConflict('stale_state_conflict')
            if current.get('change_history',[])!=history:
                raise StaleStateConflict('stale_state_conflict')
            if before and app.store.get(trip_id).state_revision!=before.state_revision:
                raise StaleStateConflict('stale_state_conflict')
            if trip_id and app.conversations.get(trip_id)!=conversation:
                raise StaleStateConflict('stale_state_conflict')
            if before:
                changed=worker.store.get(trip_id)
                if changed.to_dict()!=before.to_dict():app.store.save_if_revision(changed,before.state_revision)
            new_id=local.get('trip_id')
            if new_id and new_id!=trip_id:
                app.store.create(worker.store.get(new_id))
            if worker.accounts.value:
                app.accounts.attach(local,*worker.accounts.value)
            if worker.accounts.archive:
                record,clear_trip,clear_mine,select=worker.accounts.archive
                app.accounts.archive_walk(local,record,clear_trip=clear_trip,clear_mine=clear_mine,select=select)
            app.accounts.persist(local)
        retained={k:session[k] for k in ('lock','touched') if k in session}
        session.clear();session.update(local);session.update(retained)
        session['_route_epoch']=epoch+1
        app._route_epochs[session['owner']]=owner_epoch+1
        for key in {trip_id,new_id}-{None}:
            pending=worker.conversations.get(key)
            if pending is None:app.conversations.clear(key)
            else:app.conversations.set(key,pending)
    return result
