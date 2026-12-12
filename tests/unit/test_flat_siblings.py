"""Rule 4 of docs/specs/flat-main-row.md (step 5): two short sibling branches fed by one net stand side by side
(``ladder_lines.sibling_join``, ``KICAD_AI_FLAT_SIBLINGS=1``, off by default).

With the switch unset or ``0`` every plan is today's (the golden tests of ``test_flat_rows``, ``test_flat_lines`` and
``test_rail_symbols`` hold that); here: the rule on small hand-made circuits, and on the fixtures the one plan it changes.
"""
from __future__ import annotations

import json
import os
import unittest
from unittest import mock

from backend.schematic import ladder_fixture, ladder_lines
from backend.schematic.ladder_lines import FLAT_SIBLINGS_ENV, line_report, roles_from_json, sibling_join
from backend.schematic.ladder_plan import plan_and_layout
from backend.schematic.placement_refinement import Connection
from tests.unit import test_ladder_layout as layout_tests

from test_flat_rows import FIXTURES, variants

Roles, horizontal = layout_tests.Roles, layout_tests.horizontal
SIBLING_SHEETS = {"opamp"}           # the fixtures rule 4 fires on


def roles_of(chains, rails=None):
    return Roles(rails or {}, (), chains, {}, {}, {}, (), ())


def fan(lengths):
    """RS feeds one branch per entry of ``lengths`` on net ``in``; branch ``n`` is a series of that many parts."""
    names = [chr(ord("p") + i) for i in range(len(lengths))]
    symbols = [horizontal("RS")]
    nets = [Connection("in", (("RS", "2"), *((f"R{n}1", "1") for n in names)))]
    chains = {"s": ("RS",)}
    for n, count in zip(names, lengths):
        refs = [f"R{n}{i}" for i in range(1, count + 1)]
        symbols += [horizontal(ref) for ref in refs]
        nets += [Connection(f"m{n}{i}", ((a, "2"), (b, "1"))) for i, (a, b) in enumerate(zip(refs, refs[1:]))]
        chains[n] = tuple(refs)
    return symbols, nets, roles_of(chains)


def plan(symbols, nets, roles, setting):
    with mock.patch.dict(os.environ, {FLAT_SIBLINGS_ENV: setting}):
        found, _placed = plan_and_layout(symbols, nets, roles, text_widths={}, partial=True)
    return found


class SiblingJoinTests(unittest.TestCase):
    def test_the_shorter_branch_follows_the_fork_and_the_longer_stands_beside_it(self):
        symbols, nets, roles = fan([3, 2])
        rows = line_report(symbols, nets, roles).graph.rows
        self.assertEqual(rows, [["s", "p"], ["q"]])
        join = sibling_join(symbols, nets, roles, rows)
        self.assertEqual(join.rows, (("s", "q"), ("p",)))
        self.assertEqual((join.line_row, join.far_row, join.line_part, join.far_part), (0, 1, "RS", "Rp1"))

    def test_when_the_shorter_branch_already_follows_the_fork_only_the_join_is_new(self):
        symbols, nets, roles = fan([2, 3])
        join = sibling_join(symbols, nets, roles, line_report(symbols, nets, roles).graph.rows)
        self.assertEqual(join.rows, (("s", "p"), ("q",)))
        self.assertEqual((join.line_part, join.far_part), ("RS", "Rq1"))

    def test_three_branches_stay_stacked(self):
        symbols, nets, roles = fan([2, 2, 3])
        self.assertIsNone(sibling_join(symbols, nets, roles, line_report(symbols, nets, roles).graph.rows))

    def test_a_line_wider_than_the_limit_stays_stacked(self):
        symbols, nets, roles = fan([3, 2])
        rows = line_report(symbols, nets, roles).graph.rows
        with mock.patch.object(ladder_lines, "LINE_WIDTH_MM", 20.0):
            self.assertIsNone(sibling_join(symbols, nets, roles, rows))

    def test_groups_that_do_not_hold_the_branches_as_found_are_left_alone(self):
        symbols, nets, roles = fan([3, 2])
        self.assertIsNone(sibling_join(symbols, nets, roles, [["s"], ["p"], ["q"]]))

    def test_branches_joined_only_by_a_net_drawn_as_power_symbols_do_not_join(self):
        symbols, nets, roles = fan([3, 2])
        nets = [Connection("in", nets[0].pins, style="power"), *nets[1:]]
        self.assertIsNone(sibling_join(symbols, nets, roles, [["s", "p"], ["q"]]))


