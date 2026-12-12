"""The one-line rules in the planner (docs/specs/flat-main-row.md steps 2 and 3), each behind its switch.

With every switch off the plan of every ladder fixture is the one main gave (``tests/fixtures/flat_rows/main_plans.json``,
recorded before the switches existed, in four variants: as the fixture stands, with backbones, and both with the chain
rails drawn as power symbols as a real build has them): the default gate cannot move.
"""
from __future__ import annotations

import json
import os
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from backend.schematic import ladder_fixture
from backend.schematic.ladder_lines import FLAT_RETURNS_ENV, FLAT_SPINE_ENV, hang_returns, main_line, roles_from_json
from backend.schematic.ladder_plan import plan_and_layout
from backend.schematic.ladder_roles import Attachment, Roles
from backend.schematic.orientation import Orientation
from backend.schematic.placement_refinement import Connection, OrientedGeometry, PinGeometry, PlacedSymbol

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "ladder"
MAIN_PLANS = ROOT / "tests" / "fixtures" / "flat_rows" / "main_plans.json"
SWITCHES = ("KICAD_AI_FLAT_RETURNS", "KICAD_AI_FLAT_SPINE", "KICAD_AI_FLAT_LINE", "KICAD_AI_FLAT_SIBLINGS")
LEFT, RIGHT, UP, DOWN = (-1.0, 0.0), (1.0, 0.0), (0.0, -1.0), (0.0, 1.0)


def variants(fixture, roles):
    """The nets and backbone flag of each recorded variant of a fixture."""
    powered = [replace(net, style="power") if net.net in roles.chain_rails else net for net in fixture.nets]
    return {"plain": (fixture.nets, False), "backbones": (fixture.nets, True),
            "power_rails": (powered, False), "power_rails_backbones": (powered, True)}


def plans_now() -> dict[str, dict]:
    found = {}
    golden = json.loads(MAIN_PLANS.read_text(encoding="utf-8"))
    for path in sorted(FIXTURES.glob("*.json")):
        fixture = ladder_fixture.load_fixture(path)
        roles = roles_from_json(fixture.roles)
        for key, (nets, backbones) in variants(fixture, roles).items():
            name = f"{path.stem}/{key}"
            if name not in golden:
                continue
            plan, _placed = plan_and_layout(fixture.symbols, nets, roles, text_widths=fixture.text_widths,
                                            gap_mm=fixture.gap_mm, slot_pitch_mm=fixture.slot_pitch_mm, partial=True,
                                            backbones=backbones)
            found[name] = plan.to_json()
    return found


class SwitchOffTests(unittest.TestCase):
    def test_every_fixture_plans_as_before_the_rules_with_the_switches_off(self):
        golden = json.loads(MAIN_PLANS.read_text(encoding="utf-8"))
        for setting in ("0",):
            with mock.patch.dict(os.environ, {}):
                for name in SWITCHES:
                    if setting is None:
                        os.environ.pop(name, None)
                    else:
                        os.environ[name] = setting
                now = plans_now()
            self.assertEqual(sorted(now), sorted(golden))
            for name in sorted(golden):
                with self.subTest(setting=setting, plan=name):
                    self.assertEqual(json.dumps(now[name], sort_keys=True), json.dumps(golden[name], sort_keys=True))


# ---------------------------------------------------------------------------------------------------------------------
# rule 2 on a small hand-made circuit: a converter whose output feeds back through a divider into its feedback pin

FLAT, TURNED = Orientation(0), Orientation(90)


def two_way(ref):
    """A two-pin part that lies (pins left and right) or stands (pin 1 up)."""
    lying = OrientedGeometry({"1": PinGeometry((-3.81, 0.0), LEFT), "2": PinGeometry((3.81, 0.0), RIGHT)},
                             (-3.81, -2.54, 3.81, 2.54), (-2.54, -1.27, 2.54, 1.27))
    standing = OrientedGeometry({"1": PinGeometry((0.0, -3.81), UP), "2": PinGeometry((0.0, 3.81), DOWN)},
                                (-2.54, -3.81, 2.54, 3.81), (-1.27, -2.54, 1.27, 2.54))
    return PlacedSymbol(ref, (64.0, 50.8), FLAT, {FLAT: lying, TURNED: standing})


def converter(ref):
    """Input on the left, output and feedback on the right."""
    pins = {"IN": PinGeometry((-7.62, 0.0), LEFT), "OUT": PinGeometry((7.62, -2.54), RIGHT),
            "FB": PinGeometry((7.62, 2.54), RIGHT)}
    geometry = OrientedGeometry(pins, (-7.62, -5.08, 7.62, 5.08), (-5.08, -5.08, 5.08, 5.08))
    return PlacedSymbol(ref, (64.0, 50.8), FLAT, {FLAT: geometry})


def divider_circuit(out_style="wire"):
    """D1 into U1, U1's output through L1 to ``out``, R1 from ``out`` back to U1's feedback pin, R2 from it to ground
    (``fb`` has three pins: a trunk, as the roles make it)."""
    symbols = [two_way("D1"), converter("U1"), two_way("L1"), two_way("R1"), two_way("R2")]
    nets = [Connection("in", (("D1", "2"), ("U1", "IN"))), Connection("sw", (("U1", "OUT"), ("L1", "1"))),
            Connection("out", (("L1", "2"), ("R1", "1")), style=out_style),
            Connection("fb", (("R1", "2"), ("R2", "1"), ("U1", "FB"))),
            Connection("GND", (("R2", "2"),), style="power")]
    roles = Roles({"GND": "ground"}, ("fb",), {"a": ("D1",), "u": ("U1",), "l": ("L1",), "r": ("R1",)},
                  {"R2": Attachment("U1", "fb", "GND", "ground")}, {}, {}, (), (),
                  chain_rails=("out",) if out_style == "power" else ())
    return symbols, nets, roles


