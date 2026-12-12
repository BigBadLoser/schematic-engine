"""Rule 3 of docs/specs/flat-main-row.md (step 4): an edge group stands at the end of the main line, side by side with it
(``Plan.lines``, ``KICAD_AI_FLAT_LINE``, on unless ``0``).

Golden files (``tests/fixtures/flat_lines``), recorded with main's code before lines existed, with its default switches:
``default_plans.json``, every fixture's plan in the four variants of ``test_flat_rows``; ``default_models.json``, a digest of
the first CP-SAT model the solver builds from the two power-rail variants (the plan a real build has).  With the switch
off every plan and every model must be the same, and with it on every fixture that has no edge group too.
"""
from __future__ import annotations

import hashlib
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from backend.schematic import ladder_fixture, ladder_solve
from backend.schematic.ladder_lines import FLAT_LINE_ENV, edge_joins, line_end, line_report, roles_from_json
from backend.schematic.ladder_plan import Line, Plan, plan_and_layout, wired_nets
from backend.schematic.ladder_roles import Roles
from backend.schematic.orientation import Orientation
from backend.schematic.placement_refinement import Connection, OrientedGeometry, PinGeometry, PlacedSymbol

from test_flat_rows import FIXTURES, variants

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "tests" / "fixtures" / "flat_lines"
LINE_SHEETS = {"tally_timecode", "pmod_hv"}       # the fixtures rule 3 fires on
LEFT, RIGHT, UP, DOWN = (-1.0, 0.0), (1.0, 0.0), (0.0, -1.0), (0.0, 1.0)
FLAT, MIRRORED = Orientation(0), Orientation(0, "y")


class _Stop(Exception):
    pass


def first_model(plan, symbols, nets) -> dict:
    """The size and a digest of the first model ``_solve`` hands CP-SAT (the solve itself is not run)."""
    seen = {}
    real = ladder_solve.cp_model.CpSolver

    class Capture(real):
        def Solve(self, model, *args, **kwargs):
            proto = model.Proto()
            seen.update(variables=len(proto.variables), constraints=len(proto.constraints),
                        objective_terms=len(proto.objective.vars),
                        digest=hashlib.sha256(proto.SerializeToString(deterministic=True)).hexdigest())
            raise _Stop

    with mock.patch.object(ladder_solve.cp_model, "CpSolver", Capture):
        try:
            ladder_solve._solve(plan, symbols, nets, 2.54, 7.62, diagnose=False, seed=7)
        except _Stop:
            pass
    return seen


def plans_and_models(stems=None, models=True) -> tuple[dict, dict]:
    plans, found = {}, {}
    for path in sorted(FIXTURES.glob("*.json")):
        if stems is not None and path.stem not in stems:
            continue
        fixture = ladder_fixture.load_fixture(path)
        roles = roles_from_json(fixture.roles)
        for key, (nets, backbones) in variants(fixture, roles).items():
            plan, _ = plan_and_layout(fixture.symbols, nets, roles, text_widths=fixture.text_widths, gap_mm=fixture.gap_mm,
                                      slot_pitch_mm=fixture.slot_pitch_mm, partial=True, backbones=backbones)
            plans[f"{path.stem}/{key}"] = plan.to_json()
            if models and key.startswith("power_rails"):
                found[f"{path.stem}/{key}"] = first_model(plan, fixture.symbols, wired_nets(plan, nets))
    return plans, found


def _switch(value):
    environment = {name: v for name, v in os.environ.items() if name != FLAT_LINE_ENV}
    environment["KICAD_AI_FLAT_SIBLINGS"] = "0"     # rule 4 has its own tests (test_flat_siblings); the goldens predate it
    if value is not None:
        environment[FLAT_LINE_ENV] = value
    return mock.patch.dict(os.environ, environment, clear=True)


