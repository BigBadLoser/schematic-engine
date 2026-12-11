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


def _hung(ref):
    from backend.schematic.placement_refinement import OrientedGeometry, PinGeometry, PlacedSymbol
    pins = {"1": PinGeometry((0, -3.81), (0, -1)), "2": PinGeometry((0, 3.81), (0, 1))}
    return PlacedSymbol(ref, (0, 0), O, {O: OrientedGeometry(pins, (-1.27, -3.81, 1.27, 3.81), (-1.27, -2.54, 1.27, 2.54))})


def _hang(ref, wire, rank=0):
    return Data(reference=ref, wire=wire, host="B.1", side="below", orientation=O, rank=rank)


class TextRoomTests(unittest.TestCase):
    """The text-room repair: detection, nothing done where nothing needs it, and what it accepts."""

    def sheet(self, gap_steps, backbones=("bb",)):
        symbols = [_hung("H1"), _hung("H2")]
        plan = Data(orientations={"H1": O, "H2": O}, hangs=(_hang("H1", "bb"), _hang("H2", "other")), columns=(),
                    backbones={name: object() for name in backbones})
        placements = Placements({"H1": Placement((0, 10 * G), O), "H2": Placement((gap_steps * G, 10 * G), O)})
        return plan, symbols, placements

    def test_a_pair_closer_than_its_text_is_short(self):
        plan, symbols, placements = self.sheet(6)       # bodies 2.54 wide, 7.62 apart: 5.08 mm clear
        widths = {"H1": 6.0, "H2": 6.0}
        short = ladder_wires.text_room_shortfalls(plan, symbols, placements, widths)
        self.assertEqual([(a, b) for a, b, _ in short], [("H1", "H2")])
        self.assertAlmostEqual(short[0][2], 2.54 + 6.0 + 2.05 - 5.08, places=2)
        # wide enough apart, no text, or neither part on a backbone: nothing is short
        self.assertEqual(ladder_wires.text_room_shortfalls(*self.sheet(12), widths), [])
        self.assertEqual(ladder_wires.text_room_shortfalls(plan, symbols, placements, {}), [])
        self.assertEqual(ladder_wires.text_room_shortfalls(*self.sheet(6, backbones=()), widths), [])
        # one above the other by a line of text and the room is enough as well
        stacked = Placements({"H1": Placement((0, 10 * G), O), "H2": Placement((0, 10 * G + 7.62 + 2.54 + 3.32 + 0.01), O)})
        self.assertEqual(ladder_wires.text_room_shortfalls(plan, symbols, stacked, widths), [])

    def test_a_text_with_no_place_is_the_target(self):
        from backend.schematic.ladder_solve import Route
        from backend.schematic.placement_refinement import Connection
        plan, symbols, placements = self.sheet(6)
        widths = {"H1": 6.0, "H2": 6.0}
        # open all round: the short pair is not repaired, the text goes elsewhere
        self.assertGreater(ladder_wires._text_places(symbols, [], placements, "H1", 6.0), 0)
        self.assertEqual(ladder_wires.text_room_targets(plan, symbols, [], placements, widths), ([], []))
        # a wire left of H1, the neighbour right of it, wires above and a power symbol below: nowhere to go
        placements.wires = {"bb": [Route(((-3 * G, 0.0), (-3 * G, 30.0)), 0, 30.0, ()),
                                   Route(((-10.0, 6.0), (20.0, 6.0)), 0, 30.0, ()), Route(((-10.0, 7.6), (20.0, 7.6)), 0, 30.0, ())]}
        nets = [Connection("GND", (("H1", "2"),), style="power")]
        self.assertEqual(ladder_wires._text_places(symbols, nets, placements, "H1", 6.0), 0)
        self.assertEqual(ladder_wires.text_room_targets(plan, symbols, nets, placements, widths), (["H1"], [("H1", "H2")]))

    def test_nothing_to_repair_returns_the_same_object_without_a_solve(self):
        record = {}
        with patch.object(ladder_solve, "_solve", side_effect=AssertionError("no solve")):
            plan, symbols, placements = self.sheet(12)                          # no shortfall
            self.assertIs(ladder_wires.repair_text_room(plan, symbols, [], placements, {"H1": 6.0}, record=record), placements)
            plan, symbols, placements = self.sheet(6)                           # short, but the texts have places
            self.assertIs(ladder_wires.repair_text_room(plan, symbols, [], placements, {"H1": 6.0}), placements)
            plan, symbols, placements = self.sheet(6, backbones=())             # no backbone
            self.assertIs(ladder_wires.repair_text_room(plan, symbols, [], placements, {"H1": 6.0}), placements)
        self.assertFalse(record["accepted"])
        self.assertEqual(record["reason"], "no text without a place")
        self.assertEqual(ladder_wires.text_room_note(record), "")
        self.assertIsNone(ladder_solve._REPAIR_RULE)

    def chain(self, backbones):
        from backend.schematic.placement_refinement import Connection, OrientedGeometry, PinGeometry, PlacedSymbol

        def part(ref, vertical):
            pins = ({"1": PinGeometry((0, -3.81), (0, -1)), "2": PinGeometry((0, 3.81), (0, 1))} if vertical else
                    {"1": PinGeometry((-3.81, 0), (-1, 0)), "2": PinGeometry((3.81, 0), (1, 0))})
            box = (-1.27, -3.81, 1.27, 3.81) if vertical else (-3.81, -1.27, 3.81, 1.27)
            return PlacedSymbol(ref, (100, 100), O, {O: OrientedGeometry(pins, box)})
        symbols = [part("A", False), part("B", False), part("H1", True), part("H2", True)]
        net = Connection("signal", (("A", "2"), ("B", "1"), ("H1", "1"), ("H2", "1")))
        hangs = tuple(Data(reference=f"H{i + 1}", wire="signal", host="B.1", side="below", orientation=O, rank=i)
                      for i in range(2))
        row = Data(name="main", kind="chain", above=None, order=("A", "B"))
        plan = Data(rows=(row,), hangs=hangs, spans=(), columns=(), orientations={s.reference: O for s in symbols},
                    pins={"A": "A.2", "B": "B.1"}, backbones=backbones)
        return plan, symbols, [net]

    def test_a_short_pair_is_moved_apart_and_accepted(self):
        # 3 mm of text: the room fits between the hosts' pins (10.16 mm apart) only with the hung parts at their two ends
        widths = {"H1": 3.0, "H2": 3.0, "A": 3.0, "B": 3.0}
        plan, symbols, nets = self.chain({})

        def places(symbols, nets, placements, ref, width):      # a stand-in: a text has a place once the pair is apart
            return 0 if abs(placements["H1"].position[0] - placements["H2"].position[0]) < 10 else 4
        with patch.object(ladder_solve, "_HANG_TAP", False), patch.object(ladder_wires, "_text_places", places):
            joint = ladder_solve.legalise(plan, symbols, nets, seeds=(7,))
            spine, _, _ = self.chain({"signal": object()})
            self.assertTrue(ladder_wires.text_room_shortfalls(spine, symbols, joint, widths))
            record = {}
            got = ladder_wires.repair_text_room(spine, symbols, nets, joint, widths, record=record)
            self.assertEqual(ladder_wires.text_room_shortfalls(spine, symbols, got, widths), [])
        self.assertIsNot(got, joint)
        self.assertTrue(record["accepted"], record)
        # the hung parts alone have no room between pinned hosts: the hosts nearby may move two grid steps, no more
        self.assertTrue(record["tries"][0].startswith("text's part: no placement"), record["tries"])
        self.assertEqual(record["widening"], "near parts")
        for ref in ("A", "B"):
            for axis in (0, 1):
                self.assertLessEqual(abs(got[ref].position[axis] - joint[ref].position[axis]), 2 * G + 1e-9)
        self.assertIn("accepted at 'near parts'", ladder_wires.text_room_note(record))
        self.assertIsNone(ladder_solve._REPAIR_RULE)
        # more crossings than before: the original stands
        record = {}
        with patch.object(ladder_solve, "_HANG_TAP", False), patch.object(ladder_wires, "_text_places", places), \
                patch.object(ladder_wires, "_faults", lambda plan, s, n, p: (0, 0, 0 if p is joint else 1)):
            self.assertIs(ladder_wires.repair_text_room(spine, symbols, nets, joint, widths, record=record), joint)
        self.assertFalse(record["accepted"])
        self.assertEqual(len(record["tries"]), len(ladder_wires._WIDENINGS))

    def test_the_switch_is_on_by_default_and_zero_turns_it_off(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ladder_wires.TEXT_ROOM_ENV, None)
            self.assertTrue(ladder_wires.text_room_enabled())
            os.environ[ladder_wires.TEXT_ROOM_ENV] = "0"
            self.assertFalse(ladder_wires.text_room_enabled())


if __name__ == "__main__":
    unittest.main()
