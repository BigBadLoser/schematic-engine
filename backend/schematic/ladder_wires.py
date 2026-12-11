"""Wire polish: the winning placement's wires solved again with every part held, a wire-shape freedom on.

Adding a freedom to the joint solve (``ladder_solve._HANG_TAP``) improves the sheet it was written for but moves unrelated
sheets, because every freedom changes what the fixed-budget search finds. Here the freedom is used only after the joint
solve has chosen its placement: the same model is built with every part pinned (``_solve(..., anchors=...)``), the freedom
on for that call only, and its wires replace the old ones only when the project's own price (``ladder_solve._seed_price``)
is strictly lower. A sheet the freedom does not help comes back as the very object it went in as.

Position and orientation. ``anchors`` pins a part's x and y in grid units. A part's orientation is not a variable of
the model: ``_solve`` takes it from ``plan.orientations`` (the grammar's decision, checked against every row, hang, span and
column), so the pinned model can only draw the parts as the plan says. ``polish`` also compares position and orientation of
every part in the answer with the given placement, so a result that moved or turned a part is never taken.

Switch: ``KICAD_AI_WIRE_POLISH`` (``enabled``); on by default, ``=0`` turns it off, and with it off nothing here runs.
"""
from __future__ import annotations

import math
import os
import time
from typing import Any

from . import ladder_solve

WIRE_POLISH_ENV = "KICAD_AI_WIRE_POLISH"
_MIN_GAIN = 1e-6                    # the new price must be lower than the old by more than this
_GRID_TOLERANCE = 1e-6              # mm: a part this far from a grid point is not on the grid


def enabled() -> bool:
    """Is the polish to run? On by default since 2026-12-02; ``KICAD_AI_WIRE_POLISH=0`` turns it off."""
    return os.environ.get(WIRE_POLISH_ENV, "").strip() != "0"


def anchors_of(placements) -> dict[str, tuple[int, int]] | None:
    """Each part's anchor in grid units, or None when one is not on the grid (it cannot be pinned exactly)."""
    grid = ladder_solve.GRID_MM
    found = {}
    for ref, place in placements.items():
        gx, gy = place.position[0] / grid, place.position[1] / grid
        if not (math.isfinite(gx) and math.isfinite(gy)):
            return None
        if abs(gx - round(gx)) * grid > _GRID_TOLERANCE or abs(gy - round(gy)) * grid > _GRID_TOLERANCE:
            return None
        found[ref] = (round(gx), round(gy))
    return found


def _same_parts(new, old) -> bool:
    return (set(new) == set(old) and all(tuple(new[r].position) == tuple(old[r].position) and new[r].orientation == old[r].orientation
                                         for r in old))


def _faults(plan, symbols, nets, placements):
    """(wires through a body, shorts, crossings) of the whole sheet as ``_seed_price`` counts it; None if unreadable."""
    from dataclasses import replace
    try:
        from . import ladder_check
        posed = [replace(s, position=placements[s.reference].position, orientation=placements[s.reference].orientation)
                 if s.reference in placements else s for s in symbols]
        others = [s.reference for s in symbols if s.reference not in placements and not s.reference.startswith("#")]
        posed = ladder_check.others_row(posed, others, nets=nets)
        c = ladder_check.counts("polish", posed, nets, {}, None, plan, placements.wires)
        return (c.through, c.short, c.crossings)
    except Exception:
        return None


def _resolve(plan, symbols, nets, anchors, gap_mm, pitch_mm, seed, power_pull, soft_joined):
    """One pinned solve with ``_HANG_TAP`` on for the call only; the module's value is restored whatever happens."""
    before = ladder_solve._HANG_TAP
    ladder_solve._HANG_TAP = True
    try:
        return ladder_solve._solve(plan, symbols, nets, gap_mm, pitch_mm, False, anchors=anchors, seed=seed,
                                   power_pull=power_pull, soft_joined=soft_joined, stats={})
    finally:
        ladder_solve._HANG_TAP = before