class SwitchTests(unittest.TestCase):
    """The switch off ("0") changes no plan and no solver model; on, it changes only the sheets with an edge group."""

    golden_plans = json.loads((GOLDEN / "default_plans.json").read_text(encoding="utf-8"))
    golden_models = json.loads((GOLDEN / "default_models.json").read_text(encoding="utf-8"))

    def test_switch_off_plans_and_models_are_main_s(self):
        for value in ("0",):
            with _switch(value):
                plans, models = plans_and_models(models=True)
            for name in sorted(self.golden_plans):
                with self.subTest(switch=value, plan=name):
                    self.assertNotIn("lines", plans[name])
                    self.assertEqual(json.dumps(plans[name], sort_keys=True), json.dumps(self.golden_plans[name], sort_keys=True))
            for name in sorted(models):
                with self.subTest(switch=value, model=name):
                    self.assertEqual(models[name], self.golden_models[name])

    def test_switch_on_moves_only_the_sheets_with_an_edge_group(self):
        with _switch("1"):
            plans, _ = plans_and_models(models=False)
        for name in sorted(self.golden_plans):
            with self.subTest(plan=name):
                if name.split("/")[0] in LINE_SHEETS:
                    self.assertEqual(len(plans[name]["lines"]), 1)
                else:
                    self.assertEqual(json.dumps(plans[name], sort_keys=True), json.dumps(self.golden_plans[name], sort_keys=True))
        with _switch("1"):
            _, models = plans_and_models({"buck", "pmod_hv"})
        self.assertEqual(models["buck/power_rails"], self.golden_models["buck/power_rails"])
        self.assertNotEqual(models["pmod_hv/power_rails"], self.golden_models["pmod_hv/power_rails"])

    def test_a_plan_with_lines_reads_back_and_one_without_writes_no_key(self):
        with _switch("1"):
            plans, _ = plans_and_models({"pmod_hv"}, models=False)
        plan = Plan.from_json(plans["pmod_hv/plain"])
        self.assertEqual(plan.lines, (Line((("input_filter#0",), ("hv_output#0",)), ("input_filter#0", "hv_output#0"),
                                           (("B1", "C10", "C11", "C12", "C13", "J7", "L1"), ("J5",))),))
        self.assertEqual(Plan.from_json(plan.dumps()), plan)
        self.assertEqual(Plan.from_json(self.golden_plans["buck/plain"]).lines, ())


# ---------------------------------------------------------------------------------------------------------------------
# a toy: an input jack through a capacitor into an amplifier; a second jack, with its own series capacitor, is joined to
# the first only by a passthrough net between two fan-out pins (the timecode sheet's shape, with nothing else on it)


def jack(ref):
    """A connector: both pins point the same way (right as drawn, left mirrored)."""
    def geometry(side):
        pins = {"1": PinGeometry((2.54 * side, 0.0), (side, 0.0)), "2": PinGeometry((2.54 * side, 2.54), (side, 0.0))}
        box = (-5.08, -2.54, 2.54, 5.08) if side > 0 else (-2.54, -2.54, 5.08, 5.08)
        return OrientedGeometry(pins, box, box)
    return PlacedSymbol(ref, (64.0, 50.8), FLAT, {FLAT: geometry(1.0), MIRRORED: geometry(-1.0)})


def lying(ref):
    geometry = OrientedGeometry({"1": PinGeometry((-3.81, 0.0), LEFT), "2": PinGeometry((3.81, 0.0), RIGHT)},
                                (-3.81, -2.54, 3.81, 2.54), (-2.54, -1.27, 2.54, 1.27))
    return PlacedSymbol(ref, (64.0, 50.8), FLAT, {FLAT: geometry})


def passthrough():
    symbols = [jack("JA"), lying("C1"), lying("U1"), lying("C2"), jack("JB")]
    nets = [Connection("in", (("JA", "1"), ("C1", "1"))), Connection("x", (("C1", "2"), ("U1", "1"))),
            Connection("out", (("U1", "2"),)), Connection("pass", (("JA", "2"), ("JB", "2"))),
            Connection("tx", (("C2", "1"),)), Connection("o", (("C2", "2"), ("JB", "1")))]
    roles = Roles({}, (), {"a": ("JA", "C1"), "b": ("U1",), "o": ("C2", "JB")}, {}, {}, {}, (), ())
    return symbols, nets, roles


