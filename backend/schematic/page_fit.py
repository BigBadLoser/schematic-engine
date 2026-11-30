"""Put a finished drawing inside the page: shift it rigidly, and take a larger paper when it does not fit.

The drawing is placed in the solver's frame and translated to a fixed margin after the parts are placed, but the power
symbols, net names and block captions are added after that and reach past the parts, so the sheet's real extent is only
known at the end. This module measures it (every symbol, pin, wire, junction, label and free text, as
``kicad_geometry.measured_scene_from_kicad`` and ``text_box`` see them) and moves the whole drawing, on the 1.27 mm grid,
to the middle of the area the frame leaves free and clear of the title block. Nothing moves relative to anything else, so
wire lengths, corners and crossings are unchanged. If the drawing is too large for the paper, the next larger standard
paper (A4, A3, A2, A1, A0) is taken; a sheet is never left on a larger paper than it needs. No rule here knows a circuit, a part or a net.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from .kicad_geometry import _TOKEN, _children, _justify, _one, _size, measured_scene_from_kicad, parse_kicad_sexpr, text_box
from .presentation_geometry import Bounds

GRID_MM = 1.27
PAPER_LADDER = ("A4", "A3", "A2", "A1", "A0")
PAPER_MM = {"A4": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0), "A1": (841.0, 594.0), "A0": (1189.0, 841.0)}
FRAME_MM = 10.0                       # KiCad's drawing-sheet margin: the frame is this far inside the paper edge
CLEAR_MM = 5.08                       # kept free between the drawing and the frame, and between it and the title block
TITLE_BLOCK_MM = (110.0, 32.0)        # the default drawing sheet's title block, in the bottom right corner of the frame

_COORD_TAGS = frozenset({"at", "xy", "start", "end", "mid", "center"})
_NUMBER = re.compile(r"^-?\d+(\.\d+)?$")


@dataclass(frozen=True)
class PageFit:
    paper: str                        # the paper after the fit
    grown_from: str | None            # the paper before, when it changed
    shift: tuple[float, float]        # the translation applied (mm)
    extent: Bounds                    # the drawing's extent before the shift
    fits: bool                        # False when even the largest paper cannot hold it (nothing is moved then)

    def as_dict(self) -> dict[str, Any]:
        return {
            "paper": self.paper, "grown_from": self.grown_from, "shift_mm": [round(self.shift[0], 4), round(self.shift[1], 4)],
            "extent_mm": {k: round(v, 3) for k, v in self.extent.as_dict().items()}, "fits": self.fits,
        }


def paper_of(content: str) -> str | None:
    match = re.search(r'\(paper\s+"([^"]+)"', content)
    return match.group(1) if match else None


def drawing_extent(content: str) -> Bounds | None:
    """The box around everything drawn on the sheet, free texts (block captions) included."""
    scene, _ = measured_scene_from_kicad(None, source=content)
    boxes = [item.bounds for item in scene.items]
    doc = parse_kicad_sexpr(content)
    for text in _children(doc, "text"):
        at = _one(text, "at")
        if at is None or len(text) < 2 or not str(text[1]):
            continue
        angle = float(at[3]) if len(at) > 3 else 0.0
        boxes.append(text_box(
            float(at[1]), float(at[2]), str(text[1]), _size(text), angle - angle % 90, _justify(text), None,
        ))
    if not boxes:
        return None
    return Bounds(min(b.left for b in boxes), min(b.top for b in boxes), max(b.right for b in boxes), max(b.bottom for b in boxes))


def _regions(paper: str) -> tuple[Bounds, list[Bounds], Bounds]:
    """The whole free area, the areas that keep clear of the title block, and the title block (with its clearance)."""
    width, height = PAPER_MM[paper]
    edge = FRAME_MM + CLEAR_MM
    area = Bounds(edge, edge, width - edge, height - edge)
    block = Bounds(
        width - FRAME_MM - TITLE_BLOCK_MM[0] - CLEAR_MM, height - FRAME_MM - TITLE_BLOCK_MM[1] - CLEAR_MM,
        width - FRAME_MM, height - FRAME_MM,
    )
    above = Bounds(area.left, area.top, area.right, block.top)
    beside = Bounds(area.left, area.top, block.left, area.bottom)
    return area, [above, beside], block


def _snap_shift(low: float, high: float, size: float, lo_limit: float, hi_limit: float) -> float | None:
    """The shift, a whole number of grid steps, that puts [low, high] in the middle of [lo_limit, hi_limit] and inside it."""
    if size > hi_limit - lo_limit + 1e-9:
        return None
    wanted = (lo_limit + hi_limit) / 2 - (low + high) / 2
    shift = round(wanted / GRID_MM) * GRID_MM
    while low + shift < lo_limit - 1e-9:
        shift += GRID_MM
    while high + shift > hi_limit + 1e-9:
        shift -= GRID_MM
    if low + shift < lo_limit - 1e-9:
        return None
    return shift


def _place_on(paper: str, box: Bounds) -> tuple[float, float] | None:
    """Where on ``paper`` the box goes: the middle of the free area, or, if that meets the title block, the middle of
    the free area above it or beside it. None if it fits in none."""
    area, others, block = _regions(paper)
    for region in (area, *others):
        dx = _snap_shift(box.left, box.right, box.right - box.left, region.left, region.right)
        dy = _snap_shift(box.top, box.bottom, box.bottom - box.top, region.top, region.bottom)
        if dx is None or dy is None:
            continue
        moved = Bounds(box.left + dx, box.top + dy, box.right + dx, box.bottom + dy)
        if region is area and moved.overlaps(block):
            continue
        return dx, dy
    return None


def plan_fit(content: str) -> PageFit | None:
    """Where the drawing goes and on which paper; None when the paper is not one of the standard sizes or nothing is drawn."""
    current = paper_of(content)
    box = drawing_extent(content)
    if current not in PAPER_LADDER or box is None:
        return None
    # the smallest standard paper that holds it: a sheet that was grown for a drawing that stood off its edge goes back down
    for paper in PAPER_LADDER:
        shift = _place_on(paper, box)
        if shift is not None:
            return PageFit(paper, None if paper == current else current, shift, box, True)
    return PageFit(current, None, (0.0, 0.0), box, False)


def _fmt(value: float) -> str:
    text = f"{round(value, 4):.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def shift_drawing(content: str, dx: float, dy: float) -> str:
    """Every position outside the library symbols (``at``, ``xy``, ``start``, ``end``, ``mid``, ``center``) moved by (dx, dy)."""
    if dx == 0 and dy == 0:
        return content
    tokens = [(m.start(), m.end(), m.group()) for m in _TOKEN.finditer(content)]
    out: list[str] = []
    last = 0
    depth = 0
    skip_depth: int | None = None
    index = 0
    while index < len(tokens):
        start, end, token = tokens[index]
        if token == "(":
            depth += 1
            if skip_depth is None and index + 1 < len(tokens) and tokens[index + 1][2] == "lib_symbols":
                skip_depth = depth
            elif (
                skip_depth is None and index + 3 < len(tokens) and tokens[index + 1][2] in _COORD_TAGS
                and _NUMBER.match(tokens[index + 2][2]) and _NUMBER.match(tokens[index + 3][2])
            ):
                x_start, x_end, x_text = tokens[index + 2]
                y_start, y_end, y_text = tokens[index + 3]
                out.append(content[last:x_start])
                out.append(_fmt(float(x_text) + dx))
                out.append(content[x_end:y_start])
                out.append(_fmt(float(y_text) + dy))
                last = y_end
                index += 4
                continue
        elif token == ")":
            if skip_depth == depth:
                skip_depth = None
            depth -= 1
        index += 1
    out.append(content[last:])
    return "".join(out)


def apply_fit(content: str) -> tuple[str, PageFit | None]:
    """``content`` with the paper grown if it must be and the drawing shifted into the free area."""
    plan = plan_fit(content)
    if plan is None or not plan.fits:
        return content, plan
    if plan.grown_from is not None:
        content = re.sub(r'(\(paper\s+)"[^"]+"', lambda m: f'{m.group(1)}"{plan.paper}"', content, count=1)
    return shift_drawing(content, *plan.shift), plan
