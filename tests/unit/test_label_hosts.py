"""A part hung on a net drawn with labels stands at its host's pin, joined to it by a short wire that carries one label
(``ladder_lines.label_hosts``, ``KICAD_AI_LABEL_HOSTS=1``, off by default; docs/specs/flat-main-row.md, question 5).

The planner half is tested on small hand-made plans and on the ladder fixtures (the rule fires on pmod_hv's two output
rails only); the build half on how the placement file carries the group (``planned_wires.nets_for_drawing``) and how the
build reads it (``DirectWorkflow._label_host_group``).
"""
from __future__ import annotations

import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from backend.schematic import ladder_fixture
from backend.schematic.direct_workflow import DirectWorkflow
from backend.schematic.intent import NetIntent, PinEndpoint
from backend.schematic.ladder_lines import (
    LABEL_HOSTS_ENV, LABEL_PART_SUFFIX, back_runs, label_hosts, label_hosts_on, roles_from_json, split_label_hosts,
    without_wire,
)
from backend.schematic.ladder_plan import Hang, plan_and_layout
from backend.schematic.placement_refinement import Connection
from backend.schematic.planned_wires import nets_for_drawing
from tests.unit import test_rail_symbols as rails

FLAT = rails.FLAT
FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "ladder"


class LabelHostTests(unittest.TestCase):
    def setUp(self):
        self.symbols = [rails.connector("J1"), rails.horizontal("L1"), rails.converter("U1"), rails.vertical("C1"),
                        rails.vertical("C2")]

    def plan(self, *hangs):
        return rails.plan_of([("J1", "L1", "U1")], hangs=hangs)

    def test_the_hung_part_stays_wired_to_the_pin_it_serves(self):
        plan = self.plan(Hang("C1", "out", "U1.OUT", "below", FLAT, 0))
        nets = without_wire([Connection("out", (("J1", "2"), ("C1", "1"), ("U1", "OUT")))], ("out",))
        self.assertEqual(label_hosts(plan, self.symbols, nets, ("out",)), {"out": (("U1", "OUT"), ("C1", "1"))})

    def test_several_parts_hung_from_one_pin_join_one_group(self):
        plan = self.plan(Hang("C1", "out", "U1.OUT", "below", FLAT, 0), Hang("C2", "out", "U1.OUT", "below", FLAT, 1))
        nets = [Connection("out", (("J1", "2"), ("C2", "1"), ("C1", "1"), ("U1", "OUT")), style="label")]
        self.assertEqual(label_hosts(plan, self.symbols, nets, ("out",)),
                         {"out": (("U1", "OUT"), ("C2", "1"), ("C1", "1"))})

    def test_a_net_with_no_hung_part_is_left_as_labels(self):
        nets = [Connection("out", (("J1", "2"), ("U1", "OUT")), style="label")]
        self.assertEqual(label_hosts(self.plan(), self.symbols, nets, ("out",)), {})

    def test_parts_serving_two_different_pins_are_left_as_labels(self):
        plan = self.plan(Hang("C1", "out", "U1.OUT", "below", FLAT, 0), Hang("C2", "out", "J1.2", "below", FLAT, 0))
        nets = [Connection("out", (("J1", "2"), ("C1", "1"), ("C2", "1"), ("U1", "OUT")), style="label")]
        self.assertEqual(label_hosts(plan, self.symbols, nets, ("out",)), {})

    def test_a_connector_is_never_the_host(self):
        plan = self.plan(Hang("C1", "out", "J1.2", "below", FLAT, 0))
        nets = [Connection("out", (("J1", "2"), ("C1", "1"), ("U1", "OUT")), style="label")]
        self.assertEqual(label_hosts(plan, self.symbols, nets, ("out",)), {})

    def test_a_host_pin_off_the_net_is_not_used(self):
        plan = self.plan(Hang("C1", "out", "U1.IN", "below", FLAT, 0))
        nets = [Connection("out", (("J1", "2"), ("C1", "1"), ("U1", "OUT")), style="label")]
        self.assertEqual(label_hosts(plan, self.symbols, nets, ("out",)), {})

    def test_a_net_whose_pins_would_all_be_wired_is_left_alone(self):
        plan = self.plan(Hang("C1", "out", "U1.OUT", "below", FLAT, 0))
        nets = [Connection("out", (("C1", "1"), ("U1", "OUT")), style="label")]
        self.assertEqual(label_hosts(plan, self.symbols, nets, ("out",)), {})

    def test_only_the_named_nets_are_read(self):
        plan = self.plan(Hang("C1", "out", "U1.OUT", "below", FLAT, 0))
        nets = [Connection("out", (("J1", "2"), ("C1", "1"), ("U1", "OUT")), style="label")]
        self.assertEqual(label_hosts(plan, self.symbols, nets, ()), {})

    def test_split_gives_the_group_a_wire_and_the_far_pins_labels(self):
        nets = [Connection("out", (("J1", "2"), ("C1", "1"), ("U1", "OUT")), style="label"),
                Connection("in", (("J1", "1"), ("L1", "1")))]
        split = split_label_hosts(nets, {"out": (("U1", "OUT"), ("C1", "1"))})
        self.assertEqual([(n.net, n.pins, n.style) for n in split], [
            ("out", (("U1", "OUT"), ("C1", "1")), "wire"),
            ("out" + LABEL_PART_SUFFIX, (("J1", "2"),), "label"),
            ("in", (("J1", "1"), ("L1", "1")), "wire"),
        ])

    def test_split_with_no_groups_returns_the_nets_as_they_are(self):
        nets = [Connection("out", (("J1", "2"), ("U1", "OUT")), style="label")]
        self.assertEqual(split_label_hosts(nets, {}), nets)