class EdgeGroupTests(unittest.TestCase):
    def test_the_second_jack_is_an_edge_group_at_the_right_end(self):
        found = edge_joins(*passthrough())
        self.assertEqual([(f.blocks, f.end, f.line_part, f.edge_part) for f in found], [(("o",), "right", "JA", "JB")])

    def test_a_group_joined_by_a_chain_net_is_the_line_not_an_edge(self):
        symbols, nets, roles = passthrough()
        nets = [net for net in nets if net.net not in ("out", "tx")] + [Connection("out", (("U1", "2"), ("C2", "1")))]
        self.assertEqual(edge_joins(symbols, nets, roles), [])
        self.assertEqual(line_report(symbols, nets, roles).fired(3), [])

    def test_the_fixtures_edge_groups(self):
        found = {}
        for path in sorted(FIXTURES.glob("*.json")):
            fixture = ladder_fixture.load_fixture(path)
            for item in edge_joins(fixture.symbols, fixture.nets, roles_from_json(fixture.roles)):
                found[path.stem] = (item.blocks, item.end, item.line_part, item.edge_part)
        self.assertEqual(found, {"pmod_hv": (("hv_output",), "right", "B1", "J5"),
                                 "tally_timecode": (("trrs_out",), "right", "J7", "J8")})

    def test_the_switch_puts_the_edge_group_beside_the_line_and_the_solver_keeps_it_there_level(self):
        symbols, nets, roles = passthrough()
        with _switch("0"):
            before, _ = plan_and_layout(symbols, nets, roles, text_widths={}, partial=True)
        with _switch("1"):
            plan, heuristic = plan_and_layout(symbols, nets, roles, text_widths={}, partial=True)
        self.assertEqual(before.lines, ())
        self.assertEqual(len(plan.lines), 1)
        line = plan.lines[0]
        self.assertEqual(line.parts, (("C1", "JA", "U1"), ("C2", "JB")))
        self.assertIsNone(next(row for row in plan.rows if row.name == line.groups[1][0]).above)
        # the heuristic places the joined group right of the line, its row level with the row of the part it joins
        right = max(heuristic[ref].position[0] for ref in line.parts[0])
        self.assertGreater(min(heuristic[ref].position[0] for ref in line.parts[1]), right)
        self.assertEqual(heuristic["JB"].position[1], heuristic["JA"].position[1])
        placed = ladder_solve.legalise(plan, symbols, nets, seeds=(7,))
        body = {ref: ladder_solve._body(next(s for s in symbols if s.reference == ref).geometry[plan.orientations[ref]])
                for ref in plan.orientations}
        left_edge = max(placed[ref].position[0] * 1000 + body[ref][2] for ref in line.parts[0])
        right_edge = min(placed[ref].position[0] * 1000 + body[ref][0] for ref in line.parts[1])
        self.assertGreaterEqual(right_edge - left_edge, 2 * 2540 - 1)
        self.assertEqual(ladder_solve._level_price(plan, symbols, {r: p.position for r, p in placed.items()}), 0.0)


class EndRuleTests(unittest.TestCase):
    """``line_end``: by the line's terminals, then by signal direction; never by which block the group touches."""

    @staticmethod
    def graph(sided, edges=()):
        one = jack("J")
        two = lying("R")
        by_ref = {f"{block}0": (one if block in sided else two) for block in ("a", "b", "e")}
        return SimpleNamespace(chains={block: (f"{block}0",) for block in ("a", "b", "e")}, by_ref=by_ref,
                               edges={a: {b for x, b in edges if x == a} for a in ("a", "b", "e")})

    def test_a_line_entering_from_a_connector_has_its_output_at_the_right(self):
        self.assertEqual(line_end(self.graph({"a", "e"}), ("a", "b"), ("e",)), "right")
        # (even when the group feeds the line: the line's input terminal is already its left end)
        self.assertEqual(line_end(self.graph({"a", "e"}, [("e", "b")]), ("a", "b"), ("e",)), "right")

    def test_a_line_ending_at_a_connector_has_the_edge_group_at_the_left(self):
        self.assertEqual(line_end(self.graph({"b", "e"}), ("a", "b"), ("e",)), "left")

    def test_otherwise_an_input_goes_left_and_anything_else_right(self):
        self.assertEqual(line_end(self.graph({"e"}, [("e", "a")]), ("a", "b"), ("e",)), "left")
        self.assertEqual(line_end(self.graph({"e"}, [("b", "e")]), ("a", "b"), ("e",)), "right")
        self.assertEqual(line_end(self.graph({"e"}), ("a", "b"), ("e",)), "right")


if __name__ == "__main__":
    unittest.main()
