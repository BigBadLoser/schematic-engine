"""Hub blocks step 2: label shapes, label writing, the one-label pin, the cut-net ERC exemption and the switch's routing."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend.schematic import NetIntent, PinEndpoint, SchematicIntent, SymbolIntent
from backend.schematic import label_columns as columns
from backend.schematic.direct_workflow import DirectWorkflow
from backend.schematic.kicad_geometry import measured_scene_from_kicad
from backend.schematic.layout_iteration import LayoutPolicy
from backend.schematic.presentation_geometry import GeometryKind, justified_label_bounds


class ShapeTests(unittest.TestCase):
    def test_the_design_example(self):
        """CAN_TX: bidirectional on the module, input on both transceivers: output in the module block, input in theirs."""
        self.assertEqual(columns.label_shape(["bidirectional"], ["input", "input"]), "output")
        self.assertEqual(columns.label_shape(["input"], ["bidirectional", "input"]), "input")

    def test_both_sides_drive(self):
        self.assertEqual(columns.label_shape(["output"], ["bidirectional"]), "bidirectional")

    def test_all_passive(self):
        self.assertEqual(columns.label_shape(["passive", "passive"], ["passive"]), "passive")
        self.assertEqual(columns.label_shape([], []), "passive")

    def test_drivers_override(self):
        self.assertEqual(columns.label_shape(["input"], ["input"], inside_drives=True), "output")

    def test_tri_state_and_power_out_drive(self):
        self.assertEqual(columns.label_shape(["tri_state"], ["input"]), "output")
        self.assertEqual(columns.label_shape(["input"], ["power_out"]), "input")


class WritingTests(unittest.TestCase):
    def test_rotation_and_justify_run_away_from_the_pin(self):
        self.assertEqual([columns.heading_rotation(h) for h in ((1, 0), (0, -1), (-1, 0), (0, 1))], [0, 90, 180, 270])
        self.assertEqual(columns.label_justify(180, "label"), "right bottom")
        self.assertEqual(columns.label_justify(90, "label"), "left bottom")
        self.assertEqual(columns.label_justify(0, "global_label"), "left")
        self.assertEqual(columns.label_justify(270, "global_label"), "right")

    def test_label_pin_is_on_the_part_with_most_pins(self):
        self.assertEqual(columns.label_pin(["R1.1", "J1.A6", "J1.B6"], {"R1": 2, "J1": 16}), "J1.A6")
        self.assertEqual(columns.label_pin(["R1.1", "R2.2"], {"R1": 2, "R2": 2}), "R1.1")

    def test_one_label_nets_are_cut_label_nets_with_several_pins(self):
        intent = SchematicIntent(
            symbols=(SymbolIntent("J1", "L", "J", "j"), SymbolIntent("R1", "L", "R", "r"),
                     SymbolIntent("#FLG1", "power", "PWR_FLAG", "PWR_FLAG", authoring_auxiliary=True)),
            nets=(NetIntent("D", (PinEndpoint("J1", "1"), PinEndpoint("J1", "2")), routing="label", expose_label=True),
                  NetIntent("E", (PinEndpoint("J1", "3"), PinEndpoint("#FLG1", "1")), routing="label", expose_label=True),
                  NetIntent("F", (PinEndpoint("J1", "4"), PinEndpoint("R1", "1")), routing="label")),
        )
        self.assertEqual(columns.one_label_nets(intent, {"#FLG1"}), {"D"})


class MeasuredLabelTests(unittest.TestCase):
    """A justified local label is measured running away from its anchor; one with no justify stays centred."""

    def sheet(self, body: str) -> Path:
        directory = Path(tempfile.mkdtemp())
        path = directory / "t.kicad_sch"
        path.write_text('(kicad_sch (version 20231120) (generator "t") (paper "A4") (lib_symbols)\n' + body + "\n)\n",
                        encoding="utf-8")
        return path

    def label_box(self, body: str):
        scene, _notes = measured_scene_from_kicad(self.sheet(body))
        return next(item.bounds for item in scene.items if item.kind == GeometryKind.NET_LABEL)

    def test_left_running(self):
        box = self.label_box('(label "NET" (at 90 60 180) (effects (font (size 1.524 1.524)) (justify right bottom)) (uuid "a"))')
        self.assertAlmostEqual(box.right, 90.0)
        self.assertLess(box.left, 90.0)

    def test_upward(self):
        box = self.label_box('(label "NET" (at 100 70 90) (effects (font (size 1.524 1.524)) (justify left bottom)) (uuid "a"))')
        self.assertAlmostEqual(box.bottom, 70.0)
        self.assertLess(box.right, 100.5)

    def test_unjustified_is_centred(self):
        box = self.label_box('(label "NET" (at 150 50 0) (effects (font (size 1.524 1.524))) (uuid "a"))')
        self.assertAlmostEqual((box.left + box.right) / 2, 150.0)

    def test_justified_bounds_tile_at_the_pin_pitch(self):
        boxes = [justified_label_bounds(10.0, 10.0 + 2.54 * i, 8.0, 1.524, (-1.0, 0.0)) for i in range(3)]
        for upper, lower in zip(boxes, boxes[1:]):
            self.assertLessEqual(upper.bottom, lower.top)


def erc_payload(*violations):
    return {
        "verdict": "FAIL",
        "metadata": {"violations": list(violations), "violation_count": len(violations),
                     "summary": {"error": sum(v["severity"] == "error" for v in violations)}},
        "findings": [{"severity": v["severity"], "description": v["description"]} for v in violations],
    }


def not_driven(reference: str, pin: str) -> dict:
    return {"type": "pin_not_driven", "severity": "error", "description": "Input pin not driven by any Output pins",
            "items": [{"description": f"Symbol {reference} Pin {pin} [D, Input, Line]"}]}


class ErcExemptionTests(unittest.TestCase):
    intent = SchematicIntent(
        symbols=(SymbolIntent("U1", "L", "U", "u"), SymbolIntent("R1", "L", "R", "r")),
        nets=(NetIntent("CAN_TX", (PinEndpoint("U1", "1"),), routing="label", expose_label=True, outside_pin_types=("output",)),
              NetIntent("EN", (PinEndpoint("U1", "2"), PinEndpoint("R1", "1")))),
    )

    def test_input_not_driven_on_a_cut_net_is_set_aside_and_listed(self):
        payload, exempted = columns.exempt_cut_inputs(erc_payload(not_driven("U1", "1")), self.intent)
        self.assertEqual(exempted[0]["pins"], ["U1.1"])
        self.assertEqual(exempted[0]["nets"], ["CAN_TX"])
        self.assertEqual(payload["metadata"]["summary"], {})
        self.assertEqual(payload["findings"], [])
        self.assertEqual(payload["verdict"], "PASS")
        self.assertEqual(payload["hub_blocks_exempted"], exempted)
        DirectWorkflow._assert_erc_has_no_errors(payload)

    def test_input_not_driven_on_an_inner_net_still_fails(self):
        payload, exempted = columns.exempt_cut_inputs(erc_payload(not_driven("U1", "1"), not_driven("U1", "2")), self.intent)
        self.assertEqual(len(exempted), 1)
        with self.assertRaises(RuntimeError):
            DirectWorkflow._assert_erc_has_no_errors(payload)

    def test_other_errors_on_a_cut_net_still_fail(self):
        other = {**not_driven("U1", "1"), "type": "pin_to_pin"}
        payload, exempted = columns.exempt_cut_inputs(erc_payload(other), self.intent)
        self.assertEqual(exempted, [])
        with self.assertRaises(RuntimeError):
            DirectWorkflow._assert_erc_has_no_errors(payload)

    def test_no_cut_no_change(self):
        plain = SchematicIntent(symbols=self.intent.symbols, nets=(NetIntent("CAN_TX", (PinEndpoint("U1", "1"),), routing="label"),))
        payload = erc_payload(not_driven("U1", "1"))
        self.assertIs(columns.exempt_cut_inputs(payload, plain)[0], payload)


def hub_intent():
    flag = SymbolIntent("#FLG1", "power", "PWR_FLAG", "PWR_FLAG", role="power_source", authoring_auxiliary=True)
    return SchematicIntent(
        symbols=(SymbolIntent("J1", "L", "J", "j"), SymbolIntent("R1", "L", "R", "r"), flag),
        nets=(
            NetIntent("D+", (PinEndpoint("J1", "1"), PinEndpoint("R1", "1")), routing="label",
                      scope="global", expose_label=True, outside_pin_types=("bidirectional",)),
            NetIntent("RAW", (PinEndpoint("R1", "2"), PinEndpoint("#FLG1", "1")), routing="label", scope="global",
                      expose_label=True, drivers=(PinEndpoint("#FLG1", "1"),)),
        ),
    )


def route(intent, env: str):
    with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {columns.HUB_BLOCKS_ENV: env}):
        root = Path(directory)
        workflow = object.__new__(DirectWorkflow)
        workflow._artifact_root = root
        workflow._write = Mock(side_effect=lambda _r, _f, name, args: (
            {"attached": [{"reference": "#FLG1"}], "unplaced": []} if name == "sch_attach_power_flags" else {"status": "OK"}))
        workflow._assert_authoring_result = Mock()
        workflow._bring_flags_within_reach = Mock(return_value=[])
        workflow._layout_policy = LayoutPolicy.tight()
        workflow._route_semantic_nets(root, root / "unused.kicad_sch", intent)
        return [(call.args[2], call.args[3]) for call in workflow._write.call_args_list]


class RoutingSwitchTests(unittest.TestCase):
    def test_off_labels_every_pin_as_before(self):
        calls = route(hub_intent(), "")
        self.assertEqual([name for name, _ in calls if "label" in name], ["sch_add_pin_net_labels", "sch_add_pin_net_labels"])
        self.assertNotIn("sch_attach_power_flags", [name for name, _ in calls])

    def test_on_one_call_one_label_flag_rides_and_the_net_is_wired_inside(self):
        calls = route(hub_intent(), "1")
        names = [name for name, _ in calls]
        self.assertNotIn("sch_add_pin_net_labels", names)
        self.assertEqual(names.count("sch_add_label_columns"), 1)
        args = dict(calls)["sch_add_label_columns"]
        by_net = {entry["net"]: entry for entry in args["nets"]}
        self.assertTrue(by_net["D+"]["one_label"])
        self.assertEqual(by_net["RAW"]["pins"], ["R1.2"])          # the flag is no label pin
        self.assertEqual(args["ignore_references"], ["#FLG1"])
        self.assertEqual(dict(calls)["sch_attach_power_flags"], {"flags": [{"reference": "#FLG1", "hosts": ["R1.2"]}]})
        routed = dict(calls)["sch_route_relation_connection"]["connections"]
        self.assertTrue(routed and all(item["net"] == "D+" for item in routed))


if __name__ == "__main__":
    unittest.main()


class GateSheetTests(unittest.TestCase):
    def test_a_lone_label_on_a_sheet_without_hub_keeps_todays_label(self):
        """A one-pin label net that is not cut (a sheet's own label), on a sheet whose server reports no hub, is labelled as
        before even with the switch on (the gate sheets have such nets)."""
        intent = SchematicIntent(symbols=(SymbolIntent("J5", "L", "J", "j"),),
                                 nets=(NetIntent("OE", (PinEndpoint("J5", "1"),), routing="label", scope="global"),))
        calls = route(intent, "1")
        self.assertEqual([name for name, _ in calls if "label" in name], ["sch_add_pin_net_labels"])
