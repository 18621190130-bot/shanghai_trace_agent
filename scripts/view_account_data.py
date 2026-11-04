"""Read-only local SQLite account viewer; hides session credentials and OTP digests."""
import argparse
import json
import sqlite3
from pathlib import Path

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--table',choices=['users','trips','favorites'],default='users')
    parser.add_argument('--db',type=Path,default=Path(__file__).resolve().parents[1]/'data/private/tracemate.sqlite3')
    parser.add_argument('--limit',type=int,default=30)
    args=parser.parse_args()
    if not args.db.is_file():raise SystemExit('Database not created yet. Start web_server.py and open the site first.')
    statements={'users':'SELECT id,email,nickname,CASE WHEN avatar LIKE \'data:image/jpeg;base64,%\' THEN \'custom\' ELSE \'default\' END AS avatar,signature,current_trip,datetime(created,\'unixepoch\',\'localtime\') AS created_local FROM people ORDER BY created DESC LIMIT ?',
        'trips':"SELECT id,owner,curated_id,revision,json_extract(payload,'$.status') AS status,json_extract(payload,'$.created_at') AS created_at FROM trips ORDER BY updated DESC LIMIT ?",
        'favorites':'SELECT owner,kind,target,datetime(created,\'unixepoch\',\'localtime\') AS created_local FROM favorites ORDER BY created DESC LIMIT ?'}
    with sqlite3.connect(args.db.resolve().as_uri()+'?mode=ro',uri=True) as conn:
        conn.row_factory=sqlite3.Row
        for row in conn.execute(statements[args.table],(max(1,min(args.limit,200)),)):print(json.dumps(dict(row),ensure_ascii=False))

if __name__=='__main__':main()
