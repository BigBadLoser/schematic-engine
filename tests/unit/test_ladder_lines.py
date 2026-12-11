"""Detection of the four "one line" rules (``ladder_lines``) on small hand-made block graphs."""
from __future__ import annotations

import unittest

from backend.schematic.ladder_lines import line_report
from backend.schematic.placement_refinement import Connection, OrientedGeometry, PinGeometry
from tests.unit import test_ladder_layout as layout_tests

FLAT, Roles, part, horizontal = layout_tests.FLAT, layout_tests.Roles, layout_tests.part, layout_tests.horizontal
LEFT, RIGHT = layout_tests.LEFT, layout_tests.RIGHT


def regulator(ref, *, tap_on_right=True):
    """Input on the left, output and a tap on the right: both the tap and the output lie on the part's axis pair."""
    return part(ref, {"IN": PinGeometry((-5.08, 0.0), LEFT), "OUT": PinGeometry((5.08, -1.27), RIGHT),
                      "TAP": PinGeometry((5.08, 1.27), RIGHT)}, (-5.08, -5.08, 5.08, 5.08), body=(-3.81, -3.81, 3.81, 3.81))


def connector(ref):
    """Every pin points the same way."""
    return part(ref, {"1": PinGeometry((5.08, -1.27), RIGHT), "2": PinGeometry((5.08, 1.27), RIGHT)},
                (-2.54, -5.08, 5.08, 5.08), body=(-2.54, -3.81, 2.54, 3.81))


def roles_of(chains, rails=None):
    return Roles(rails or {}, (), chains, {}, {}, {}, (), ())


class ReturnBlockTests(unittest.TestCase):
    def test_a_two_pin_block_leaving_back_into_an_upstream_pin_is_a_return(self):
        symbols = [horizontal("D1"), regulator("U1"), horizontal("L1"), horizontal("R1")]
        nets = [Connection("n0", (("D1", "2"), ("U1", "IN"))), Connection("sw", (("U1", "OUT"), ("L1", "1"))),
                Connection("out", (("L1", "2"), ("R1", "1"))), Connection("fb", (("R1", "2"), ("U1", "TAP")))]
        report = line_report(symbols, nets, roles_of({"a": ("D1",), "u": ("U1",), "l": ("L1",), "r": ("R1",)}))
        self.assertEqual([f.blocks for f in report.fired(2)], [("r",)])
        self.assertEqual(report.main_line, ("a", "u", "l"))

    def test_a_block_in_series_with_the_line_is_not_a_return(self):
        symbols = [horizontal("D1"), regulator("U1"), horizontal("L1"), horizontal("R1")]
        nets = [Connection("n0", (("D1", "2"), ("U1", "IN"))), Connection("sw", (("U1", "OUT"), ("L1", "1"))),
                Connection("out", (("L1", "2"), ("R1", "1")))]
        report = line_report(symbols, nets, roles_of({"a": ("D1",), "u": ("U1",), "l": ("L1",), "r": ("R1",)}))
        self.assertEqual(report.fired(2), [])