def polish(plan, symbols, nets, placements, *, gap_mm=2.54, pitch_mm=7.62, seed=None, power_pull=False, record=None):
    """``placements`` with its wires solved again, parts held and ``_HANG_TAP`` on, when that is strictly cheaper; else
    ``placements`` itself, the same object.

    ``seed`` is the winning seed (default: the one ``placements.stats`` names, else the solver's first). ``record``, a dict,
    is filled with what happened: ``accepted``, ``reason``, ``old_price``, ``new_price`` (None where there was none) and
    ``seconds``. The answer is taken only if every part has the same position and orientation, its price is lower by more
    than ``_MIN_GAIN``, and it has no more wires through a body, shorts or crossings than before."""
    started = time.perf_counter()
    info = {"accepted": False, "reason": "", "old_price": None, "new_price": None, "seconds": 0.0}

    def done(result, reason):
        info["reason"] = reason
        info["seconds"] = round(time.perf_counter() - started, 2)
        if record is not None:
            record.update(info)
        return result

    anchors = anchors_of(placements)
    if anchors is None or set(anchors) != set(plan.orientations):
        return done(placements, "parts are not on the grid or are not the plan's")
    if seed is None:
        seed = (getattr(placements, "stats", None) or {}).get("seed", ladder_solve._SEEDS[0])
    try:
        info["old_price"] = ladder_solve._seed_price(plan, symbols, nets, placements)
    except Exception as error:
        return done(placements, f"old price failed: {error!r}"[:120])
    if info["old_price"] is None:
        return done(placements, "old placement has no price")
    # The joint solve may have priced a wire through a body it joins (``joined == "priced"``); a placement read back from the
    # cache does not say, so a pinned model that is infeasible without it is tried with it.
    soft_order = (getattr(placements, "joined", None) == "priced",)
    soft_order = soft_order + (not soft_order[0],)
    new = None
    for soft in soft_order:
        try:
            new = _resolve(plan, symbols, nets, anchors, gap_mm, pitch_mm, seed, power_pull, soft)
        except Exception as error:
            return done(placements, f"re-solve failed: {type(error).__name__}"[:120])
        if new is not None:
            break
    if new is None:
        return done(placements, "no placement with the parts held")
    if not _same_parts(new, placements):
        return done(placements, "a part moved or turned")
    try:
        info["new_price"] = ladder_solve._seed_price(plan, symbols, nets, new)
    except Exception as error:
        return done(placements, f"new price failed: {error!r}"[:120])
    if info["new_price"] is None or not info["new_price"] < info["old_price"] - _MIN_GAIN:
        return done(placements, "not cheaper")
    before, after = _faults(plan, symbols, nets, placements), _faults(plan, symbols, nets, new)
    if before is not None and after is not None and any(a > b for a, b in zip(after, before)):
        return done(placements, f"more faults {before} -> {after}")
    for name in ("solver", "status", "timing", "deterministic_time", "stats", "joined"):
        if hasattr(placements, name):
            setattr(new, name, getattr(placements, name))
    info["accepted"] = True
    new.polish = dict(info, seconds=round(time.perf_counter() - started, 2))
    return done(new, "cheaper")


def note(record: dict) -> str:
    """The record as a line for the placement note (``placement_note`` in the run's manifest)."""
    if record.get("old_price") is None:
        return f" [wire polish: skipped, {record.get('reason')}, {record.get('seconds')}s]"
    new = "-" if record.get("new_price") is None else f"{record['new_price']:.1f}"
    verdict = "accepted" if record.get("accepted") else f"rejected, {record.get('reason')}"
    return f" [wire polish: {verdict}, price {record['old_price']:.1f} -> {new}, {record.get('seconds')}s]"



# Text room beside backbone hangs, a post-solve repair (2026-12-11). Five attempts to give hung parts room for their text inside
# the joint solve (branch ``backbone-hang-spacing``) each fixed the sheet they were for and reshuffled unrelated ones. Here the
# rule is checked on the joint solve's answer, and ``_solve`` runs again only where a text has nowhere to go: every part pinned
# but that text's part (and, step by step, a few more), the rule hard for its pairs (``ladder_solve._REPAIR_RULE``, set for that
# call only). A sheet with nothing to repair comes back as the very object it went in as.
#
# The rule (the branch's): two parts hung above or below their wires (not on a stack's junction), at least one of them on a
# supply backbone (``Plan.backbones``), stand side by side apart by the gap plus the width of the left one's widest field plus
# the field placer's gap and margin (``field_placement.GAP_MM`` 1.05 + ``MARGIN_MM`` 1.0), or one above the other by the gap, a
# line of text and the same room. The parts need not share a wire.
#
# What triggers a repair. On the five backbone sheets the rule finds pairs short on four, but on three of them every text of
# those pairs still has a free place (the field placer writes it on the other side, or above or below). A pair is repaired only
# where one of its parts' text has no place at all among the field placer's candidates (``field_placement._candidates``' rings:
# beside, above, below; at the tight margin), clear of the bodies, the solver's wires and the room a power symbol takes at a pin
# of a power net. That part is the one to move; the pair's other part is moved only by a widening.
TEXT_ROOM_ENV = "KICAD_AI_TEXT_ROOM_REPAIR"
_TEXT_ROOM_MM = 2.05
_FIELD_HEIGHT_MM = 1.27             # KiCad's default field size: a line of reference or value text
_POWER_SYMBOL_MM = (5.08, 1.27)     # a power or ground symbol at a pin: its reach along the pin, its half-width across
_MOVE_WEIGHT = 25                   # a free part's move, per mm, in the solver's objective: as dear as a mm of wire
# The tries: the part whose text has no place, then at most three widenings (``record["widening"]`` names the one taken).
_WIDENINGS = ("text's part", "wire neighbours", "pair partners", "near parts")
_NEAR_REACH, _NEAR_RADIUS = 4, 2    # near parts: bodies within this many grid steps of a free one, each free to move this many


