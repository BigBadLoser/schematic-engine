"""Report where each built sheet's drawing lies on its page.

    python scripts/ci/page_extent.py [RUNS_DIR | file.kicad_sch ...]

With no argument it reads the newest build of every sheet under ``$SBX_WORK_DIR/runs``. Per sheet: the paper, the extent of
everything drawn (symbols, pins, wires, junctions, power symbols, fields, net names, block captions), the room left to the
frame (10 mm inside the paper) on each side, and whether it clears the title block. ``OUT`` marks a drawing that is not
inside the frame; ``TITLE`` one that meets the title block.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from backend.schematic.page_fit import FRAME_MM, PAPER_MM, TITLE_BLOCK_MM, drawing_extent, paper_of


def newest_builds(runs: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for run in sorted(runs.glob("*-check-*")):
        sheet = run.name.split("-check-", 1)[1]
        for built in run.glob("artifacts/*/mcu_smoke.kicad_sch"):
            found[sheet] = built
    return found


def report(name: str, path: Path) -> str:
    content = path.read_text(encoding="utf-8")
    paper = paper_of(content) or "?"
    box = drawing_extent(content)
    if box is None or paper not in PAPER_MM:
        return f"{name:28s} {paper:3s} (nothing drawn or unknown paper)"
    width, height = PAPER_MM[paper]
    left, top = box.left - FRAME_MM, box.top - FRAME_MM
    right, bottom = width - FRAME_MM - box.right, height - FRAME_MM - box.bottom
    flags = []
    if min(left, top, right, bottom) < 0:
        flags.append("OUT")
    if box.right > width - FRAME_MM - TITLE_BLOCK_MM[0] and box.bottom > height - FRAME_MM - TITLE_BLOCK_MM[1]:
        flags.append("TITLE")
    return (
        f"{name:28s} {paper:3s} x {box.left:7.2f}..{box.right:7.2f}  y {box.top:7.2f}..{box.bottom:7.2f}  "
        f"room to frame L{left:6.1f} T{top:6.1f} R{right:6.1f} B{bottom:6.1f}  {' '.join(flags)}"
    )


def main(argv: list[str]) -> int:
    work = Path(os.environ.get("SBX_WORK_DIR", "scripts/ci/sandbox/.work"))
    targets: dict[str, Path] = {}
    if not argv:
        targets = newest_builds(work / "runs")
    for arg in argv:
        path = Path(arg)
        if path.is_dir():
            targets.update(newest_builds(path))
        else:
            targets[path.parent.name or path.name] = path
    bad = 0
    for name, path in sorted(targets.items()):
        line = report(name, path)
        bad += "OUT" in line or "TITLE" in line
        print(line)
    print(f"{len(targets)} sheets, {bad} with a drawing off the page or on the title block")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
