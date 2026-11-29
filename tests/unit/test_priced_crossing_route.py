"""The router's last resort when no route avoids every wire: a grid route that crosses wires at right angles, in the
interior of both, choosing the fewest crossings and then the shortest, and never touching a wire's end or running
along it."""
from __future__ import annotations

import importlib.util
import unittest

from backend.schematic.route_simplification import connects_or_overlaps

NEEDS_MCP_PRO = unittest.skipUnless(importlib.util.find_spec("kicad_mcp"), "needs kicad-mcp-pro (the server imports it)")

G = 1.27


def p(i: int, j: int) -> tuple[float, float]:
    return (round(i * G, 6), round(j * G, 6))


def segments(points):
    return list(zip(points, points[1:]))


@NEEDS_MCP_PRO
class PricedCrossingRouteTests(unittest.TestCase):
    def setUp(self):
        from backend.kicad.mcp_extended_server import route_with_priced_crossings

        self.route = route_with_priced_crossings

    def test_a_free_straight_route_has_no_crossing(self):
        points, crossings = self.route(p(0, 0), p(10, 0), grid=G)
        self.assertEqual(points, (p(0, 0), p(10, 0)))
        self.assertEqual(crossings, 0)

    def test_a_wall_of_wire_is_crossed_once_at_right_angles_away_from_its_ends(self):
        wall = (p(5, -30), p(5, 30))
        points, crossings = self.route(p(0, 0), p(10, 0), grid=G, wires=[wall], margin_steps=10)
        self.assertEqual(crossings, 1)
        self.assertEqual(points, (p(0, 0), p(10, 0)))
        for segment in segments(points):
            self.assertFalse(connects_or_overlaps(segment, wall))

    def test_a_split_point_on_the_straight_line_is_stepped_around_not_touched(self):
        # Two collinear wires meet at (5, 0), as a stub split by a flag does: crossing there would join the nets.
        upper, lower = (p(5, -30), p(5, 0)), (p(5, 0), p(5, 30))
        points, crossings = self.route(p(0, 0), p(10, 0), grid=G, wires=[upper, lower], margin_steps=10)
        self.assertEqual(crossings, 1)
        for segment in segments(points):
            self.assertFalse(connects_or_overlaps(segment, upper))
            self.assertFalse(connects_or_overlaps(segment, lower))
        self.assertNotIn(p(5, 0), points)

    def test_a_detour_without_a_crossing_beats_a_shorter_one_with_a_crossing(self):
        short_wall = (p(5, -2), p(5, 2))
        points, crossings = self.route(p(0, 0), p(10, 0), grid=G, wires=[short_wall])
        self.assertEqual(crossings, 0)
        for segment in segments(points):
            self.assertFalse(connects_or_overlaps(segment, short_wall))
            self.assertFalse(segment[0] == segment[1])

    def test_a_route_never_runs_along_a_wire(self):
        rail = (p(-20, 0), p(30, 0))
        points, crossings = self.route(p(0, 0 - 2), p(10, 0 - 2), grid=G, wires=[rail])
        self.assertEqual(crossings, 0)
        result = self.route(p(0, -2), p(10, 2), grid=G, wires=[rail], margin_steps=10)
        self.assertIsNotNone(result)
        points, crossings = result
        self.assertEqual(crossings, 1)
        for segment in segments(points):
            self.assertFalse(connects_or_overlaps(segment, rail))

    def test_bodies_are_not_entered_and_the_start_stub_is_not_doubled_back(self):
        body = (3 * G, -3 * G, 7 * G, 3 * G)
        points, crossings = self.route(p(0, 0), p(10, 0), grid=G, bodies=[body], start_outward=(1.0, 0.0))
        self.assertEqual(crossings, 0)
        from backend.kicad import mcp_extended_server  # noqa: F401  (the server's own body test)
        for (x1, y1), (x2, y2) in segments(points):
            if y1 == y2:
                self.assertFalse(-3 * G < y1 < 3 * G and max(x1, x2) > 3 * G and min(x1, x2) < 7 * G)
            else:
                self.assertFalse(3 * G < x1 < 7 * G and max(y1, y2) > -3 * G and min(y1, y2) < 3 * G)
        self.assertGreater(points[1][0], points[0][0] - 1e-9)   # leaves eastwards or turns, never west

    def test_a_forbidden_pin_is_not_touched(self):
        points, _ = self.route(p(0, 0), p(10, 0), grid=G, forbidden_points=[p(5, 0)])
        for (x1, y1), (x2, y2) in segments(points):
            on = (
                (y1 == y2 == 0.0 and min(x1, x2) <= 5 * G <= max(x1, x2))
                or (abs(x1 - 5 * G) < 1e-9 and x1 == x2 and min(y1, y2) <= 0 <= max(y1, y2))
            )
            self.assertFalse(on)

    def test_from_pins_the_route_runs_straight_along_each_pin(self):
        # Two stacked parts whose facing pins are two grids apart: from the pin tips the route is the straight wire.
        upper = (-3 * G, -8 * G, 3 * G, 0.0)
        lower = (-3 * G, 2 * G, 3 * G, 10 * G)
        points, crossings = self.route(
            p(0, 0), p(0, 2), grid=G, bodies=[upper, lower],
            start_outward=(0.0, 1.0), end_outward=(0.0, -1.0), from_pins=True,
        )
        self.assertEqual((points, crossings), ((p(0, 0), p(0, 2)), 0))

    def test_from_pins_a_route_may_not_leave_sideways(self):
        points, _ = self.route(p(0, 0), p(5, 5), grid=G, start_outward=(0.0, 1.0), end_outward=(-1.0, 0.0), from_pins=True)
        self.assertEqual(points[1][0], points[0][0])          # first leg goes down the pin's way
        self.assertEqual(points[-2][1], points[-1][1])        # last leg arrives along the end pin (from its west)
        self.assertLess(points[-2][0], points[-1][0])

    def test_no_route_when_walled_in_by_bodies(self):
        box = (-5 * G, -5 * G, 5 * G, 5 * G)
        ring = [(-6 * G, -6 * G, 6 * G, -4 * G), (-6 * G, 4 * G, 6 * G, 6 * G),
                (-6 * G, -6 * G, -4 * G, 6 * G), (4 * G, -6 * G, 6 * G, 6 * G)]
        self.assertIsNone(self.route(p(0, 0), p(20, 0), grid=G, bodies=ring, margin_steps=10))
        del box


if __name__ == "__main__":
    unittest.main()