def text_room_enabled() -> bool:
    """Is the repair to run (on a sheet with backbones)? On unless ``KICAD_AI_TEXT_ROOM_REPAIR=0``."""
    return os.environ.get(TEXT_ROOM_ENV, "").strip() != "0"


def _beside(plan):
    """(reference, on a backbone, wire) of the parts hung above or below a wire that is not a stack's junction."""
    stacks = {c.pin[4:] for c in getattr(plan, "columns", ()) if str(getattr(c, "pin", "")).startswith("net:")}
    backbones = set(getattr(plan, "backbones", None) or ())
    return sorted((h.reference, h.wire in backbones, h.wire) for h in plan.hangs
                  if h.side in ("below", "above") and h.wire not in stacks)


def _room(text_widths, gap):
    """The rule's distances in the solver's units: side by side, per reference; one above the other."""
    scale = ladder_solve._SCALE

    def beside(ref):
        return gap + math.ceil(((text_widths or {}).get(ref, 0.0) + _TEXT_ROOM_MM) * scale)
    return beside, gap + math.ceil((_FIELD_HEIGHT_MM + _TEXT_ROOM_MM) * scale)


def _short(ra, rb, room_a, room_b, line):
    """How far (solver units) two body rectangles fall short of the rule in the cheapest of its four ways; 0 when it holds."""
    return max(0, min(ra[2] + room_a - rb[0], rb[2] + room_b - ra[0], ra[3] + line - rb[1], rb[3] + line - ra[1]))


def _pairs(plan):
    """The pairs the rule is for: hung parts beside their wires, at least one of the two on a backbone."""
    from itertools import combinations
    return [(a, b) for (a, a_on, _), (b, b_on, _) in combinations(_beside(plan), 2) if a_on or b_on]


def _shorts(plan, symbols, placements, text_widths, gap_mm):
    """{(a, b): solver units short} for every pair of ``_pairs`` that ``placements`` places short of the rule."""
    anchors = anchors_of(placements)
    if anchors is None:
        return {}
    grid, scale = ladder_solve._GRID, ladder_solve._SCALE
    gap = math.ceil(gap_mm * scale)
    beside, line = _room(text_widths, gap)
    by_ref = {s.reference: s for s in symbols}
    rects = {}
    for ref, (gx, gy) in anchors.items():
        if ref in by_ref and placements[ref].orientation in by_ref[ref].geometry:
            l, t, r, b = ladder_solve._body(by_ref[ref].geometry[placements[ref].orientation])
            rects[ref] = (gx * grid + l, gy * grid + t, gx * grid + r, gy * grid + b)
    found = {}
    for a, b in _pairs(plan):
        if a in rects and b in rects:
            short = _short(rects[a], rects[b], beside(a), beside(b), line)
            if short > 0:
                found[a, b] = short
    return found


def text_room_shortfalls(plan, symbols, placements, text_widths, *, gap_mm=2.54):
    """[(a, b, mm short)] for every pair of ``_pairs`` that ``placements`` places short of the text room, sorted."""
    scale = ladder_solve._SCALE
    return [(a, b, round(short / scale, 3)) for (a, b), short in sorted(_shorts(plan, symbols, placements, text_widths, gap_mm).items())]