class ReturnHangTests(unittest.TestCase):
    def test_a_return_block_hangs_from_the_line_and_what_hung_on_its_net_hangs_under_it(self):
        for style in ("wire", "power"):
            with self.subTest(out=style):
                symbols, nets, roles = divider_circuit(style)
                hung = hang_returns(symbols, nets, roles)
                self.assertNotIn("r", hung.chains)
                self.assertEqual(hung.attachments["R1"], Attachment("L1", "out", "fb", "ground"))
                self.assertEqual(hung.attachments["R2"], Attachment("R1", "fb", "GND", "ground"))

    def test_without_a_return_the_roles_are_returned_unchanged(self):
        symbols, nets, roles = divider_circuit()
        nets = [net for net in nets if net.net != "fb"] + [Connection("fb", (("R1", "2"), ("R2", "1")))]
        self.assertIs(hang_returns(symbols, nets, roles), roles)

    def test_the_switch_plans_the_divider_as_an_upright_stack_under_the_line(self):
        symbols, nets, roles = divider_circuit()
        with mock.patch.dict(os.environ, {FLAT_RETURNS_ENV: "0"}):
            before, _ = plan_and_layout(symbols, nets, roles, text_widths={}, partial=True)
        with mock.patch.dict(os.environ, {FLAT_RETURNS_ENV: "1"}):
            after, _ = plan_and_layout(symbols, nets, roles, text_widths={}, partial=True)
        self.assertIn("R1", {ref for row in before.rows for ref in row.order})
        self.assertNotIn("R1", {ref for row in after.rows for ref in row.order})
        hangs = {hang.reference: hang for hang in after.hangs}
        self.assertEqual((hangs["R1"].wire, hangs["R1"].host, hangs["R1"].side), ("out", "L1.2", "below"))
        self.assertEqual((hangs["R2"].wire, hangs["R2"].host, hangs["R2"].side), ("fb", "R1.2", "below"))
        self.assertEqual(after.orientations["R1"], TURNED)


# ---------------------------------------------------------------------------------------------------------------------
# rule 1 on a small hand-made circuit: a source feeding a short branch (two parts) and a long one (three parts)


def forked():
    """RA feeds RB1-RB2 and RD1-RD2-RD3 on one net: the greedy row takes the short branch (first in the roles), the
    heaviest path the long one."""
    lying = OrientedGeometry({"1": PinGeometry((-3.81, 0.0), LEFT), "2": PinGeometry((3.81, 0.0), RIGHT)},
                             (-3.81, -2.54, 3.81, 2.54), (-2.54, -1.27, 2.54, 1.27))
    symbols = [PlacedSymbol(ref, (64.0, 50.8), FLAT, {FLAT: lying}) for ref in ("RA", "RB1", "RB2", "RD1", "RD2", "RD3")]
    nets = [Connection("x", (("RA", "2"), ("RB1", "1"), ("RD1", "1"))), Connection("b", (("RB1", "2"), ("RB2", "1"))),
            Connection("y", (("RD1", "2"), ("RD2", "1"))), Connection("z", (("RD2", "2"), ("RD3", "1")))]
    roles = Roles({}, (), {"a": ("RA",), "b": ("RB1", "RB2"), "d": ("RD1", "RD2", "RD3")}, {}, {}, {}, (), ())
    return symbols, nets, roles


class MainLineTests(unittest.TestCase):
    def test_the_heaviest_path_is_found_only_where_it_spans_two_of_todays_rows(self):
        self.assertEqual(main_line(*forked()), ("a", "d"))
        symbols, nets, roles = forked()
        chained = [*nets[:1], Connection("b", (("RB1", "2"), ("RB2", "1")))]
        self.assertEqual(main_line(symbols[:3], chained, replace(roles, chains={"a": ("RA",), "b": ("RB1", "RB2")})), ())

    def test_the_switch_makes_the_heaviest_path_the_first_row(self):
        symbols, nets, roles = forked()
        with mock.patch.dict(os.environ, {FLAT_SPINE_ENV: "0", "KICAD_AI_FLAT_SIBLINGS": "0"}):
            before, _ = plan_and_layout(symbols, nets, roles, text_widths={}, partial=True)
        with mock.patch.dict(os.environ, {FLAT_SPINE_ENV: "1", "KICAD_AI_FLAT_SIBLINGS": "0"}):
            after, _ = plan_and_layout(symbols, nets, roles, text_widths={}, partial=True)
        self.assertEqual(before.sequence, (("RA", "RB1", "RB2"), ("RD1", "RD2", "RD3")))
        self.assertEqual(after.sequence, (("RA", "RD1", "RD2", "RD3"), ("RB1", "RB2")))
        self.assertEqual([row.order for row in after.rows], [("RA", "RD1", "RD2", "RD3"), ("RB1", "RB2")])


if __name__ == "__main__":
    unittest.main()
