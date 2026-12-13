"""Backbones per rail (``ladder_lines.rail_backbones``, ``KICAD_AI_BACKBONE_RAILS``): docs/specs/supply-backbone.md,
"Backbones per rail, as built"."""
from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path

from backend.schematic import ladder_fixture
from backend.schematic.ladder_lines import plan_rail_backbones, rail_backbones, roles_from_json
from backend.schematic.ladder_plan import Backbone, Hang, Plan, Row, plan_and_layout
from backend.schematic.orientation import Orientation
from tests.unit import test_ladder_layout as layout_tests

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ladder"
UP = Orientation(0, "")


def plan_of(sequence, hangs=()):
    """A plan with one chain row per group of ``sequence`` and ``hangs`` as (reference, wire)."""
    rows = tuple(Row(f"g{i}", "chain", None, tuple(group)) for i, group in enumerate(sequence))
    hung = tuple(Hang(ref, wire, f"{sequence[0][0]}.1", "below", UP, rank) for rank, (ref, wire) in enumerate(hangs))
    refs = [ref for group in sequence for ref in group] + [ref for ref, _wire in hangs]
    return Plan(rows=rows, hangs=hung, spans=(), columns=(), orientations={ref: UP for ref in refs}, pins={},
                sequence=tuple(tuple(group) for group in sequence))


def two_pin(ref):
    return layout_tests.horizontal(ref)


def backbone(*refs):
    pins = tuple((ref, "1") for ref in refs)
    return Backbone(pins, pins[0])


class RailBackboneTests(unittest.TestCase):
    def symbols(self, *refs):
        return [two_pin(ref) for ref in refs]

    def test_a_rail_the_line_runs_along_with_two_hung_parts_stays(self):
        plan = plan_of([("A", "B", "C")], [("C1", "r"), ("C2", "r")])
        kept = rail_backbones(plan, self.symbols("A", "B", "C", "C1", "C2"), {"r": backbone("B", "C", "C1", "C2")})
        self.assertEqual(set(kept), {"r"})

    def test_one_hung_part_is_not_enough(self):
        plan = plan_of([("A", "B", "C")], [("C1", "r")])
        self.assertEqual(rail_backbones(plan, self.symbols("A", "B", "C", "C1"), {"r": backbone("B", "C", "C1")}), {})

    def test_a_rail_that_only_ends_the_line_is_left_out(self):
        # one line part on the rail (an output with its capacitors), however many parts hang on it
        plan = plan_of([("A", "B")], [("C1", "r"), ("C2", "r"), ("C3", "r")])
        found = {"r": backbone("B", "C1", "C2", "C3")}
        self.assertEqual(rail_backbones(plan, self.symbols("A", "B", "C1", "C2", "C3"), found), {})

    def test_two_line_parts_that_are_not_neighbours_are_no_run(self):
        plan = plan_of([("A", "B", "C")], [("C1", "r"), ("C2", "r")])
        found = {"r": backbone("A", "C", "C1", "C2")}
        self.assertEqual(rail_backbones(plan, self.symbols("A", "B", "C", "C1", "C2"), found), {})

    def test_parts_of_different_groups_are_no_run(self):
        plan = plan_of([("A", "B"), ("C",)], [("C1", "r"), ("C2", "r")])
        found = {"r": backbone("B", "C", "C1", "C2")}
        self.assertEqual(rail_backbones(plan, self.symbols("A", "B", "C", "C1", "C2"), found), {})

    def test_only_two_pin_parts_hung_on_this_wire_count(self):
        # a one-pin tap and a part hung on another wire do not count
        tap = layout_tests.part("TP1", {"1": layout_tests.PinGeometry((0.0, 0.0), layout_tests.LEFT)},
                                (-1.27, -1.27, 1.27, 1.27))
        plan = plan_of([("A", "B")], [("C1", "r"), ("TP1", "r"), ("C2", "other")])
        found = {"r": backbone("A", "B", "C1", "TP1", "C2")}
        self.assertEqual(rail_backbones(plan, [*self.symbols("A", "B", "C1", "C2"), tap], found), {})

    def test_an_output_with_one_part_hung_from_its_pin_stays(self):
        plan = plan_of([("A", "B")], [("C1", "r")])          # C1 hangs on r from A.1 (``plan_of``'s host)
        self.assertEqual(set(rail_backbones(plan, self.symbols("A", "B", "C1"), {"r": backbone("A", "C1")})), {"r"})

    def test_an_output_with_a_one_pin_tap_or_a_third_pin_is_left_out(self):
        tap = layout_tests.part("TP1", {"1": layout_tests.PinGeometry((0.0, 0.0), layout_tests.LEFT)},
                                (-1.27, -1.27, 1.27, 1.27))
        plan = plan_of([("A", "B")], [("TP1", "r")])
        self.assertEqual(rail_backbones(plan, [*self.symbols("A", "B"), tap], {"r": backbone("A", "TP1")}), {})
        plan = plan_of([("A", "B")], [("C1", "r"), ("C2", "s")])
        found = {"r": backbone("A", "C1", "C2")}
        self.assertEqual(rail_backbones(plan, self.symbols("A", "B", "C1", "C2"), found), {})

    def test_a_two_pin_rail_between_line_neighbours_stays(self):
        plan = plan_of([("A", "B", "C")])
        self.assertEqual(set(rail_backbones(plan, self.symbols("A", "B", "C"), {"r": backbone("A", "B")})), {"r"})
        self.assertEqual(rail_backbones(plan, self.symbols("A", "B", "C"), {"r": backbone("A", "C")}), {})

    def test_nothing_in_nothing_out(self):
        self.assertEqual(rail_backbones(plan_of([("A",)]), self.symbols("A"), {}), {})


