"""Text on text: field placement is solved per group on a pruned model, and captions and net names keep clear of wires and text."""
from __future__ import annotations

import unittest

from backend.schematic import field_placement
from backend.schematic.field_placement import plan_fields
from backend.schematic.presentation_geometry import Bounds, GeometryKind as K, GeometryScene
from backend.schematic.wire_labels import plan_caption, plan_wire_label

from tests.unit.test_schematic_field_placement import field, vertical_part


class SolveModelTests(unittest.TestCase):
    """The choice is solved per group of interacting fields, on a model that leaves out places on a wire, symbol or text."""

    def test_a_place_on_a_wire_is_never_taken_when_a_free_one_exists(self):
        # the colliding place is the cheaper one on paper; it must be dropped, not merely priced (a variable left out of
        # the model's one-of-n constraint used to come back as chosen)
        priced = [[
            ("N", Bounds(0, 0, 3, 1), 0.0, {"wire": 1}),
            ("S", Bounds(0, 5, 3, 6), 4.0, {}),
            ("E", Bounds(9, 0, 12, 1), 6.0, {"pin": 1}),
        ]]
        chosen, name = field_placement._solve([object()], priced, None)
        self.assertEqual(chosen, [1])
        self.assertEqual(name, "cp-sat")

    def test_a_field_with_no_free_place_keeps_all_of_them(self):
        priced = [[
            ("N", Bounds(0, 0, 3, 1), 400.0, {"wire": 1}),
            ("S", Bounds(0, 5, 3, 6), 800.0, {"wire": 2}),
        ]]
        self.assertEqual(field_placement._solve([object()], priced, None)[0], [0])

    def test_fields_that_cannot_meet_are_separate_groups_and_a_part_is_one(self):
        a = [("N", Bounds(0, 0, 3, 1), 0.0, {}), ("S", Bounds(0, 5, 3, 6), 1.0, {})]
        b = [("N", Bounds(2, 0, 5, 1), 0.0, {}), ("S", Bounds(2, 9, 5, 10), 1.0, {})]
        far = [("N", Bounds(100, 0, 103, 1), 0.0, {})]
        self.assertEqual(field_placement._components([a, b, far], None), [[0, 1], [2]])
        self.assertEqual(field_placement._components([a, far], [(0, 1, [("E", "E")])]), [[0, 1]])

    def test_overlapping_choices_are_separated_across_groups(self):
        # two fields whose first choices overlap: one yields; a third, far away, is solved on its own
        first = [("N", Bounds(0, 0, 3, 1), 0.0, {}), ("S", Bounds(0, 5, 3, 6), 1.0, {})]
        second = [("N", Bounds(1, 0, 4, 1), 0.0, {}), ("S", Bounds(1, 5, 4, 6), 1.0, {})]
        far = [("N", Bounds(100, 0, 103, 1), 0.0, {})]
        chosen, name = field_placement._solve([object()] * 3, [first, second, far], None)
        self.assertEqual(chosen[2], 0)
        self.assertFalse(chosen[0] == 0 and chosen[1] == 0)
        self.assertEqual(name, "cp-sat")

    def test_a_row_of_parts_with_wires_through_it_ends_without_a_collision(self):
        items = []
        for index in range(6):
            x = index * 9.0
            items += vertical_part(f"R{index}", x) + [
                field(f"R{index}", K.REFERENCE, "Reference", f"R{index}", x, -3.81),
                field(f"R{index}", K.VALUE, "Value", "10k", x, 3.81),
            ]
        plan = plan_fields(GeometryScene.from_items(tuple(items)))
        self.assertEqual(sum(plan.collisions_after.values()), 0)
        self.assertEqual(plan.solver, "cp-sat")


class TextClearanceTests(unittest.TestCase):
    LINE = (((0.0, 0.0), (20.32, 0.0)),)

    def test_a_caption_slides_aside_from_a_wire_instead_of_standing_on_it(self):
        block = Bounds(0.0, 20.0, 20.0, 40.0)
        centred = plan_caption(block, "Buck", [], 6.0, 2.0)
        stub = Bounds(10.0, 5.0, 10.0, 17.78)    # a wire of no width rising through the centred place
        aside = plan_caption(block, "Buck", [stub], 6.0, 2.0)
        self.assertEqual(aside[1], centred[1])   # the same line, not lifted
        self.assertNotEqual(aside[0], centred[0])
        self.assertTrue(aside[0] + 6.0 < 10.0 - 0.7 or aside[0] > 10.0 + 0.7)

    def test_a_caption_keeps_its_distance_from_text(self):
        block = Bounds(0.0, 20.0, 20.0, 40.0)
        x, y = plan_caption(block, "Buck", [], 6.0, 2.0)
        near = Bounds(x - 3.0, y - 2.0, x - 0.05, y)   # 0.05 mm from the caption's left end
        self.assertNotEqual((x, y), plan_caption(block, "Buck", [near], 6.0, 2.0))

    def test_a_name_goes_where_it_has_the_most_room(self):
        # the nearest place to the middle is crowded; a place further along has room, and wins
        point, _ = plan_wire_label("VIN", self.LINE, [Bounds(9.0, -4.0, 12.0, -1.7)], 5.0, 1.27)
        crowded, _ = plan_wire_label("VIN", self.LINE, [], 5.0, 1.27)
        self.assertNotEqual(point, crowded)

    def test_a_name_is_written_close_to_text_only_when_nowhere_else_is_left(self):
        # the only stretch is short: a text 0.5 mm clear of it blocks the full clearance but not the tight one
        short = (((0.0, 0.0), (7.0, 0.0)),)
        self.assertIsNotNone(plan_wire_label("A", short, [Bounds(-2.0, -3.0, 9.0, -1.77)], 2.0, 1.27))
        self.assertIsNone(plan_wire_label("A", short, [Bounds(-2.0, -3.0, 9.0, -1.2)], 2.0, 1.27))


if __name__ == "__main__":
    unittest.main()
