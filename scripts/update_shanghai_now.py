"""Run TraceMate's Shanghai Now discovery, evidence review and publication jobs."""

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.shanghai_now.events import SHANGHAI, utcnow
from src.account_store import Database
from src.shanghai_now import ShanghaiNow, availability
from src.shanghai_now_jobs import UpdateJobs


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path,
                        default=Path(os.environ.get("TRACEMATE_DB_PATH") or ROOT / "data/private/tracemate.sqlite3"))
    parser.add_argument("--empty", action="store_true", help="Disable launch seed in a separate database")
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("tick", "weekly", "daily", "status", "resume", "bootstrap"):
        sub.add_parser(action)
    sub.add_parser("list")
    sub.add_parser("discover")
    review = sub.add_parser("review")
    review.add_argument("walk", nargs="?")
    sub.add_parser("publish").add_argument("walk", nargs="?")
    for action in ("pause", "cancel", "archive"):
        sub.add_parser(action).add_argument("walk")
    imported = sub.add_parser("import")
    imported.add_argument("file", type=Path)
    args = parser.parse_args(argv)
    today = utcnow().astimezone(SHANGHAI).date()
    if args.empty and args.db.exists():
        parser.error("--empty requires a new database")
    args.db.parent.mkdir(parents=True, exist_ok=True)
    database = Database(args.db)
    try:
        catalogue = ShanghaiNow(database, seed=None) if args.empty or args.action in ('status', 'resume') else ShanghaiNow(database)
        jobs = UpdateJobs(catalogue)
        if args.action in ("tick", "weekly", "daily", "bootstrap", "resume", "status"):
            from src.shanghai_now_schedule import Schedule
            schedule = Schedule(catalogue, os.getenv("SHANGHAI_NOW_AUTO_PUBLISH") == "true")
            result = schedule.info() if args.action == "status" else schedule.tick(args.action)
        elif args.action == "list":
            result = [{"id": row["id"], "state": row["state"], "version": row["version"],
                       "availability": availability(row["payload"], row["state"], catalogue.clock())[0]["status"]}
                      for row in catalogue.rows(public=False)]
        elif args.action == "discover":
            result = jobs.discover(today)
        elif args.action == "review":
            result = jobs.review(today, args.walk)
        elif args.action == "import":
            bundles = json.loads(args.file.read_text(encoding="utf-8"))["walks"]
            result = {bundle["id"]: catalogue.save(bundle, state="draft", new_only=True) for bundle in bundles}
        elif args.action == "publish" and args.walk is None:
            result = {"published": jobs.publish_ranked()}
        else:
            state = {"publish": "published", "pause": "paused", "cancel": "cancelled", "archive": "archived"}[args.action]
            result = {"id": args.walk, "state": state, "version": jobs.change_state(args.walk, state)}
    except (KeyError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    finally:
        database.conn.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