def _text_places(symbols, nets, placements, ref, width):
    """How many of the field placer's candidate places for a text ``width`` mm wide beside ``ref`` are clear (at the tight
    margin) of every other placed body, the solver's wires and the room of a power symbol at a pin of a power net."""
    from . import field_placement as fields
    by_ref = {s.reference: s for s in symbols}
    boxes, segments = [], []
    for other, place in placements.items():
        if other == ref or other not in by_ref:
            continue
        body = getattr(by_ref[other].geometry[place.orientation], "body", None)
        if body:
            x, y = place.position
            boxes.append((x + body[0], y + body[1], x + body[2], y + body[3]))
    reach, half = _POWER_SYMBOL_MM
    for net in nets:
        if getattr(net, "style", "") != "power":
            continue
        for owner, number in net.pins:
            if owner not in placements or owner not in by_ref:
                continue
            pin = by_ref[owner].geometry[placements[owner].orientation].pins.get(number)
            if pin is None:
                continue
            tx, ty = placements[owner].position[0] + pin.point[0], placements[owner].position[1] + pin.point[1]
            ex, ey = tx + pin.normal[0] * reach, ty + pin.normal[1] * reach
            boxes.append((min(tx, ex) - half, min(ty, ey) - half, max(tx, ex) + half, max(ty, ey) + half))
    for routes in (getattr(placements, "wires", None) or {}).values():
        for route in routes:
            for (ax, ay), (bx, by) in zip(route.points, route.points[1:]):
                boxes.append((min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)))
    geometry = by_ref[ref].geometry[placements[ref].orientation]
    x, y = placements[ref].position
    left, top, right, bottom = x + geometry.box[0], y + geometry.box[1], x + geometry.box[2], y + geometry.box[3]
    cx, cy, h, m = (left + right) / 2, (top + bottom) / 2, _FIELD_HEIGHT_MM, fields.MARGIN_TIGHT_MM
    centres = []
    for gap in (fields.GAP_MM, fields.OUTER_GAP_MM):
        for dy in (-1.5 * h, -0.75 * h, 0.0, 0.75 * h, 1.5 * h):
            centres += [(right + gap + width / 2, cy + dy), (left - gap - width / 2, cy + dy)]
        for dx in (0.0, -(width / 2 + 1.0), width / 2 + 1.0):
            centres += [(cx + dx, top - gap - h / 2), (cx + dx, bottom + gap + h / 2)]
    free = 0
    for mx, my in centres:
        t = (mx - width / 2 - m, my - h / 2 - m, mx + width / 2 + m, my + h / 2 + m)
        # a segment's box has no area: it hits when it reaches into the text's box (``field_placement._segment_hits``)
        if not any(b[2] > t[0] and b[0] < t[2] and b[3] > t[1] and b[1] < t[3] for b in boxes):
            free += 1
    return free


def text_room_targets(plan, symbols, nets, placements, text_widths, *, gap_mm=2.54):
    """(the parts whose text has no place and that are in a pair short of the rule, those pairs), both sorted."""
    shorts = _shorts(plan, symbols, placements, text_widths, gap_mm)
    parts = sorted({r for pair in shorts for r in pair})
    stuck = [r for r in parts if _text_places(symbols, nets, placements, r, (text_widths or {}).get(r, 0.0)) == 0]
    return stuck, sorted(pair for pair in shorts if set(pair) & set(stuck))


def _rule(plan, text_widths, free, moves, targets, allowed):
    """``ladder_solve._REPAIR_RULE`` for one pinned call: the rule hard for the ``targets`` pairs; every other pair with a free
    part no shorter than ``allowed`` (its shortfall before, solver units; 0 for a pair that kept the rule); each free part's
    move from ``moves`` (its anchor) priced at ``_MOVE_WEIGHT``."""
    targets = set(targets)

    def add(pieces):
        model, rect, x, gap, grid = (pieces[k] for k in ("model", "rect", "x", "gap", "grid"))
        beside, line = _room(text_widths, gap)
        for a, b in _pairs(plan):
            if a not in x or b not in x or (a not in free and b not in free):
                continue
            slack = 0 if (a, b) in targets else allowed.get((a, b), 0)
            ra, rb = rect(a), rect(b)
            ways = []
            for condition in (ra[2] + beside(a) - slack <= rb[0], rb[2] + beside(b) - slack <= ra[0],
                              ra[3] + line - slack <= rb[1], rb[3] + line - slack <= ra[1]):
                way = model.NewBoolVar(f"text room:{a}:{b}")
                model.Add(condition).OnlyEnforceIf(way)
                ways.append(way)
            model.AddBoolOr(ways)
        for ref in sorted(free):
            if ref not in x or ref not in moves:
                continue
            for axis, value in zip((x, pieces["y"]), moves[ref]):
                moved = model.NewIntVar(0, 1 << 20, f"text room move:{ref}")
                model.AddAbsEquality(moved, axis[ref] - value)
                pieces["costs"].append(_MOVE_WEIGHT * grid * moved)
    return add


