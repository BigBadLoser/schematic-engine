"""The finished drawing is moved, whole, inside the frame and clear of the title block (``backend.schematic.page_fit``)."""
from __future__ import annotations

import re
import unittest

from backend.schematic import page_fit
from backend.schematic.kicad_geometry import parse_kicad_sexpr

GRID = 1.27


def sheet(paper: str, wires: list[tuple[float, float, float, float]], texts: list[tuple[str, float, float]] = ()) -> str:
    parts = [f'(kicad_sch (version 20250114) (generator "x") (paper "{paper}")',
             '(lib_symbols (symbol "Lib:R" (pin passive line (at 0 3.81 270) (length 1.27)) (rectangle (start -1 -2) (end 1 2))))']
    for x1, y1, x2, y2 in wires:
        parts.append(f"(wire (pts (xy {x1} {y1}) (xy {x2} {y2})) (stroke (width 0) (type default)) (uuid \"w\"))")
    for text, x, y in texts:
        parts.append(
            f'(text "{text}" (exclude_from_sim no) (at {x} {y} 0) '
            f'(effects (font (size 2 2) (bold yes)) (justify left bottom)) (uuid "t"))'
        )
    parts.append("(sheet_instances (path \"/\" (page \"1\"))))")
    return "\n".join(parts)


def wires_of(content: str) -> list[tuple[float, ...]]:
    doc = parse_kicad_sexpr(content)
    out = []
    for node in doc:
        if isinstance(node, list) and node and node[0] == "wire":
            pts = [p for p in node[1][1:]]
            out.append(tuple(float(v) for p in pts for v in p[1:3]))
    return out


class PageFitTests(unittest.TestCase):
    def test_a_drawing_at_the_top_edge_is_moved_inside_the_frame(self) -> None:
        content = sheet("A4", [(10.16, 8.89, 60.96, 8.89), (10.16, 8.89, 10.16, 40.64)], [("Title", 20.32, 1.27)])
        fitted, plan = page_fit.apply_fit(content)
        box = page_fit.drawing_extent(fitted)
        self.assertGreaterEqual(box.top, page_fit.FRAME_MM + page_fit.CLEAR_MM - 1e-6)
        self.assertGreaterEqual(box.left, page_fit.FRAME_MM + page_fit.CLEAR_MM - 1e-6)
        self.assertTrue(plan.fits)
        self.assertEqual(plan.paper, "A4")

    def test_the_shift_is_rigid_on_the_grid_and_leaves_the_library_alone(self) -> None:
        content = sheet("A4", [(10.16, 8.89, 60.96, 8.89)], [("Title", 20.32, 1.27)])
        fitted, plan = page_fit.apply_fit(content)
        dx, dy = plan.shift
        self.assertAlmostEqual(dx / GRID, round(dx / GRID), places=6)
        self.assertAlmostEqual(dy / GRID, round(dy / GRID), places=6)
        before, after = wires_of(content)[0], wires_of(fitted)[0]
        self.assertEqual([round(b + (dx, dy)[i % 2], 4) for i, b in enumerate(before)], [round(a, 4) for a in after])
        self.assertIn("(at 0 3.81 270)", fitted)                  # a library pin is in the symbol's own frame
        self.assertIn("(start -1 -2) (end 1 2)", fitted)
        self.assertIn(f"(at {page_fit._fmt(20.32 + dx)} {page_fit._fmt(1.27 + dy)} 0)", fitted)

    def test_a_drawing_is_centred_in_the_free_area(self) -> None:
        content = sheet("A4", [(0.0, 0.0, 50.8, 0.0), (0.0, 0.0, 0.0, 25.4)])
        fitted, _ = page_fit.apply_fit(content)
        box = page_fit.drawing_extent(fitted)
        area, _others, _block = page_fit._regions("A4")
        self.assertLess(abs((box.left + box.right) / 2 - (area.left + area.right) / 2), GRID)
        self.assertLess(abs((box.top + box.bottom) / 2 - (area.top + area.bottom) / 2), GRID)

    def test_a_drawing_that_would_meet_the_title_block_goes_above_it(self) -> None:
        # wide and tall enough that centring it would put its corner on the title block
        content = sheet("A4", [(0.0, 0.0, 260.0, 0.0), (0.0, 0.0, 0.0, 120.0)])
        fitted, plan = page_fit.apply_fit(content)
        box = page_fit.drawing_extent(fitted)
        _area, _others, block = page_fit._regions("A4")
        self.assertTrue(plan.fits)
        self.assertFalse(box.overlaps(block))

    def test_a_drawing_too_large_for_the_paper_takes_the_next_size(self) -> None:
        content = sheet("A4", [(0.0, 0.0, 300.0, 0.0), (0.0, 0.0, 0.0, 100.0)])
        fitted, plan = page_fit.apply_fit(content)
        self.assertEqual(plan.paper, "A3")
        self.assertEqual(plan.grown_from, "A4")
        self.assertEqual(page_fit.paper_of(fitted), "A3")
        box = page_fit.drawing_extent(fitted)
        self.assertGreaterEqual(box.left, page_fit.FRAME_MM)

    def test_a_sheet_grown_for_an_edge_goes_back_to_the_smallest_paper_that_holds_it(self) -> None:
        content = sheet("A0", [(0.0, 0.0, 80.0, 0.0), (0.0, 0.0, 0.0, 40.0)])
        fitted, plan = page_fit.apply_fit(content)
        self.assertEqual(page_fit.paper_of(fitted), "A4")

    def test_a_drawing_that_fits_nowhere_is_left_as_it_is(self) -> None:
        content = sheet("A4", [(0.0, 0.0, 1300.0, 0.0)])
        fitted, plan = page_fit.apply_fit(content)
        self.assertFalse(plan.fits)
        self.assertEqual(fitted, content)

    def test_the_caption_counts_towards_the_extent(self) -> None:
        with_caption = page_fit.drawing_extent(sheet("A4", [(10.0, 10.0, 20.0, 10.0)], [("Caption", 10.0, 2.0)]))
        without = page_fit.drawing_extent(sheet("A4", [(10.0, 10.0, 20.0, 10.0)]))
        self.assertLess(with_caption.top, 2.0)
        self.assertEqual(without.top, 10.0)

    def test_fitting_twice_changes_nothing(self) -> None:
        once, _ = page_fit.apply_fit(sheet("A4", [(1.0, 1.0, 60.0, 1.0)], [("Title", 5.0, 1.27)]))
        twice, plan = page_fit.apply_fit(once)
        self.assertEqual(plan.shift, (0.0, 0.0))
        self.assertEqual(once, twice)

    def test_no_circuit_names_in_the_module(self) -> None:
        source = page_fit.__file__
        with open(source, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIsNone(re.search(r"bms|ampac|buck|lm317|opamp", text, re.I))


if __name__ == "__main__":
    unittest.main()
