"""Owner question 5 of docs/specs/flat-main-row.md: a net whose wire would run back against a line is drawn with a label
at each pin, not as a wire across the sheet (``ladder_lines.back_runs``, ``KICAD_AI_RAIL_SYMBOLS=1``, off by default).

The rule is tested on small hand-made plans, and on the ladder fixtures: it selects pmod_hv's two output rails and
nothing on any other fixture, in the four variants of ``test_flat_rows``.
"""
from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

from backend.schematic import ladder_fixture
from backend.schematic.ladder_lines import (
    RAIL_SYMBOLS_ENV, back_runs, plan_lines, rail_symbols_on, roles_from_json, without_wire,
)
from backend.schematic.ladder_plan import Hang, Line, Plan, Row, plan_and_layout
from backend.schematic.placement_refinement import Connection, PinGeometry
from tests.unit import test_ladder_layout as layout_tests

FLAT, Roles, part, horizontal, vertical = (layout_tests.FLAT, layout_tests.Roles, layout_tests.part, layout_tests.horizontal,
                                           layout_tests.vertical)
LEFT, RIGHT = layout_tests.LEFT, layout_tests.RIGHT
FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "ladder"


def converter(ref):
    """Input and its return on the left, output on the right (a DC-DC module)."""
    return part(ref, {"IN": PinGeometry((-5.08, -1.27), LEFT), "NEG": PinGeometry((-5.08, 1.27), LEFT),
                      "OUT": PinGeometry((5.08, 0.0), RIGHT)}, (-5.08, -5.08, 5.08, 5.08), body=(-3.81, -3.81, 3.81, 3.81))


def connector(ref, facing=RIGHT):
    """Every pin points the same way (right for the line's input end, left for its output end)."""
    x = 5.08 if facing == RIGHT else -5.08
    return part(ref, {"1": PinGeometry((x, -1.27), facing), "2": PinGeometry((x, 1.27), facing),
                      "3": PinGeometry((x, 3.81), facing)}, (-5.08, -5.08, 5.08, 5.08), body=(-2.54, -3.81, 2.54, 3.81))


def roles_of(rails=None):
    return Roles(rails or {}, (), {}, {}, {}, {}, (), ())


def plan_of(groups, *, line=True, hangs=()):
    """A plan of one chain row per group, the groups side by side in one line (``line``) or stacked."""
    rows = tuple(Row(f"g{i}#0", "chain", None, tuple(group)) for i, group in enumerate(groups))
    parts = {ref for group in groups for ref in group} | {hang.reference for hang in hangs}
    lines = (Line(tuple((row.name,) for row in rows), tuple(row.name for row in rows),
                  tuple(tuple(group) + tuple(h.reference for h in hangs if h.host.split(".")[0] in group) for group in groups)),
             ) if line else ()
    return Plan(rows, tuple(hangs), (), (), {ref: FLAT for ref in parts}, {}, tuple(tuple(g) for g in groups), {}, lines)


