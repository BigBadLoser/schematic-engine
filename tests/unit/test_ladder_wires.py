"""The wire polish: parts held, a freedom on for one call, the new wires taken only when strictly cheaper."""
import os
import unittest
from types import SimpleNamespace as Data
from unittest.mock import patch

from backend.schematic import ladder_solve, ladder_wires
from backend.schematic.ladder_solve import Placements
from backend.schematic.orientation import Orientation
from backend.schematic.placement_refinement import Placement

O = Orientation(0)
G = ladder_solve.GRID_MM


def placed(x=10 * G, wires=None):
    return Placements({"R1": Placement((x, 4 * G), O), "R2": Placement((2 * x, 4 * G), Orientation(90))}, wires=wires or {"N": "old"})


PLAN = Data(orientations={"R1": O, "R2": Orientation(90)})


class Fixed:
    """Stand-ins for the solver: ``_solve`` answers ``answer`` and records the anchors and the freedom's state; the price of a
    placement is read from its wires."""

    def __init__(self, answer, prices=None):
        self.answer, self.calls, self.seen = answer, 0, []
        self.prices = prices or {"old": 100.0, "new": 90.0}

    def solve(self, plan, symbols, nets, gap, pitch, diagnose, **kw):
        self.calls += 1
        self.seen.append((ladder_solve._HANG_TAP, kw["anchors"]))
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer

    def price(self, plan, symbols, nets, placements):
        return self.prices[placements.wires["N"]]

    def __enter__(self):
        self.patches = [patch.object(ladder_solve, "_solve", self.solve), patch.object(ladder_solve, "_seed_price", self.price),
                        patch.object(ladder_wires, "_faults", lambda *a: None)]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in self.patches:
            p.stop()


class PolishTests(unittest.TestCase):
    def test_accepted_when_cheaper_and_parts_unchanged(self):
        old, new = placed(), placed(wires={"N": "new"})
        record = {}
        with Fixed(new) as fixed:
            got = ladder_wires.polish(PLAN, [], [], old, record=record)
        self.assertIs(got, new)
        self.assertEqual({r: (p.position, p.orientation) for r, p in got.items()}, {r: (p.position, p.orientation) for r, p in old.items()})
        self.assertTrue(record["accepted"])
        self.assertEqual((record["old_price"], record["new_price"]), (100.0, 90.0))
        self.assertEqual(fixed.seen[0][0], True)                       # the freedom is on for the call
        self.assertEqual(fixed.seen[0][1], {"R1": (10, 4), "R2": (20, 4)})   # grid units
        self.assertFalse(ladder_solve._HANG_TAP)                        # and off again

    def test_equal_price_is_not_accepted(self):
        old, new = placed(), placed(wires={"N": "new"})
        record = {}
        with Fixed(new, {"old": 100.0, "new": 100.0 - 1e-7}):
            self.assertIs(ladder_wires.polish(PLAN, [], [], old, record=record), old)
        self.assertFalse(record["accepted"])
        with Fixed(new, {"old": 100.0, "new": 101.0}):
            self.assertIs(ladder_wires.polish(PLAN, [], [], old), old)

    def test_a_moved_part_is_not_accepted_even_if_cheaper(self):
        old = placed()
        moved = placed(wires={"N": "new"})
        moved["R1"] = Placement((11 * G, 4 * G), O)
        with Fixed(moved):
            self.assertIs(ladder_wires.polish(PLAN, [], [], old), old)
        turned = placed(wires={"N": "new"})
        turned["R2"] = Placement(turned["R2"].position, O)
        with Fixed(turned):
            self.assertIs(ladder_wires.polish(PLAN, [], [], old), old)

    def test_more_crossings_are_not_accepted(self):
        old, new = placed(), placed(wires={"N": "new"})
        with Fixed(new), patch.object(ladder_wires, "_faults", lambda plan, s, n, p: (0, 0, 2 if p is new else 1)):
            self.assertIs(ladder_wires.polish(PLAN, [], [], old), old)

    def test_no_placement_or_an_error_returns_the_old_object(self):
        old = placed()
        record = {}
        with Fixed(None) as fixed:
            self.assertIs(ladder_wires.polish(PLAN, [], [], old, record=record), old)
        self.assertEqual(fixed.calls, 2)                                # tried with and without a priced joined wire
        self.assertFalse(record["accepted"])
        with Fixed(ladder_solve.LadderSolveError("x")):
            self.assertIs(ladder_wires.polish(PLAN, [], [], old), old)

    def test_the_freedom_is_restored_after_an_exception(self):
        for flag in (False, True):
            ladder_solve._HANG_TAP = flag
            try:
                with Fixed(RuntimeError("boom")) as fixed:
                    ladder_wires.polish(PLAN, [], [], placed())
                    self.assertEqual(fixed.seen[0][0], True)
                self.assertEqual(ladder_solve._HANG_TAP, flag)
                with self.assertRaises(KeyboardInterrupt), Fixed(KeyboardInterrupt()):
                    ladder_wires.polish(PLAN, [], [], placed())
                self.assertEqual(ladder_solve._HANG_TAP, flag)
            finally:
                ladder_solve._HANG_TAP = False

    def test_off_grid_parts_are_left_alone(self):
        old = placed(x=10.3)
        with Fixed(placed(wires={"N": "new"})) as fixed:
            self.assertIs(ladder_wires.polish(PLAN, [], [], old), old)
        self.assertEqual(fixed.calls, 0)

    def test_the_switch_is_on_by_default_and_zero_turns_it_off(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ladder_wires.WIRE_POLISH_ENV, None)
            self.assertTrue(ladder_wires.enabled())
            os.environ[ladder_wires.WIRE_POLISH_ENV] = "0"
            self.assertFalse(ladder_wires.enabled())


if __name__ == "__main__":
    unittest.main()
