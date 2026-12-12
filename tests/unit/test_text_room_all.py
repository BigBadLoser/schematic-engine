"""A text with no place among the field placer's places is offered wider ones (``KICAD_AI_TEXT_ROOM_ALL=1``, off by default)."""
from __future__ import annotations

import os
import unittest
from unittest import mock

from backend.schematic import field_placement
from backend.schematic.field_placement import plan_fields
from backend.schematic.kicad_geometry import text_box
from backend.schematic.presentation_geometry import Bounds, GeometryItem, GeometryKind as K, GeometryScene

LONG = "POLE=30 GAIN=100k VOFF=10u ROUT=10"


def wire(name, a, b):
    return GeometryItem(name, K.WIRE, name, Bounds(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])),
                        segment=(a, b))


def field(ref, kind, name, text, x, y, size=1.27):
    return GeometryItem(f"{ref}:field:{name}", kind, ref, text_box(x, y, text, size, 0.0), anchor=(x, y), text=text,
                        angle=0.0, measurement="estimated")


def boxed_in_part(wire_end=11.5):
    """A 10 mm part with a pin up and a pin down, between two wires 24 mm apart that end ``wire_end`` mm below its centre,
    and a wire up from its top pin: its long value has no place beside, above or below it in the usual rings."""
    return [
        GeometryItem("U1:graphic", K.BODY, "U1", Bounds(-5, -5, 5, 5), anchor=(0, 0), angle=0.0, text="Amp"),
        GeometryItem("U1.1:stroke", K.PIN_STROKE, "U1", Bounds(2.54, -7.54, 2.54, -5)),
        GeometryItem("U1.1:terminal", K.PIN_ENDPOINT, "U1", Bounds(2.54, -7.54, 2.54, -7.54)),
        GeometryItem("U1.2:stroke", K.PIN_STROKE, "U1", Bounds(-2.54, 5, -2.54, 7.54)),
        GeometryItem("U1.2:terminal", K.PIN_ENDPOINT, "U1", Bounds(-2.54, 7.54, -2.54, 7.54)),
        wire("w:up", (2.54, -7.54), (2.54, -30)),
        wire("w:left", (-12, -30), (-12, wire_end)),
        wire("w:right", (12, -30), (12, wire_end)),
        field("U1", K.VALUE, "Value", LONG, 0.0, 8.5),
    ]


def hits(box, scene):
    for item in scene.items:
        if item.kind == K.WIRE:
            (ax, ay), (bx, by) = item.segment
            if max(ax, bx) > box.left and min(ax, bx) < box.right and max(ay, by) > box.top and min(ay, by) < box.bottom:
                return True
        elif item.kind in (K.BODY, K.PIN_STROKE):
            b = item.bounds
            if b.left < box.right and b.right > box.left and b.top < box.bottom and b.bottom > box.top:
                return True
    return False


