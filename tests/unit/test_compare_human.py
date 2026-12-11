import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "ci"))
import compare_human as ch  # noqa: E402


class PitchAndNeighbourTest(unittest.TestCase):
    def test_pitch_of_parts_hanging_from_one_rail(self):
        rail = [((0.0, 0.0), (40.0, 0.0))]
        parts = {"C1": ((5.0, 0.0), (5.0, 7.62)), "C2": ((15.0, 0.0), (15.0, 7.62)), "C3": ((22.0, 0.0), (22.0, 7.62)),
                 "R1": ((30.0, 0.0), (30.0, -7.62))}          # R1 hangs on the other side: not a neighbour of the others
        self.assertEqual(ch.hang_pitches(parts, rail), [10.0, 7.0])

    def test_pitch_through_a_drop_wire(self):
        segments = [((0.0, 0.0), (20.0, 0.0)), ((5.0, 0.0), (5.0, 5.0)), ((12.0, 0.0), (12.0, 5.0))]
        parts = {"C1": ((5.0, 5.0), (5.0, 12.0)), "C2": ((12.0, 5.0), (12.0, 12.0))}
        self.assertEqual(ch.hang_pitches(parts, segments), [7.0])

    def test_no_pitch_for_horizontal_or_loose_parts(self):
        rail = [((0.0, 0.0), (40.0, 0.0))]
        parts = {"R1": ((5.0, 0.0), (10.0, 0.0)), "C1": ((20.0, 3.0), (20.0, 9.0))}
        self.assertEqual(ch.hang_pitches(parts, rail), [])

    def test_nearest_neighbour(self):
        median, smallest = ch.nearest_neighbour({"A": (0.0, 0.0), "B": (3.0, 4.0), "C": (13.0, 4.0)})
        self.assertEqual((median, smallest), (5.0, 5.0))      # nearest: A 5, B 5, C 10
        self.assertEqual(ch.nearest_neighbour({"A": (0.0, 0.0)}), (None, None))


if __name__ == "__main__":
    unittest.main()
