"""Run the Shanghai Now research experiment without starting TraceMate Web."""

import argparse
from datetime import date
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.shanghai_now.events import SHANGHAI, reconcile, utcnow
from research.shanghai_now.experiment import Experiment, SCHEMA_VERSION
from research.shanghai_now.report import write_json, write_report


def read_json(path):
    with path.open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("probe", "collect", "generate", "run", "replay"))
    parser.add_argument("--date", type=date.fromisoformat, help="Shanghai date at the start of the 14-day window")
    parser.add_argument("--materials", type=Path, help="JSON file with public source URLs, optional excerpts and map hints")
    parser.add_argument("--input", type=Path, help="Evidence snapshot for generate or replay")
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args(argv)
    if (args.mode in ("generate", "replay")) != bool(args.input):
        parser.error("--input is required for generate and replay only")
    capture = read_json(args.input) if args.input else {}
    if capture and capture.get("schema_version") != SCHEMA_VERSION:
        parser.error("unsupported evidence schema version")
    local = utcnow().astimezone(SHANGHAI)
    base = args.date or (date.fromisoformat(capture["base"]) if capture else local.date())
    if capture and args.mode == "generate" and base.isoformat() != capture["base"]:
        parser.error("generate must use the collection window in the input snapshot")
    folder = args.output_dir or (ROOT / ".runtime" / "shanghai_now" / (local.strftime("%Y%m%d-%H%M%S-%f") + "-" + args.mode))
    folder.mkdir(parents=True, exist_ok=True)
    materials = read_json(args.materials) if args.materials else capture.get("materials")
    if args.mode == "generate" and args.materials:
        groups = {group["label"]: group for group in capture.get("materials", {}).get("groups", [])}
        for group in materials.get("groups", []):
            groups[group["label"]] = {**groups.get(group["label"], {}), **group}
        materials["groups"] = list(groups.values())
    snapshot_path = folder / "evidence.json"
    experiment = Experiment(base, materials=materials, capture=capture, replay=args.mode == "replay",
                            checkpoint=lambda data: write_json(snapshot_path, data))
    if args.mode in ("probe", "collect", "run"):
        experiment.probe()
        print("DeepSeek probe:", json.dumps(experiment.probes, ensure_ascii=False), flush=True)
    if args.mode in ("collect", "run"):
        experiment.collect()
        print("Collected sources:", len(experiment.sources), "event claims:", len(experiment.claims), flush=True)
    if args.mode == "generate" and args.materials:
        experiment.supplement()
    if args.mode in ("generate", "run", "replay"):
        report = experiment.generate()
    elif args.mode == "collect":
        events, rejected = reconcile(experiment.claims, experiment.sources, base, experiment.now)
        report = experiment.report(events, rejected, stage="collect")
    else:
        report = experiment.report()
    if args.mode != "replay":
        experiment.save_progress()
    write_report(folder, report)
    print("Report:", str(folder / "report.html"), flush=True)
    print("Qualified routes:", len(report["routes"]), "Bund:", report["target"]["bund_included"], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