class TextRoomAllTests(unittest.TestCase):
    def plan(self, items, switch):
        environ = {k: v for k, v in os.environ.items() if k != field_placement.TEXT_ROOM_ALL_ENV}
        if switch is not None:
            environ[field_placement.TEXT_ROOM_ALL_ENV] = switch
        with mock.patch.dict(os.environ, environ, clear=True):
            return plan_fields(GeometryScene.from_items(tuple(items)))

    def test_off_by_default_the_long_text_stays_on_a_wire(self):
        for switch in (None, "0", ""):
            plan = self.plan(boxed_in_part(), switch)
            self.assertTrue(any(kind != "text" and count for kind, count in plan.collisions_after.items()),
                            (switch, plan.collisions_after))

    def test_on_the_long_text_finds_room_below_clear_of_every_wire_and_pin(self):
        scene = GeometryScene.from_items(tuple(boxed_in_part()))
        plan = self.plan(boxed_in_part(), "1")
        self.assertEqual(plan.collisions_after, {"text": 0})
        (move,) = [m for m in plan.moves if m.owner == "U1"]
        self.assertFalse(hits(field_placement._inflate(move.box, field_placement.MARGIN_MM), scene), move.box)
        self.assertGreater(move.box.top, 11.5)                 # below the wires' ends
        self.assertLess(move.box.top, 7.54 + field_placement.ROOM_REACH_MM)
        self.assertLess(abs((move.box.left + move.box.right) / 2), 2.0)   # under the part, near its axis

    def test_on_no_other_text_moves(self):
        neighbour = [
            GeometryItem("R9:graphic", K.BODY, "R9", Bounds(39, -2.5, 41, 2.5), anchor=(40, 0), angle=0.0, text="Device:R"),
            GeometryItem("R9.1:stroke", K.PIN_STROKE, "R9", Bounds(40, -3.77, 40, -2.5)),
            GeometryItem("R9.2:stroke", K.PIN_STROKE, "R9", Bounds(40, 2.5, 40, 3.77)),
            wire("w:r9", (40, -3.77), (40, -20)),
            field("R9", K.REFERENCE, "Reference", "R9", 40, -3.81),
            field("R9", K.VALUE, "Value", "10k", 40, 3.81),
        ]
        off, on = self.plan(boxed_in_part() + neighbour, None), self.plan(boxed_in_part() + neighbour, "1")
        self.assertEqual([m for m in off.moves if m.owner != "U1"], [m for m in on.moves if m.owner != "U1"])
        self.assertNotEqual([m for m in off.moves if m.owner == "U1"], [m for m in on.moves if m.owner == "U1"])

    def test_on_nothing_changes_where_every_text_has_a_place(self):
        open_part = boxed_in_part(wire_end=-20.0)            # the wires stop above the part: room below in the first ring
        self.assertEqual(self.plan(open_part, None), self.plan(open_part, "1"))

    def test_on_nothing_changes_where_the_wider_places_have_no_room_either(self):
        # a frame of wire 31 mm wide round the part: the text fits inside nowhere, and outside it is beyond the reach
        frame = [wire("f:top", (-15.5, -20), (15.5, -20)), wire("f:bottom", (-15.5, 20), (15.5, 20)),
                 wire("f:left", (-15.5, -20), (-15.5, 20)), wire("f:right", (15.5, -20), (15.5, 20))]
        shut = [i for i in boxed_in_part() if not i.id.startswith("w:")] + frame
        self.assertTrue(any(count for kind, count in self.plan(shut, None).collisions_after.items() if kind != "text"))
        self.assertEqual(self.plan(shut, None), self.plan(shut, "1"))

    def test_two_texts_on_each_other_are_both_given_room(self):
        # two fields, each with one place, on each other; nothing fixed anywhere: the re-solve parts them
        def box(x, y):
            return Bounds(x - 5, y - 0.635, x + 5, y + 0.635)
        priced = [[("S", box(0, 7), 0.0, {})], [("S", box(2, 7), 0.0, {})]]
        part = field_placement._Owner(Bounds(-5, -5, 5, 5), Bounds(-5, -5, 5, 5))
        shapes = [("A", part, 10.0, 1.27, {}), ("B", part, 10.0, 1.27, {})]
        chosen = field_placement._make_room([None, None], priced, [0, 0], [], shapes, lambda *a, **k: (0.0, {}))
        first, second = priced[0][chosen[0]][1], priced[1][chosen[1]][1]
        self.assertFalse(field_placement._overlap(field_placement._inflate(first, field_placement.MARGIN_MM / 2), second))

    def test_the_wider_places_reach_no_further_than_the_reach(self):
        owner = field_placement._Owner(Bounds(-5, -5, 5, 5), Bounds(-5, -5, 5, 5))
        for side, box, price in field_placement._room_candidates(owner, 30.0, 1.27):
            dx = max(0.0, box.left - 5, -5 - box.right)
            dy = max(0.0, box.top - 5, -5 - box.bottom)
            self.assertLessEqual(max(dx, dy), field_placement.ROOM_REACH_MM + 1e-6, (side, box))
            self.assertGreaterEqual(max(dx, dy), field_placement.GAP_MM - 1e-6, (side, box))
            self.assertGreaterEqual(price, 0.0)


if __name__ == "__main__":
    unittest.main()