class FixtureTests(unittest.TestCase):
    """The fixtures' plans hold every backbone of ``supply_backbones`` (the unfiltered switch)."""

    def test_of_the_five_backbone_sheets_only_one_rail_stays(self):
        # bms_supply's fixture plan predates rule 2 (``hang_returns``): R28 still lies on the row after L2, so the line
        # runs along +3V3 there.  On the sheet rule 2 stands R28 upright under the wire, L2 alone is on +3V3 and the
        # rail is left out (docs/specs/supply-backbone.md, "Backbones per rail, as built", the table).
        expected = {"piaa_power": {"+5V", "+3V3", "+24V"}, "bms_supply": {"+3V3"}}
        for name in ("bms_supply", "piaa_power", "pmod_hv", "tally_power", "uno_r4_power"):
            fixture = ladder_fixture.load_fixture(FIXTURES / f"{name}.json")
            with self.subTest(name):
                self.assertTrue(fixture.plan.backbones)
                kept = rail_backbones(fixture.plan, fixture.symbols, fixture.plan.backbones)
                self.assertEqual(set(kept), expected.get(name, set()))

    def unwired(self, fixture):
        """The fixture's nets as the planner gets them: its backbones are power nets again."""
        return [replace(net, style="power") if net.net in fixture.plan.backbones else net for net in fixture.nets]

    def test_a_sheet_left_with_no_backbone_gets_the_plan_of_the_switch_off(self):
        for name in ("bms_supply", "tally_power", "uno_r4_power", "buck"):
            fixture = ladder_fixture.load_fixture(FIXTURES / f"{name}.json")
            roles, nets = roles_from_json(fixture.roles), self.unwired(fixture)
            with self.subTest(name):
                off, off_placed = plan_and_layout(fixture.symbols, nets, roles, partial=True)
                rails, rails_placed = plan_rail_backbones(fixture.symbols, nets, roles, partial=True)
                self.assertEqual(rails.dumps(), off.dumps())
                self.assertEqual(rails_placed, off_placed)

    def test_a_kept_rail_is_planned_as_the_unfiltered_switch_plans_it(self):
        fixture = ladder_fixture.load_fixture(FIXTURES / "piaa_power.json")
        roles, nets = roles_from_json(fixture.roles), self.unwired(fixture)
        rails, _ = plan_rail_backbones(fixture.symbols, nets, roles, partial=True)
        self.assertEqual(set(rails.backbones), {"+5V", "+3V3", "+24V"})
        hung = {h.reference: h.wire for h in rails.hangs}
        self.assertEqual([hung.get(ref) for ref in ("D16", "R32", "C16", "D17")], ["+5V"] * 4)


if __name__ == "__main__":
    unittest.main()