class SwitchTests(unittest.TestCase):
    def test_off_the_branches_stack_and_on_they_form_one_line(self):
        symbols, nets, roles = fan([3, 2])
        for setting in ("0",):
            with self.subTest(setting=setting):
                before = plan(symbols, nets, roles, setting)
                self.assertEqual(before.lines, ())
                self.assertEqual(before.sequence, (("RS", "Rp1", "Rp2", "Rp3"), ("Rq1", "Rq2")))
        for setting in ("", "1"):
            after = plan(symbols, nets, roles, setting)
            self.assertEqual(after.sequence, (("RS", "Rq1", "Rq2"), ("Rp1", "Rp2", "Rp3")))
        self.assertEqual(len(after.lines), 1)
        line = after.lines[0]
        self.assertEqual([set(parts) for parts in line.parts], [{"RS", "Rq1", "Rq2"}, {"Rp1", "Rp2", "Rp3"}])
        rows = {row.name: row for row in after.rows}
        self.assertIn("RS", rows[line.level[0]].order)
        self.assertIn("Rp1", rows[line.level[1]].order)
        self.assertIsNone(rows[line.groups[1][0]].above)       # across, not under

    def test_on_the_far_branch_stands_right_of_the_line_and_level_with_it(self):
        symbols, nets, roles = fan([3, 2])
        with mock.patch.dict(os.environ, {FLAT_SIBLINGS_ENV: "1"}):
            _plan, placed = plan_and_layout(symbols, nets, roles, text_widths={}, partial=True)
        self.assertGreater(placed["Rp1"].position[0], max(placed[ref].position[0] for ref in ("RS", "Rq1", "Rq2")))
        self.assertEqual(placed["Rp1"].position[1], placed["RS"].position[1])


class FixtureTests(unittest.TestCase):
    def test_on_the_fixtures_only_the_sibling_sheet_changes(self):
        for path in sorted(FIXTURES.glob("*.json")):
            fixture = ladder_fixture.load_fixture(path)
            roles = roles_from_json(fixture.roles)
            for key, (nets, backbones) in variants(fixture, roles).items():
                found = {}
                for setting in ("0", "1"):
                    with mock.patch.dict(os.environ, {FLAT_SIBLINGS_ENV: setting}):
                        made, _placed = plan_and_layout(fixture.symbols, nets, roles, text_widths=fixture.text_widths,
                                                        gap_mm=fixture.gap_mm, slot_pitch_mm=fixture.slot_pitch_mm,
                                                        partial=True, backbones=backbones)
                    found[setting] = json.dumps(made.to_json(), sort_keys=True)
                with self.subTest(fixture=path.stem, variant=key):
                    self.assertEqual(found["0"] != found["1"], path.stem in SIBLING_SHEETS)

    def test_the_op_amp_demo_reads_source_then_the_short_stage_then_the_long_one(self):
        fixture = ladder_fixture.load_fixture(FIXTURES / "opamp.json")
        roles = roles_from_json(fixture.roles)
        nets, _backbones = variants(fixture, roles)["power_rails"]
        with mock.patch.dict(os.environ, {FLAT_SIBLINGS_ENV: "1"}):
            made, _placed = plan_and_layout(fixture.symbols, nets, roles, text_widths=fixture.text_widths,
                                            gap_mm=fixture.gap_mm, slot_pitch_mm=fixture.slot_pitch_mm, partial=True)
        self.assertEqual(made.sequence[:2], (("V3", "R2", "U1"), ("C1", "Q1", "C2")))
        self.assertEqual(len(made.lines), 1)


if __name__ == "__main__":
    unittest.main()
