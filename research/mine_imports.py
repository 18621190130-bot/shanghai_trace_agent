"""Per-owner daily guide allowance and reusable, task-independent extractions."""
from copy import deepcopy
import hashlib
import json
import threading
from datetime import timedelta

from .lab_domain import add_mention, evidence
from .lab_import import CACHE_DAYS, guide_input, today
from .mine_verification import AutoVerifier, initialize_mine

DAILY_GUIDES = 3
# The web service has a single worker. Serialize import misses, never hold SQLite
# write locks over network/OCR calls. Other walk operations do not take this lock.
_import_lock = threading.Lock()


def digest(parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def setup(store):
    with store.db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS guide_daily(
            day TEXT, owner TEXT, guide TEXT, PRIMARY KEY(day,owner,guide))""")
        db.execute("""CREATE TABLE IF NOT EXISTS guide_templates(
            guide TEXT PRIMARY KEY, day TEXT, payload TEXT NOT NULL)""")


def template(s):
    # Keep only grounded mentions. Never copy task ids, user data, chats, GPS,
    # preferences, recommendations, provider billing or verification state.
    order = {role['node_id']: i for i, role in enumerate(s['roles'])}
    items = []
    for role in s['roles']:
        node = s['nodes'][role['node_id']]
        source = s['evidence'][node['source_refs'][0]]
        items.append(dict(name=node['name'], kind=node['kind'], quote=node['quote'],
                          source=source['source'], needs_review=source.get('needs_review', False),
                          url=source.get('url'), published_at=source.get('published_at'),
                          anchor=order.get(role['anchor_id'])))
    return dict(count=len(s['original']), items=items)


def restore(s, data):
    s.update(original_sealed=True, mine_status='review', roles=[], original=[])
    for i, item in enumerate(data['items']):
        ref = evidence(s, item['quote'], item['source'], 'reported', url=item['url'],
                       published_at=item['published_at'], needs_review=item['needs_review'])
        node = add_mention(s, item['name'], item['kind'], ref, item['quote'])
        main = i < data['count']
        if main:
            s['original'].append(dict(node_id=node['node_id'], extra_stay_minutes=0))
        anchor = s['original'][item['anchor']]['node_id'] if item['anchor'] is not None else None
        s['roles'].append(dict(node_id=node['node_id'], role='route_anchor' if main else 'optional_experience',
                               anchor_id=anchor, association={'status':'source_reported'} if anchor else None))


def import_guide(lab, state, args, extract):
    if state['original_sealed'] or state.get('mine_status') != 'importing':
        raise ValueError('original_is_immutable_create_new_task')
    # A failed earlier attempt or a manually added node must never supply evidence
    # for another note or end up in a shared extraction.
    s = deepcopy(state)
    s.update(nodes={}, evidence={}, original=[], extraction_review=False, proposals={}, notices=[])
    with _import_lock:
        day = today()
        with lab.store.db() as db:
            owner = db.execute('SELECT owner FROM mine_owners WHERE task_id=?', (s['id'],)).fetchone()
            if not owner:
                raise ValueError('task_not_found')
            owner = owner[0]
            db.execute('DELETE FROM guide_daily WHERE day<?', (day.isoformat(),))
            db.execute('DELETE FROM guide_templates WHERE day<=?', ((day-timedelta(days=CACHE_DAYS)).isoformat(),))
        share, text = guide_input(args)
        images = args.get('images') or []
        # Public links share a cache by note id. A private supplement always
        # produces a distinct, owner-scoped key, even with a public link.
        note = None
        if share:
            try:
                with lab.store.db() as db:
                    count = db.execute('SELECT COUNT(*) FROM guide_daily WHERE day=? AND owner=?',
                                       (day.isoformat(), owner)).fetchone()[0]
                note, _ = lab.importer.resolve(share, allow_paid=count < DAILY_GUIDES)
            except (ValueError, OSError):
                if not images:
                    raise
                share = ''
            else:
                share = 'https://www.xiaohongshu.com/explore/' + note
        key = digest(['note', note] if note and not images else ['private', owner, note, text, images])
        with lab.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            previous = {r[0] for r in db.execute('SELECT guide FROM guide_daily WHERE day=? AND owner=?',
                                                (day.isoformat(), owner))}
            if key not in previous and len(previous) >= DAILY_GUIDES:
                raise ValueError('guide_daily_limit')
            row = db.execute('SELECT payload FROM guide_templates WHERE guide=?', (key,)).fetchone()
            db.execute('INSERT OR IGNORE INTO guide_daily VALUES(?,?,?)', (day.isoformat(), owner, key))
        try:
            if row:
                restore(s, json.loads(row[0]))
            else:
                extract(s, 'import', dict(share=share, text=text, images=images))
                if not s['original']:
                    raise ValueError('readable_material_required')
                initialize_mine(s, lab.ai)
                payload = json.dumps(template(s), ensure_ascii=False)
                with lab.store.db() as db:
                    db.execute('INSERT OR REPLACE INTO guide_templates VALUES(?,?,?)',
                               (key, day.isoformat(), payload))
            AutoVerifier(lab.maps).run(s)
            state.update(s)
        except Exception:
            if key not in previous:
                with lab.store.db() as db:
                    db.execute('DELETE FROM guide_daily WHERE day=? AND owner=? AND guide=?',
                               (day.isoformat(), owner, key))
            raise
