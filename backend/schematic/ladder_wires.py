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