class MainLineTests(unittest.TestCase):
    def forked(self, rails=None):
        """a feeds b (two parts) and d (three parts): the greedy row takes b, the heaviest path takes d."""
        symbols = [horizontal(ref) for ref in ("RA", "RB1", "RB2", "RD1", "RD2", "RD3")]
        nets = [Connection("x", (("RA", "2"), ("RB1", "1"), ("RD1", "1"))), Connection("b", (("RB1", "2"), ("RB2", "1"))),
                Connection("y", (("RD1", "2"), ("RD2", "1"))), Connection("z", (("RD2", "2"), ("RD3", "1")))]
        return symbols, nets, roles_of({"a": ("RA",), "b": ("RB1", "RB2"), "d": ("RD1", "RD2", "RD3")}, rails)

    def test_the_heaviest_path_is_the_main_line_when_it_spans_two_rows(self):
        report = line_report(*self.forked())
        self.assertEqual(report.graph.rows, [["a", "b"], ["d"]])
        self.assertEqual(report.main_line, ("a", "d"))
        self.assertEqual([f.blocks for f in report.fired(1)], [("a", "d")])

    def test_a_path_already_on_one_row_does_not_fire(self):
        symbols = [horizontal(ref) for ref in ("RA", "RB", "RC")]
        nets = [Connection("x", (("RA", "2"), ("RB", "1"))), Connection("y", (("RB", "2"), ("RC", "1")))]
        report = line_report(symbols, nets, roles_of({"a": ("RA",), "b": ("RB",), "c": ("RC",)}))
        self.assertEqual(report.main_line, ("a", "b", "c"))
        self.assertEqual(report.fired(1), [])

    def test_a_join_by_a_power_symbol_net_is_no_step_of_the_line(self):
        symbols, nets, roles = self.forked()
        nets = [Connection("x", nets[0].pins, style="power"), nets[1]]
        report = line_report(symbols, nets, roles)
        self.assertEqual(report.fired(1), [])
        self.assertNotEqual(report.main_line, ("a", "d"))

    def test_a_block_joined_by_a_rail_alone_is_not_on_the_line(self):
        symbols = [horizontal(ref) for ref in ("RA", "RB", "RC")]
        nets = [Connection("x", (("RA", "2"), ("RB", "1"))), Connection("GND", (("RB", "2"), ("RC", "1")), style="power")]
        report = line_report(symbols, nets, roles_of({"a": ("RA",), "b": ("RB",), "c": ("RC",)}, {"GND": "ground"}))
        self.assertEqual(report.main_line, ("a", "b"))
        self.assertIn("rail_only", {item.reason for item in report.exclusions})


class EdgeGroupTests(unittest.TestCase):
    def test_a_connector_joined_by_fan_out_pins_goes_to_an_end(self):
        symbols = [horizontal("RA"), horizontal("RB"), connector("J1"), horizontal("C1")]
        nets = [Connection("x", (("RA", "2"), ("RB", "1"))), Connection("g", (("J1", "1"), ("C1", "1"))),
                Connection("pass", (("J1", "2"), ("RB", "2")))]
        report = line_report(symbols, nets, roles_of({"a": ("RA",), "b": ("RB",), "g": ("J1", "C1")}))
        self.assertEqual([f.blocks for f in report.fired(3)], [("g",)])
        self.assertIn("right end", report.fired(3)[0].note)

    def test_a_connector_that_continues_the_line_is_no_edge_group(self):
        symbols = [horizontal("RA"), connector("J1")]
        nets = [Connection("x", (("RA", "2"), ("J1", "1")))]
        report = line_report(symbols, nets, roles_of({"a": ("RA",), "j": ("J1",)}))
        self.assertEqual(report.fired(3), [])


class SiblingBranchTests(unittest.TestCase):
    def fan(self, names):
        symbols = [horizontal("RS"), *(horizontal(f"R{n}{i}") for n in names for i in (1, 2))]
        nets = [Connection("in", (("RS", "2"), *((f"R{n}1", "1") for n in names)))]
        nets += [Connection(f"m{n}", ((f"R{n}1", "2"), (f"R{n}2", "1"))) for n in names]
        return symbols, nets, roles_of({"s": ("RS",), **{n: (f"R{n}1", f"R{n}2") for n in names}})

    def test_two_branches_fed_by_one_net_stand_side_by_side(self):
        report = line_report(*self.fan(["p", "q"]))
        self.assertEqual(report.graph.rows, [["s", "p"], ["q"]])
        self.assertEqual([f.blocks for f in report.fired(4)], [("s", "p", "q")])

    def test_three_branches_stay_stacked(self):
        report = line_report(*self.fan(["p", "q", "t"]))
        self.assertEqual(report.fired(4), [])
        self.assertIn("branches", {item.reason for item in report.exclusions})


if __name__ == "__main__":
    unittest.main()
