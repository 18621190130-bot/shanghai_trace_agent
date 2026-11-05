"""Create a consistent SQLite backup, locally or in the Render Shell."""
import argparse
from contextlib import closing
import os
import sqlite3
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=Path(os.environ.get(
        'TRACEMATE_DB_PATH') or Path(__file__).resolve().parents[1] / 'data/private/tracemate.sqlite3'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.db.is_file():
        parser.error('Source database does not exist.')
    if args.output.exists() or args.output.resolve() == args.db.resolve():
        parser.error('Choose a new output filename; existing files are never overwritten.')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(args.db.resolve().as_uri() + '?mode=ro', uri=True)) as source:
        with closing(sqlite3.connect(args.output)) as target:
            source.backup(target)
            if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise RuntimeError('Backup integrity check failed.')
    print(f'Backup created: {args.output}')


if __name__ == '__main__':
    main()
