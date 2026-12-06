"""Names on wires and captions over blocks: which nets deserve a name, and where the name and the caption go.

Engineers write a net's name on its wire (the LM317 drawing writes ``rect``, ``adj``, ``out``) and put a caption over
each functional block. The engine drew neither. This module is pure: it knows no file and no tool, only intent and
millimetre geometry.
"""
from __future__ import annotations

import math
import re
from collections.abc import Sequence

from .intent import NetIntent, SchematicIntent
from .presentation_geometry import Bounds, label_text_bounds

GRID_MM = 1.27
SLIDE_MM = 2.54
CAPTION_GAP_MM = 2.54
CAPTION_MAX_LIFTS = 6
CAPTION_MAX_SHIFTS = 8
CAPTION_SEPARATION_MM = 5.08   # kept between two captions side by side: closer, and two titles on a rail read as one phrase
CAPTION_STACK_MM = 2.54        # and between two captions one above the other (a line of text and a half)
END_MARGIN_MM = 1.27
CLEARANCE_MM = 0.8        # kept between a written name or caption and anything else (was 0.2: texts touched)
ROOM_MM = 2.0             # among clear places on a wire the one with the most room wins, counting up to this much
TIGHT_CLEARANCE_MM = 0.4  # a net name is written with this when no stretch of its wire has the full clearance
_AUTO_NAME = re.compile(r"^(N_|Net-|unconnected)|^N\$")

Point = tuple[float, float]
Segment = tuple[Point, Point]


def is_auto_name(name: str) -> bool:
    return bool(_AUTO_NAME.match(name.strip()))


def nets_to_name(intent: SchematicIntent) -> list[NetIntent]:
    """Wire-drawn signal nets with a name a person chose that carry three or more pins or cross a block's edge."""
    edge = {name for block in intent.blocks for name in (*block.inputs, *block.outputs)}
    return [
        net for net in intent.all_nets
        if net.kind == "signal" and net.routing != "label" and not is_auto_name(net.name)
        and (len(net.endpoints) >= 3 or net.name in edge)
    ]


def _snap(value: float) -> float:
    return round(round(value / GRID_MM) * GRID_MM, 4)


def _label_box(point: Point, vertical: bool, width: float, height: float) -> Bounds:
    """The text of a label at ``point``: where the measured model puts it, joined with where KiCad runs it (from the anchor)."""
    model = label_text_bounds(point[0], point[1], width, height, vertical=vertical)
    if vertical:
        return Bounds(model.left, point[1] - width, model.right, model.bottom)
    return Bounds(model.left, model.top, point[0] + width, model.bottom)


def _segment_box(segment: Segment) -> Bounds:
    (ax, ay), (bx, by) = segment
    return Bounds(min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))


def _length(segment: Segment) -> float:
    (ax, ay), (bx, by) = segment
    return abs(ax - bx) + abs(ay - by)


def _clear(box: Bounds, obstacles: Sequence[Bounds], clearance: float = CLEARANCE_MM) -> bool:
    return not any(_hits(box, item, clearance) for item in obstacles)


def _gap(box: Bounds, obstacles: Sequence[Bounds]) -> float:
    """The distance from ``box`` to the nearest obstacle (0 when they touch or overlap; a wire is a box of no width)."""
    nearest = math.inf
    for item in obstacles:
        dx = max(item.left - box.right, box.left - item.right, 0.0)
        dy = max(item.top - box.bottom, box.top - item.bottom, 0.0)
        nearest = min(nearest, math.hypot(dx, dy))
    return nearest


def _hits(box: Bounds, item: Bounds, clearance: float = CLEARANCE_MM) -> bool:
    return (
        box.left < item.right + clearance and box.right > item.left - clearance
        and box.top < item.bottom + clearance and box.bottom > item.top - clearance
    ) or (
        # a wire is a line of no thickness: it hits a box it passes through
        (item.right - item.left < 1e-6 or item.bottom - item.top < 1e-6)
        and box.left <= item.right and box.right >= item.left and box.top <= item.bottom and box.bottom >= item.top
    )


def plan_wire_label(
    net_name: str,
    segments: Sequence[Segment],
    obstacles: Sequence[Bounds],
    text_width_mm: float,
    text_height_mm: float,
) -> tuple[Point, int] | None:
    """Where to write ``net_name`` on its wire, as (point, rotation), or None when no stretch of it is clear.

    The longest horizontal segment first (text reads along it), then the longest vertical. The label is tried at the
    segment's midpoint on the grid and at every 2.54 mm step from it, both ways; of the places whose text clears every
    obstacle and every other segment of the same net by ``CLEARANCE_MM``, the one with the most room wins (counted up
    to ``ROOM_MM``; the nearest to the middle on a tie). Only when no stretch of the wire has a place is the search
    repeated with ``TIGHT_CLEARANCE_MM`` (a name that is close to something beats a net with no name).
    """
    for clearance in (CLEARANCE_MM, TIGHT_CLEARANCE_MM):
        found = _plan_wire_label(segments, obstacles, text_width_mm, text_height_mm, clearance)
        if found is not None:
            return found
    return None