class BackRunTests(unittest.TestCase):
    def setUp(self):
        self.symbols = [connector("J1"), horizontal("L1"), converter("U1"), connector("J2", LEFT), vertical("C1"),
                        horizontal("R9")]

    def test_an_output_wired_back_to_the_input_connector_is_drawn_without_a_wire(self):
        plan = plan_of([("J1", "L1", "U1")])
        nets = [Connection("in", (("J1", "1"), ("L1", "1"))), Connection("mid", (("L1", "2"), ("U1", "IN"))),
                Connection("out", (("U1", "OUT"), ("J1", "2")))]
        self.assertEqual(back_runs(plan, self.symbols, nets, roles_of()), ("out",))

    def test_an_input_side_pin_wired_to_the_output_connector_is_drawn_without_a_wire(self):
        plan = plan_of([("J1", "L1", "U1"), ("J2",)])
        nets = [Connection("in", (("J1", "1"), ("L1", "1"))), Connection("mid", (("L1", "2"), ("U1", "IN"))),
                Connection("neg", (("U1", "NEG"), ("J2", "3"))), Connection("out", (("U1", "OUT"), ("J2", "1")))]
        self.assertEqual(back_runs(plan, self.symbols, nets, roles_of()), ("neg",))

    def test_a_part_hung_on_the_net_does_not_stop_it(self):
        hang = Hang("C1", "out", "U1.OUT", "below", FLAT, 0)
        plan = plan_of([("J1", "L1", "U1")], hangs=(hang,))
        nets = [Connection("out", (("U1", "OUT"), ("C1", "1"), ("J1", "2")))]
        self.assertEqual(back_runs(plan, self.symbols, nets, roles_of()), ("out",))

    def test_a_passthrough_between_the_two_end_connectors_keeps_its_wire(self):
        plan = plan_of([("J1", "L1", "U1"), ("J2",)])
        nets = [Connection("pass", (("J1", "3"), ("J2", "2")))]
        self.assertEqual(back_runs(plan, self.symbols, nets, roles_of()), ())

    def test_chain_nets_and_forward_pins_keep_their_wires(self):
        plan = plan_of([("J1", "L1", "U1"), ("J2",)])
        nets = [Connection("in", (("J1", "1"), ("L1", "1"))), Connection("mid", (("L1", "2"), ("U1", "IN"))),
                Connection("out", (("U1", "OUT"), ("J2", "1"))), Connection("skip", (("J1", "2"), ("U1", "NEG")))]
        self.assertEqual(back_runs(plan, self.symbols, nets, roles_of()), ())

    def test_a_net_that_leaves_the_line_keeps_its_wire(self):
        plan = plan_of([("J1", "L1", "U1")])
        nets = [Connection("out", (("U1", "OUT"), ("J1", "2"), ("R9", "1")))]      # R9 is on no line and not hung on it
        self.assertEqual(back_runs(plan, self.symbols, nets, roles_of()), ())

    def test_rails_and_power_nets_are_not_touched(self):
        plan = plan_of([("J1", "L1", "U1")])
        nets = [Connection("out", (("U1", "OUT"), ("J1", "2")), style="power"),
                Connection("GND", (("U1", "NEG"), ("J1", "3")))]
        self.assertEqual(back_runs(plan, self.symbols, nets, roles_of({"GND": "ground"})), ())

    def test_groups_stacked_rather_than_in_a_line_are_not_one_line(self):
        plan = plan_of([("J1", "L1", "U1"), ("J2",)], line=False)
        self.assertEqual(plan_lines(plan), [("J1", "L1", "U1"), ("J2",)])
        nets = [Connection("neg", (("U1", "NEG"), ("J2", "3")))]
        self.assertEqual(back_runs(plan, self.symbols, nets, roles_of()), ())

    def test_a_line_reads_its_groups_left_to_right(self):
        self.assertEqual(plan_lines(plan_of([("J1", "L1", "U1"), ("J2",)])), [("J1", "L1", "U1", "J2")])

    def test_without_wire_labels_only_the_named_nets(self):
        nets = [Connection("a", (("U1", "OUT"), ("J1", "2"))), Connection("b", (("U1", "IN"), ("L1", "2")))]
        drawn = without_wire(nets, ("a",))
        self.assertEqual([(n.net, n.style, n.facing) for n in drawn], [("a", "label", None), ("b", "wire", None)])


class SwitchTests(unittest.TestCase):
    def test_the_switch_is_off_unless_it_is_one(self):
        for value, on in ((None, False), ("", False), ("0", False), ("1", True)):
            with mock.patch.dict(os.environ, {}):
                os.environ.pop(RAIL_SYMBOLS_ENV, None)
                if value is not None:
                    os.environ[RAIL_SYMBOLS_ENV] = value
                self.assertEqual(rail_symbols_on(), on, value)


class FixtureTests(unittest.TestCase):
    def test_only_the_rails_of_the_pmod_converter_run_back(self):
        from test_flat_rows import variants
        for path in sorted(FIXTURES.glob("*.json")):
            fixture = ladder_fixture.load_fixture(path)
            roles = roles_from_json(fixture.roles)
            for key, (nets, backbones) in variants(fixture, roles).items():
                plan, _placed = plan_and_layout(fixture.symbols, nets, roles, text_widths=fixture.text_widths,
                                                gap_mm=fixture.gap_mm, slot_pitch_mm=fixture.slot_pitch_mm, partial=True,
                                                backbones=backbones)
                with self.subTest(fixture=path.stem, variant=key):
                    expected = ("+HV", "-HV") if path.stem == "pmod_hv" else ()
                    self.assertEqual(back_runs(plan, fixture.symbols, nets, roles), expected)


if __name__ == "__main__":
    unittest.main()