def _repair_solve(plan, symbols, nets, anchors, around, rule, gap_mm, pitch_mm, seed, power_pull, soft_joined):
    """One pinned solve with ``_REPAIR_RULE`` set for the call only; the module's value is restored whatever happens."""
    before = ladder_solve._REPAIR_RULE
    ladder_solve._REPAIR_RULE = rule
    try:
        return ladder_solve._solve(plan, symbols, nets, gap_mm, pitch_mm, False, anchors=anchors, around=around, seed=seed,
                                   power_pull=power_pull, soft_joined=soft_joined, stats={})
    finally:
        ladder_solve._REPAIR_RULE = before


def _near(rects, free, reach):
    """Parts not in ``free`` whose body lies within ``reach`` grid steps of a free part's body."""
    pad = reach * ladder_solve._GRID
    found = set()
    for ref, r in rects.items():
        if ref not in free and any(f in rects and r[0] <= rects[f][2] + pad and rects[f][0] <= r[2] + pad and
                                   r[1] <= rects[f][3] + pad and rects[f][1] <= r[3] + pad for f in free):
            found.add(ref)
    return found


def _tries(plan, stuck, targets, rects):
    """(name, free parts, near parts) for the first try and each widening."""
    wires = {ref: wire for ref, _on, wire in _beside(plan)}

    def neighbours(parts):
        on = {wires[r] for r in parts if r in wires}
        return set(parts) | {h.reference for h in plan.hangs if h.wire in on and h.reference in rects}
    first = set(stuck)
    second = neighbours(first)
    third = neighbours(second | {r for pair in targets for r in pair})
    return [(_WIDENINGS[0], first, set()), (_WIDENINGS[1], second, set()), (_WIDENINGS[2], third, set()),
            (_WIDENINGS[3], third, _near(rects, third, _NEAR_REACH))]