def _plan_wire_label(
    segments: Sequence[Segment],
    obstacles: Sequence[Bounds],
    text_width_mm: float,
    text_height_mm: float,
    clearance: float,
) -> tuple[Point, int] | None:
    usable = [s for s in segments if _length(s) >= 2 * END_MARGIN_MM + GRID_MM and (s[0][0] == s[1][0] or s[0][1] == s[1][1])]
    horizontal = sorted((s for s in usable if s[0][1] == s[1][1]), key=_length, reverse=True)
    vertical = sorted((s for s in usable if s[0][0] == s[1][0]), key=_length, reverse=True)
    for segment in (*horizontal, *vertical):
        is_vertical = segment[0][0] == segment[1][0]
        lo = min(segment[0][1], segment[1][1]) if is_vertical else min(segment[0][0], segment[1][0])
        hi = max(segment[0][1], segment[1][1]) if is_vertical else max(segment[0][0], segment[1][0])
        lo, hi = lo + END_MARGIN_MM, hi - END_MARGIN_MM
        middle = _snap((lo + hi) / 2)
        others = [_segment_box(s) for s in segments if s != segment]
        steps = int(math.ceil((hi - lo) / SLIDE_MM))
        offsets = [0.0]
        for step in range(1, steps + 1):
            offsets += [step * SLIDE_MM, -step * SLIDE_MM]
        best: tuple[float, Point] | None = None
        for offset in offsets:
            along = _snap(middle + offset)
            if not lo - 1e-6 <= along <= hi + 1e-6:
                continue
            point = (segment[0][0], along) if is_vertical else (along, segment[0][1])
            box = _label_box(point, is_vertical, text_width_mm, text_height_mm)
            if _clear(box, obstacles, clearance) and _clear(box, others, clearance):
                room = min(_gap(box, obstacles), _gap(box, others), ROOM_MM)
                if best is None or room > best[0] + 1e-6:      # the first of equal rooms is the nearest to the middle
                    best = (room, point)
        if best is not None:
            return best[1], 90 if is_vertical else 0
    return None


def plan_caption(
    block_bounds: Bounds,
    text: str,
    obstacles: Sequence[Bounds],
    text_width_mm: float,
    text_height_mm: float,
    captions: Sequence[Bounds] = (),
) -> Point | None:
    """The left-bottom point of a caption above a block, clear of every obstacle (wires included), or None.

    It starts centred over the block, 2.54 mm above it. When that is taken it slides sideways in 2.54 mm steps (the
    nearest to the centre first, both ways, while its middle stays over the block), and when no step on that line is clear it is lifted by 2.54 mm and tries
    again: at most six lifts, eight steps each way. The first clear place in that order is the nearest one to the
    block's centre.

    ``captions`` are the boxes of the captions already written. They are kept ``CAPTION_SEPARATION_MM`` away sideways and
    ``CAPTION_STACK_MM`` above or below (two titles close together read as one phrase, which happens where blocks
    interleave on a rail); only when no place keeps that distance is the search repeated with the ordinary clearance, so
    a caption is never lost to it.
    """
    for apart in ((CAPTION_SEPARATION_MM, CAPTION_STACK_MM), (CLEARANCE_MM, CLEARANCE_MM)):
        found = _plan_caption(block_bounds, obstacles, text_width_mm, text_height_mm, captions, apart)
        if found is not None or not captions:
            return found
    return None


def _plan_caption(
    block_bounds: Bounds,
    obstacles: Sequence[Bounds],
    text_width_mm: float,
    text_height_mm: float,
    captions: Sequence[Bounds],
    apart: tuple[float, float],
) -> Point | None:
    centre = _snap((block_bounds.left + block_bounds.right) / 2 - text_width_mm / 2)
    shifts = [0.0]
    for step in range(1, CAPTION_MAX_SHIFTS + 1):
        shifts += [step * SLIDE_MM, -step * SLIDE_MM]
    for lift in range(CAPTION_MAX_LIFTS + 1):
        y = _snap(block_bounds.top - CAPTION_GAP_MM - lift * SLIDE_MM)
        for shift in shifts:
            x = _snap(centre + shift)
            if not block_bounds.left <= x + text_width_mm / 2 <= block_bounds.right:
                continue          # a caption stays over its block
            box = Bounds(x, y - text_height_mm, x + text_width_mm, y)
            if _clear(box, obstacles) and not any(
                box.left < c.right + apart[0] and box.right > c.left - apart[0]
                and box.top < c.bottom + apart[1] and box.bottom > c.top - apart[1] for c in captions
            ):
                return x, y
    return None