class SwitchTests(unittest.TestCase):
    def test_the_switch_is_on_unless_it_is_zero(self):
        for value, on in ((None, True), ("", True), ("0", False), ("1", True)):
            with mock.patch.dict(os.environ, {}):
                os.environ.pop(LABEL_HOSTS_ENV, None)
                if value is not None:
                    os.environ[LABEL_HOSTS_ENV] = value
                self.assertEqual(label_hosts_on(), on, value)


class BuildTests(unittest.TestCase):
    DOCUMENT = {"wires": {"+X": [{"points": [[0, 0], [0, 5]]}]},
                "wire_tips": {"+X": {"U1.7": [0, 0], "C1.2": [0, 5]}},
                "label_nets": ["+X"], "label_hosts": {"+X": ["U1.7", "C1.2"]}}

    def net(self, routing="label"):
        return NetIntent("+X", (PinEndpoint("J1", "2"), PinEndpoint("U1", "7"), PinEndpoint("C1", "2")), routing=routing)

    def workflow(self, planned):
        workflow = DirectWorkflow.__new__(DirectWorkflow)
        workflow._planned_wires = planned
        return workflow

    def test_the_placement_file_carries_the_group_host_first(self):
        found = nets_for_drawing(self.DOCUMENT)
        self.assertEqual(found["+X"]["label_host"], ["U1.7", "C1.2"])

    def test_without_the_key_no_net_is_marked(self):
        document = {key: value for key, value in self.DOCUMENT.items() if key != "label_hosts"}
        self.assertNotIn("label_host", nets_for_drawing(document)["+X"])

    def test_the_build_reads_the_group_of_a_label_net(self):
        workflow = self.workflow(nets_for_drawing(self.DOCUMENT))
        self.assertEqual(workflow._label_host_group(self.net()), ["U1.7", "C1.2"])

    def test_a_wire_net_or_a_net_without_the_mark_has_no_group(self):
        self.assertEqual(self.workflow(nets_for_drawing(self.DOCUMENT))._label_host_group(self.net("wire")), [])
        unmarked = {key: value for key, value in self.DOCUMENT.items() if key != "label_hosts"}
        self.assertEqual(self.workflow(nets_for_drawing(unmarked))._label_host_group(self.net()), [])
        self.assertEqual(self.workflow(None)._label_host_group(self.net()), [])

    def test_a_group_naming_pins_the_net_does_not_have_is_ignored(self):
        document = dict(self.DOCUMENT, wire_tips={"+X": {"U1.7": [0, 0], "C9.2": [0, 5]}},
                        label_hosts={"+X": ["U1.7", "C9.2"]})
        self.assertEqual(self.workflow(nets_for_drawing(document))._label_host_group(self.net()), [])


class FixtureTests(unittest.TestCase):
    def test_only_the_output_capacitors_of_the_pmod_converter_are_wired_to_their_host(self):
        from tests.unit.test_flat_rows import variants
        for path in sorted(FIXTURES.glob("*.json")):
            fixture = ladder_fixture.load_fixture(path)
            roles = roles_from_json(fixture.roles)
            for key, (nets, backbones) in variants(fixture, roles).items():
                options = dict(text_widths=fixture.text_widths, gap_mm=fixture.gap_mm,
                               slot_pitch_mm=fixture.slot_pitch_mm, partial=True, backbones=backbones)
                plan, _placed = plan_and_layout(fixture.symbols, nets, roles, **options)
                back = back_runs(plan, fixture.symbols, nets, roles)
                found = {}
                if back:
                    labelled = without_wire(nets, back)
                    plan, _placed = plan_and_layout(fixture.symbols, labelled, roles, **options)
                    found = label_hosts(plan, fixture.symbols, labelled, back)
                with self.subTest(fixture=path.stem, variant=key):
                    if path.stem != "pmod_hv":
                        self.assertEqual(found, {})
                        continue
                    hosts = {net: group[0][0] for net, group in found.items()}
                    hung = {net: sorted(ref for ref, _pin in group[1:]) for net, group in found.items()}
                    self.assertEqual(sorted(found), ["+HV", "-HV"])
                    self.assertEqual(set(hosts.values()), {"B1"})
                    self.assertEqual(hung, {"+HV": ["C13"], "-HV": ["C12"]})


if __name__ == "__main__":
    unittest.main()