def repair_text_room(plan, symbols, nets, placements, text_widths, *, gap_mm=2.54, pitch_mm=7.62, seed=None,
                     power_pull=False, record=None):
    """``placements`` with the part whose text has no place moved clear (the rest pinned), when that clears its pairs'
    shortfall, leaves no pair shorter and every checked text a place, and adds no wire through a body, short or crossing;
    else ``placements`` itself, the same object.

    ``record``, a dict, gets ``accepted``, ``reason``, ``stuck`` (the parts whose text had no place), ``pairs`` (their short
    pairs, mm), ``widening`` (the name of the try taken), ``tries``, ``moved``, ``old_price``, ``new_price`` and ``seconds``."""
    started = time.perf_counter()
    info = {"accepted": False, "reason": "", "stuck": [], "pairs": [], "widening": None, "moved": [], "tries": [],
            "old_price": None, "new_price": None, "seconds": 0.0}

    def done(result, reason):
        info["reason"] = reason
        info["seconds"] = round(time.perf_counter() - started, 2)
        if record is not None:
            record.update(info)
        return result

    if not getattr(plan, "backbones", None):
        return done(placements, "no backbone")
    stuck, targets = text_room_targets(plan, symbols, nets, placements, text_widths, gap_mm=gap_mm)
    if not targets:
        return done(placements, "no text without a place")
    before_shorts = _shorts(plan, symbols, placements, text_widths, gap_mm)
    info["stuck"] = stuck
    info["pairs"] = [(a, b, round(before_shorts[a, b] / ladder_solve._SCALE, 3)) for a, b in targets]
    anchors = anchors_of(placements)
    if anchors is None or set(anchors) != set(plan.orientations):
        return done(placements, "parts are not on the grid or are not the plan's")
    if seed is None:
        seed = (getattr(placements, "stats", None) or {}).get("seed", ladder_solve._SEEDS[0])
    try:
        info["old_price"] = ladder_solve._seed_price(plan, symbols, nets, placements)
    except Exception:
        info["old_price"] = None
    before = _faults(plan, symbols, nets, placements)
    by_ref = {s.reference: s for s in symbols}
    grid = ladder_solve._GRID
    rects = {}
    for ref, (gx, gy) in anchors.items():
        if ref in by_ref and plan.orientations.get(ref) in by_ref[ref].geometry:
            l, t, r, b = ladder_solve._body(by_ref[ref].geometry[plan.orientations[ref]])
            rects[ref] = (gx * grid + l, gy * grid + t, gx * grid + r, gy * grid + b)
    had_place = {r for r, _on, _w in _beside(plan) if r in placements and r not in stuck and
                 _text_places(symbols, nets, placements, r, (text_widths or {}).get(r, 0.0)) > 0}
    soft_order = (getattr(placements, "joined", None) == "priced",)
    soft_order = soft_order + (not soft_order[0],)
    seen = []
    for name, free, near in _tries(plan, stuck, targets, rects):
        if (free, near) in seen:
            info["tries"].append(f"{name}: same as before")
            continue
        seen.append((free, near))
        pinned = {r: v for r, v in anchors.items() if r not in free and r not in near}
        around = ({r: anchors[r] for r in sorted(near)}, _NEAR_RADIUS) if near else None
        rule = _rule(plan, text_widths, free | near, anchors, targets, before_shorts)
        new, why = None, "no placement"
        for soft in soft_order:
            try:
                new = _repair_solve(plan, symbols, nets, pinned, around, rule, gap_mm, pitch_mm, seed, power_pull, soft)
            except Exception as error:
                new, why = None, f"re-solve failed: {type(error).__name__}"
            if new is not None:
                break
        if new is not None:
            why = _verdict(plan, symbols, nets, placements, new, text_widths, gap_mm, before, targets, before_shorts,
                           stuck, had_place)
        info["tries"].append(f"{name}: {why}")
        if why == "ok":
            for attr in ("solver", "status", "timing", "deterministic_time", "stats", "joined"):
                if hasattr(placements, attr):
                    setattr(new, attr, getattr(placements, attr))
            info["accepted"], info["widening"] = True, name
            info["moved"] = sorted(r for r in placements if tuple(new[r].position) != tuple(placements[r].position))
            try:
                info["new_price"] = ladder_solve._seed_price(plan, symbols, nets, new)
            except Exception:
                info["new_price"] = None
            new.text_room = dict(info)
            return done(new, "text room made")
    return done(placements, "no try made the room")


def _verdict(plan, symbols, nets, old, new, text_widths, gap_mm, before, targets, before_shorts, stuck, had_place):
    """"ok" when ``new`` keeps every orientation, clears the target pairs, leaves no pair shorter than before, gives every
    stuck text a place and takes none from a text that had one, and has no more wires through a body, shorts or crossings
    than ``old`` (``before``, its counts); else why not."""
    if set(new) != set(old) or any(new[r].orientation != old[r].orientation for r in old):
        return "a part turned"
    after = _shorts(plan, symbols, new, text_widths, gap_mm)
    left = [pair for pair in targets if pair in after]
    if left:
        return f"still short {left}"
    worse = [pair for pair, short in after.items() if short > before_shorts.get(pair, 0)]
    if worse:
        return f"shorter {worse}"
    widths = text_widths or {}
    lost = [r for r in sorted(set(stuck) | set(had_place)) if _text_places(symbols, nets, new, r, widths.get(r, 0.0)) == 0]
    if lost:
        return f"no text place for {lost}"
    after_faults = _faults(plan, symbols, nets, new)
    if before is None or after_faults is None:
        return "faults unreadable"
    if any(a > b for a, b in zip(after_faults, before)):
        return f"more faults {before} -> {after_faults}"
    return "ok"


def text_room_note(record: dict) -> str:
    """The record as a line for the placement note; empty where there was nothing to repair."""
    if not record.get("pairs"):
        return ""
    pairs = ", ".join(f"{a}/{b} {mm}mm" for a, b, mm in record["pairs"])
    head = f" [text room: {','.join(record.get('stuck', []))} has no place; {pairs}"
    if record.get("accepted"):
        price = ""
        if record.get("old_price") is not None and record.get("new_price") is not None:
            price = f", price {record['old_price']:.1f} -> {record['new_price']:.1f}"
        return f"{head}; accepted at '{record['widening']}', moved {','.join(record['moved'])}{price}, {record.get('seconds')}s]"
    return f"{head}; rejected ({'; '.join(record.get('tries', []))}), {record.get('seconds')}s]"
