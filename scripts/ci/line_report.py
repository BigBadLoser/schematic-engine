"""Print which rules of docs/specs/flat-main-row.md (one line) would fire on each ladder fixture.

    PYTHONPATH=. python scripts/ci/line_report.py [FIXTURE.json ...] [--table]

Read-only: it builds the block graph the planner already builds and changes no plan, placement or drawing.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.schematic import ladder_fixture                                   # noqa: E402
from backend.schematic.ladder_lines import format_report, line_report, roles_from_json   # noqa: E402


def report_for(path: Path):
    fixture = ladder_fixture.load_fixture(path)
    return line_report(fixture.symbols, fixture.nets, roles_from_json(fixture.roles))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixtures", nargs="*", type=Path)
    parser.add_argument("--table", action="store_true", help="only the per-sheet table of rules firing")
    args = parser.parse_args()
    paths = args.fixtures or sorted((ROOT / "tests/fixtures/ladder").glob("*.json"))
    rows = []
    for path in paths:
        report = report_for(path)
        name = json.loads(path.read_text(encoding="utf-8")).get("name", path.stem)
        rows.append((name, report))
        if not args.table:
            print(format_report(name, report))
    print("\n| sheet | rule 1 | rule 2 | rule 3 | rule 4 |\n|---|---|---|---|---|")
    for name, report in rows:
        cells = [", ".join(",".join(f.blocks) for f in report.fired(rule)) or "-" for rule in (1, 2, 3, 4)]
        print(f"| {name} | " + " | ".join(cells) + " |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
