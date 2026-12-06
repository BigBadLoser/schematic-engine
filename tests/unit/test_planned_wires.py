"""The solver's planned wires drawn as planned (``backend.schematic.planned_wires``), with the router as the fallback."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from unittest.mock import Mock

from backend.schematic import NetIntent, PinEndpoint, SchematicIntent, SymbolIntent, planned_wires
from backend.schematic.direct_workflow import DirectWorkflow
from backend.schematic.presentation_geometry import Bounds, GeometryItem, GeometryKind as K, GeometryScene

SHIFT = (12.7, 7.62)     # the solver's frame to the sheet: what the build must find from the pin tips


def resistor(reference: str, x: float, y: float) -> list[GeometryItem]:
    """A horizontal two-pin part: body from x+2 to x+6, pin 1's tip at x, pin 2's at x+8, all at height y."""
    return [
        GeometryItem(f"{reference}:graphic", K.BODY, reference, Bounds(x + 2, y - 1, x + 6, y + 1)),
        GeometryItem(f"{reference}.1:terminal", K.PIN_ENDPOINT, reference, Bounds(x, y, x, y)),
        GeometryItem(f"{reference}.1:stroke", K.PIN_STROKE, reference, Bounds(x, y, x + 2, y)),
        GeometryItem(f"{reference}.2:terminal", K.PIN_ENDPOINT, reference, Bounds(x + 8, y, x + 8, y)),
        GeometryItem(f"{reference}.2:stroke", K.PIN_STROKE, reference, Bounds(x + 6, y, x + 8, y)),
    ]


def sheet(*parts: list[GeometryItem]) -> planned_wires.SheetView:
    return planned_wires.sheet_view(GeometryScene(tuple(item for part in parts for item in part)))


def solver_frame(*points: tuple[float, float]) -> list[tuple[float, float]]:
    return [(x - SHIFT[0], y - SHIFT[1]) for x, y in points]


def net(tips: dict[str, tuple[float, float]], *routes: list[tuple[float, float]]) -> dict:
    return {"tips": {t: solver_frame(p)[0] for t, p in tips.items()}, "routes": [solver_frame(*r) for r in routes]}


class TipMatchingTests(unittest.TestCase):
    def test_the_translation_is_the_one_the_pin_tips_share(self):
        view = sheet(resistor("R1", 20, 30), resistor("R2", 40, 30))
        planned = {"A": {"R1.2": solver_frame((28, 30))[0], "R2.1": solver_frame((40, 30))[0]}}
        translation, rejected = planned_wires.derive_translation(planned, view.pins)
        self.assertAlmostEqual(translation[0], SHIFT[0])
        self.assertAlmostEqual(translation[1], SHIFT[1])
        self.assertEqual(rejected, {})

    def test_a_part_moved_after_the_solve_sends_its_net_back(self):
        view = sheet(resistor("R1", 20, 30), resistor("R2", 40, 30), resistor("R3", 60, 30))
        planned = {
            "A": {"R1.2": solver_frame((28, 30))[0], "R2.1": solver_frame((40, 30))[0]},
            "B": {"R2.2": solver_frame((48, 30))[0], "R3.1": solver_frame((60 - 2.54, 30))[0]},   # R3 moved since
        }
        translation, rejected = planned_wires.derive_translation(planned, view.pins)
        self.assertAlmostEqual(translation[0], SHIFT[0])
        self.assertEqual(sorted(rejected), ["B"])
        self.assertTrue(rejected["B"].startswith("tip_mismatch:R3.1"), rejected["B"])

    def test_a_pin_the_sheet_does_not_have_is_a_reason(self):
        view = sheet(resistor("R1", 20, 30))
        planned = {"A": {"R1.2": solver_frame((28, 30))[0], "R9.1": (0.0, 0.0)}}
        _translation, rejected = planned_wires.derive_translation(planned, view.pins)
        self.assertEqual(rejected, {"A": "pin_not_on_sheet:R9.1"})


class ShapingTests(unittest.TestCase):
    def test_segments_are_cut_where_a_pin_or_a_branch_meets_their_interior(self):
        # a trunk passes over R2.1's tip (no drop), and a drop lands in the trunk's middle
        tips = {"R1.2": (28.0, 30.0), "R2.1": (40.0, 30.0), "R3.1": (34.0, 40.0)}
        routes = [[(28.0, 30.0), (46.0, 30.0)], [(34.0, 40.0), (34.0, 30.0)]]
        segments, problem = planned_wires.net_segments(routes, (0.0, 0.0), tips)
        self.assertIsNone(problem)
        ends = {e for s in segments for e in s}
        self.assertIn((40.0, 30.0), ends)
        self.assertIn((34.0, 30.0), ends)
        self.assertEqual(round(sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in segments), 6), 28.0)

    def test_off_grid_points_are_kept_as_planned(self):
        tips = {"R1.2": (28.0, 30.0), "R2.1": (40.0, 31.905)}
        routes = [[(28.0, 30.0), (33.0, 30.0), (33.0, 31.905), (40.0, 31.905)]]
        segments, problem = planned_wires.net_segments(routes, (0.0, 0.0), tips)
        self.assertIsNone(problem)
        self.assertIn(((33.0, 31.905), (40.0, 31.905)), segments)

    def test_pieces_that_do_not_join_are_not_a_wire(self):
        tips = {"R1.2": (28.0, 30.0), "R2.1": (40.0, 30.0)}
        _segments, problem = planned_wires.net_segments([[(28.0, 30.0), (30.0, 30.0)], [(38.0, 30.0), (40.0, 30.0)]],
                                                        (0.0, 0.0), tips)
        self.assertEqual(problem, "disconnected")


class ValidationTests(unittest.TestCase):
    def test_a_clean_plan_is_drawn(self):
        view = sheet(resistor("R1", 20, 30), resistor("R2", 40, 30))
        drawing = planned_wires.plan_drawing({"A": net({"R1.2": (28, 30), "R2.1": (40, 30)}, [(28, 30), (40, 30)])}, view)
        self.assertEqual(drawing.rejected, {})
        self.assertEqual(drawing.accepted["A"], [((28.0, 30.0), (40.0, 30.0))])

    def test_a_plan_through_a_body_is_rejected_with_the_reason(self):
        # R1.1 to R3.1 straight along the row runs through R2's body
        view = sheet(resistor("R1", 20, 30), resistor("R2", 40, 30), resistor("R3", 60, 30))
        drawing = planned_wires.plan_drawing({
            "A": net({"R1.2": (28, 30), "R3.1": (60, 30)}, [(28, 30), (60, 30)]),
        }, view)
        self.assertEqual(drawing.accepted, {})
        self.assertTrue(drawing.rejected["A"].startswith(("body:R2", "foreign_pin:R2")), drawing.rejected["A"])

    def test_a_plan_touching_another_planned_net_is_rejected(self):
        view = sheet(resistor("R1", 20, 30), resistor("R2", 40, 30), resistor("R3", 20, 50), resistor("R4", 40, 50))
        drawing = planned_wires.plan_drawing({
            "A": net({"R1.2": (28, 30), "R2.1": (40, 30)}, [(28, 30), (34, 30), (34, 40), (40, 40), (40, 30)]),
            "B": net({"R3.2": (28, 50), "R4.1": (40, 50)}, [(28, 50), (34, 50), (34, 40)], [(34, 40), (40, 40), (40, 50)]),
        }, view)
        self.assertIn("A", drawing.accepted)
        self.assertTrue(drawing.rejected["B"].startswith("conductor:"), drawing.rejected)

    def test_a_lead_leaving_its_own_pin_outward_may_touch_its_body_but_not_cross_back(self):
        view = sheet(resistor("R1", 20, 30), resistor("R2", 40, 30))
        back = planned_wires.plan_drawing({
            "A": net({"R1.1": (20, 30), "R2.1": (40, 30)}, [(20, 30), (24, 30), (24, 35), (40, 35), (40, 30)]),
        }, view)
        self.assertTrue(back.rejected["A"].startswith("body:R1"), back.rejected)

    def test_two_nets_a_thousandth_of_a_millimetre_apart_are_one_line_and_rejected(self):
        view = sheet(resistor("R1", 20, 30), resistor("R2", 40, 30), resistor("R3", 20, 50), resistor("R4", 40, 50))
        drawing = planned_wires.plan_drawing({
            "A": net({"R1.2": (28, 30), "R2.1": (40, 30)}, [(28, 30), (34, 30), (34, 40), (40, 40), (40, 30)]),
            "B": net({"R3.2": (28, 50), "R4.1": (40, 50)}, [(28, 50), (34.001, 50), (34.001, 35), (36, 35), (36, 50)],
                     [(36, 50), (40, 50)]),
        }, view)
        self.assertTrue(drawing.rejected["B"].startswith("conductor:"), drawing.rejected)

    def test_a_net_near_a_pin_that_needs_terminal_room_goes_to_the_router(self):
        view = sheet(resistor("R1", 20, 30), resistor("R2", 40, 30))
        given = {"A": net({"R1.2": (28, 30), "R2.1": (40, 30)}, [(28, 30), (40, 30)])}
        drawing = planned_wires.plan_drawing(given, view, keep_clear=[((34.0, 33.0), "U1.4")])
        self.assertEqual(drawing.rejected, {"A": "terminal_room:U1.4"})
        far = planned_wires.plan_drawing(given, view, keep_clear=[((34.0, 45.0), "U1.4")])
        self.assertIn("A", far.accepted)

    def test_estimated_text_only_warns(self):
        parts = resistor("R1", 20, 30) + resistor("R2", 40, 30) + [
            GeometryItem("R2:field:Value", K.VALUE, "R2", Bounds(33, 29, 36, 31), measurement="estimated"),
        ]
        view = planned_wires.sheet_view(GeometryScene(tuple(parts)))
        drawing = planned_wires.plan_drawing({"A": net({"R1.2": (28, 30), "R2.1": (40, 30)}, [(28, 30), (40, 30)])}, view)
        self.assertIn("A", drawing.accepted)
        self.assertEqual(len(drawing.warnings), 1)


class StraightTrunkTests(unittest.TestCase):
    TIPS = {"R1.2": (28.0, 30.0), "R2.1": (40.0, 30.0), "R3.1": (30.0, 38.0)}

    def test_the_row_of_two_tips_is_the_trunk_and_the_third_drops_to_it(self):
        routes = planned_wires.straight_trunk(self.TIPS)
        self.assertEqual(routes, [[(28.0, 30.0), (40.0, 30.0)], [(30.0, 30.0), (30.0, 38.0)]])

    def test_no_shape_without_a_row_of_two_or_with_a_tie(self):
        self.assertIsNone(planned_wires.straight_trunk({"A.1": (0.0, 0.0), "B.1": (5.0, 5.0), "C.1": (9.0, 9.0)}))
        self.assertIsNone(planned_wires.straight_trunk({"A.1": (0.0, 0.0), "B.1": (5.0, 0.0), "C.1": (9.0, 4.0), "D.1": (12.0, 4.0)}))
        self.assertIsNone(planned_wires.straight_trunk({"A.1": (0.0, 0.0), "B.1": (5.0, 0.0)}))

    def test_price_counts_length_crossings_and_corners(self):
        wire = [((0.0, 0.0), (10.0, 0.0))]
        across = [((5.0, -2.0), (5.0, 2.0))]
        self.assertAlmostEqual(planned_wires.shape_price(wire, []), 10.0)
        self.assertAlmostEqual(planned_wires.shape_price(wire, across), 10.0 + planned_wires.CROSSING_MM)
        bent = [((0.0, 0.0), (10.0, 0.0)), ((10.0, 0.0), (10.0, 5.0))]
        self.assertAlmostEqual(planned_wires.shape_price(bent, []), 15.0 + planned_wires.CORNER_MM)

    def draw(self, backbone: bool) -> planned_wires.Drawing:
        view = sheet(resistor("R1", 20, 30), resistor("R2", 40, 30), resistor("R3", 30, 38))
        given = net(
            {"R1.2": (28, 30), "R2.1": (40, 30), "R3.1": (30, 38)},
            [(28, 30), (28, 38), (30, 38)], [(40, 30), (40, 44), (27, 44), (27, 38), (28, 38)],
        )
        return planned_wires.plan_drawing({"A": {**given, **({"backbone": True} if backbone else {})}}, view)

    def test_a_backbone_is_drawn_straight_where_that_is_cheaper_and_a_signal_net_keeps_the_solvers_shape(self):
        straight = self.draw(True)
        self.assertEqual(straight.rejected, {})
        length = lambda drawing: sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in drawing.accepted["A"])
        solvers = self.draw(False)
        self.assertEqual(solvers.rejected, {})
        self.assertLess(length(straight), length(solvers))
        self.assertAlmostEqual(sum(abs(a[0] - b[0]) for a, b in straight.accepted["A"] if abs(a[1] - 30) < 1e-3 and abs(b[1] - 30) < 1e-3), 12.0)


class OneTransactionTests(unittest.TestCase):
    def test_every_accepted_net_goes_to_the_sheet_in_one_write(self):
        view = sheet(resistor("R1", 20, 30), resistor("R2", 40, 30), resistor("R3", 20, 50), resistor("R4", 40, 50))
        write = Mock()
        drawing = planned_wires.draw({
            "A": net({"R1.2": (28, 30), "R2.1": (40, 30)}, [(28, 30), (40, 30)]),
            "B": net({"R3.2": (28, 50), "R4.1": (40, 50)}, [(28, 50), (40, 50)]),
            "C": net({"R1.1": (20, 30), "R4.2": (60, 50)}, [(20, 30), (20, 50), (60, 50)]),   # through R3: rejected
        }, view, write)
        write.assert_called_once()
        batch = write.call_args.args[0]
        self.assertEqual(sorted({name for name, _segment in batch}), ["A", "B"])
        self.assertEqual(sorted(drawing.rejected), ["C"])
        self.assertEqual(json.loads(json.dumps(drawing.to_dict()))["rejected"][0]["net"], "C")

    def test_nothing_accepted_writes_nothing(self):
        view = sheet(resistor("R1", 20, 30))
        write = Mock()
        planned_wires.draw({"A": net({"R1.2": (28, 30), "R9.1": (40, 30)}, [(28, 30), (40, 30)])}, view, write)
        write.assert_not_called()


class PlacementFileTests(unittest.TestCase):
    def test_wires_name_their_end_pins_and_carry_the_tips(self):
        from backend.schematic.orientation import Orientation
        from backend.schematic.placement_refinement import OrientedGeometry, PinGeometry, PlacedSymbol, Route
        zero = Orientation(0, "")

        def part(reference: str, x: float) -> PlacedSymbol:
            pins = {"1": PinGeometry((-3.81, 0.0), (-1.0, 0.0)), "2": PinGeometry((3.81, 0.0), (1.0, 0.0))}
            return PlacedSymbol(reference, (x, 0.0), zero, {zero: OrientedGeometry(pins, (-3.81, -1.0, 3.81, 1.0))})

        symbols = [part("R1", 0.0), part("R2", 20.0)]
        nets = [SimpleNamespace(net="A", pins=(("R1", "2"), ("R2", "1")))]
        wires = {"A": [Route(((3.81, 0.0), (16.19, 0.0)), 0, 12.38, (0, 1))]}
        document = planned_wires.placement_wires(symbols, nets, wires)
        self.assertEqual(document["wires"]["A"][0]["ends"], ["R1.2", "R2.1"])
        self.assertEqual(document["wire_tips"]["A"], {"R1.2": [3.81, 0.0], "R2.1": [16.19, 0.0]})
        loaded = planned_wires.nets_for_drawing(json.loads(json.dumps(document)))
        self.assertEqual(loaded["A"]["routes"], [[(3.81, 0.0), (16.19, 0.0)]])
        # a single cached route (not a list) is read the same way
        single = planned_wires.placement_wires(symbols, nets, {"A": wires["A"][0]})
        self.assertEqual(single["wires"], document["wires"])


def wire_intent() -> SchematicIntent:
    return SchematicIntent(
        symbols=(SymbolIntent("R1", "Device", "R", "1k"), SymbolIntent("R2", "Device", "R", "1k"),
                 SymbolIntent("R3", "Device", "R", "1k")),
        nets=(
            NetIntent("A", (PinEndpoint("R1", "2"), PinEndpoint("R2", "1")), routing="wire"),
            NetIntent("B", (PinEndpoint("R2", "2"), PinEndpoint("R3", "1")), routing="wire"),
            NetIntent("C", (PinEndpoint("R3", "2"), PinEndpoint("R1", "1")), routing="wire"),
        ),
    )


class WorkflowFallbackTests(unittest.TestCase):
    def run_workflow(self, planned, drawn_reply, switch="1"):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def write(_root, _file, name, arguments):
                return drawn_reply if name == "sch_draw_planned_wires" else {"status": "OK"}

            workflow = object.__new__(DirectWorkflow)
            workflow._artifact_root = root
            workflow._write = Mock(side_effect=write)
            workflow._assert_authoring_result = Mock()
            workflow._layout_policy = SimpleNamespace(tight_terminals=True)
            workflow._bring_flags_within_reach = Mock(return_value=[])
            workflow._planned_wires = planned
            with mock.patch.dict(os.environ, {planned_wires.ROUTE_FROM_PLAN_ENV: switch}):
                workflow._route_semantic_nets(root, root / "unused.kicad_sch", wire_intent())
            policy = json.loads((root / "routing-policy.json").read_text(encoding="utf-8"))
            calls = [(call.args[2], call.args[3]) for call in workflow._write.call_args_list]
        return calls, policy

    PLAN = {
        "A": {"tips": {"R1.2": (0.0, 0.0), "R2.1": (5.0, 0.0)}, "routes": [[(0.0, 0.0), (5.0, 0.0)]]},
        "B": {"tips": {"R2.2": (10.0, 0.0), "R3.1": (15.0, 0.0)}, "routes": [[(10.0, 0.0), (15.0, 0.0)]]},
    }

    def test_a_rejected_plan_falls_back_to_the_router_for_that_net_only(self):
        reply = {"translation": [1.0, 2.0], "drawn": [{"net": "A", "segments": []}],
                 "rejected": [{"net": "B", "reason": "body:R9 on (1, 2)->(3, 2)"}], "text_warnings": []}
        calls, policy = self.run_workflow(self.PLAN, reply)
        names = [name for name, _payload in calls]
        self.assertEqual(names[0], "sch_draw_planned_wires")
        self.assertEqual(sorted(item["net"] for item in calls[0][1]["nets"]), ["A", "B"])
        routed = [payload for name, payload in calls if name == "sch_route_relation_connection"]
        self.assertEqual(len(routed), 1)
        self.assertEqual(sorted({c["net"] for c in routed[0]["connections"]}), ["B", "C"])   # A is drawn already
        engines = {d["net"]: d.get("routing_engine") for d in policy["decisions"] if "selected" in d}
        self.assertEqual(engines, {"A": "solver_plan", "B": "fallback:body:R9 on (1, 2)->(3, 2)", "C": "fallback:no_plan"})
        self.assertEqual(policy["planned_wires"]["drawn"], ["A"])

    def test_a_flag_on_a_wire_net_rides_on_the_planned_wire(self):
        intent = SchematicIntent(
            symbols=(*wire_intent().symbols, SymbolIntent("#FLG1", "power", "PWR_FLAG", "PWR_FLAG", authoring_auxiliary=True)),
            nets=(NetIntent("A", (PinEndpoint("R1", "2"), PinEndpoint("R2", "1"), PinEndpoint("#FLG1", "1")), routing="wire"),
                  *wire_intent().nets[1:]),
        )
        reply = {"drawn": [{"net": "A"}, {"net": "B"}], "rejected": []}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workflow = object.__new__(DirectWorkflow)
            workflow._artifact_root = root
            workflow._write = Mock(side_effect=lambda _r, _f, name, _a: reply if name == "sch_draw_planned_wires"
                                   else {"attached": [], "unplaced": ["#FLG1"]} if name == "sch_attach_power_flags"
                                   else {"status": "OK"})
            workflow._assert_authoring_result = Mock()
            workflow._layout_policy = SimpleNamespace(tight_terminals=True)
            workflow._bring_flags_within_reach = Mock(return_value=[])
            workflow._planned_wires = self.PLAN
            with mock.patch.dict(os.environ, {planned_wires.ROUTE_FROM_PLAN_ENV: "1"}):
                workflow._route_semantic_nets(root, root / "unused.kicad_sch", intent)
            calls = [(call.args[2], call.args[3]) for call in workflow._write.call_args_list]
        drawn = calls[0][1]
        self.assertIn("#FLG1", drawn["ignore_references"])
        self.assertEqual([c for c in calls if c[0] == "sch_attach_power_flags"][0][1]["flags"],
                         [{"reference": "#FLG1", "hosts": ["R1.2", "R2.1"]}])
        routed = [payload for name, payload in calls if name == "sch_route_relation_connection"][0]["connections"]
        self.assertEqual(sorted((c["net"], c["ref2"]) for c in routed), [("A", "#FLG1"), ("C", "R1")])

    def test_the_switch_off_is_the_router_path(self):
        calls, policy = self.run_workflow(self.PLAN, {}, switch="0")
        names = [name for name, _payload in calls]
        self.assertNotIn("sch_draw_planned_wires", names)
        routed = [payload for name, payload in calls if name == "sch_route_relation_connection"]
        self.assertEqual(sorted({c["net"] for c in routed[0]["connections"]}), ["A", "B", "C"])
        self.assertNotIn("planned_wires", policy)
        self.assertTrue(all("routing_engine" not in d for d in policy["decisions"] if "selected" in d))


def backbone_intent(kind: str = "power", flag: bool = False) -> SchematicIntent:
    """R1.2, R2.1 and R3.1 on one supply net (kind ``kind``); with ``flag`` a power flag too."""
    ends = (PinEndpoint("R1", "2"), PinEndpoint("R2", "1"), PinEndpoint("R3", "1"))
    symbols = SymbolIntent("R1", "Device", "R", "1k"), SymbolIntent("R2", "Device", "R", "1k"), SymbolIntent("R3", "Device", "R", "1k")
    if flag:
        symbols += (SymbolIntent("#FLG1", "power", "PWR_FLAG", "PWR_FLAG", authoring_auxiliary=True),)
        ends += (PinEndpoint("#FLG1", "1"),)
    return SchematicIntent(symbols=symbols, nets=(NetIntent("+5V", ends, kind=kind, routing="label", scope="global"),))


class BackboneDrawingTests(unittest.TestCase):
    """A supply backbone (docs/specs/supply-backbone.md step 3) is a planned wire with one symbol at its producing pin."""
    PLAN = {"+5V": {"tips": {"R1.2": (0.0, 0.0), "R2.1": (5.0, 0.0), "R3.1": (10.0, 0.0)},
                    "routes": [[(0.0, 0.0), (10.0, 0.0)]], "symbol_pin": "R1.2"}}

    def run_workflow(self, planned, intent, reply, unplaced=(), on_wire=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workflow = object.__new__(DirectWorkflow)
            workflow._artifact_root = root
            workflow._write = Mock(side_effect=lambda _r, _f, name, _a: reply if name == "sch_draw_planned_wires"
                                   else {"attached": [], "unplaced": list(unplaced)} if name == "sch_attach_power_flags"
                                   else on_wire or {"placed": False} if name == "sch_attach_power_symbol"
                                   else {"status": "OK"})
            workflow._assert_authoring_result = Mock()
            workflow._layout_policy = SimpleNamespace(tight_terminals=True)
            workflow._bring_flags_within_reach = Mock(return_value=[])
            workflow._planned_wires = planned
            with mock.patch.dict(os.environ, {planned_wires.ROUTE_FROM_PLAN_ENV: "1"}):
                workflow._route_semantic_nets(root, root / "unused.kicad_sch", intent)
            policy = json.loads((root / "routing-policy.json").read_text(encoding="utf-8"))
            return [(call.args[2], call.args[3]) for call in workflow._write.call_args_list], policy

    def test_the_backbone_is_planned_wire_and_one_symbol_at_the_producing_pin(self):
        calls, policy = self.run_workflow(self.PLAN, backbone_intent(), {"drawn": [{"net": "+5V"}], "rejected": []})
        self.assertEqual([n for n, _p in calls if n == "sch_draw_planned_wires"], ["sch_draw_planned_wires"])
        drawn = [p for n, p in calls if n == "sch_draw_planned_wires"][0]["nets"]
        self.assertEqual([item["net"] for item in drawn], ["+5V"])
        terminals = [p for n, p in calls if n == "sch_add_pin_power_terminals"]
        self.assertEqual(len(terminals), 1)
        self.assertEqual(terminals[0]["connections"], [{"reference": "R1", "pin": "2", "net": "+5V"}])
        self.assertNotIn("sch_route_relation_connection", [n for n, _p in calls])   # the router draws nothing of it
        decision = [d for d in policy["decisions"] if d["net"] == "+5V"][0]
        self.assertEqual((decision["selected"], decision["symbol_pin"]), ("backbone_wire", "R1.2"))
        # the wire goes on the sheet before the symbol is placed
        names = [n for n, _p in calls]
        self.assertLess(names.index("sch_draw_planned_wires"), names.index("sch_add_pin_power_terminals"))

    def test_a_rejected_backbone_keeps_a_symbol_on_every_pin(self):
        reply = {"drawn": [], "rejected": [{"net": "+5V", "reason": "body:R9"}]}
        calls, policy = self.run_workflow(self.PLAN, backbone_intent(), reply)
        terminals = [p for n, p in calls if n == "sch_add_pin_power_terminals"]
        self.assertEqual(sorted(c["pin"] for p in terminals for c in p["connections"]), ["1", "1", "2"])
        self.assertEqual([d["selected"] for d in policy["decisions"]], ["power_symbols"])

    def test_a_ground_is_never_a_backbone_even_with_a_plan_that_names_a_symbol_pin(self):
        calls, policy = self.run_workflow(self.PLAN, backbone_intent("ground"), {"drawn": [], "rejected": []})
        self.assertNotIn("sch_draw_planned_wires", [n for n, _p in calls])
        self.assertEqual([d["selected"] for d in policy["decisions"]], ["power_symbols"])

    def test_a_net_without_a_symbol_pin_in_its_plan_is_not_a_backbone(self):
        plan = {"+5V": {key: value for key, value in self.PLAN["+5V"].items() if key != "symbol_pin"}}
        calls, _policy = self.run_workflow(plan, backbone_intent(), {})
        self.assertNotIn("sch_draw_planned_wires", [n for n, _p in calls])

    def test_a_flag_rides_the_backbone_wire_and_one_that_cannot_gets_a_terminal_of_its_own(self):
        calls, _policy = self.run_workflow(self.PLAN, backbone_intent(flag=True), {"drawn": [{"net": "+5V"}], "rejected": []},
                                           unplaced=["#FLG1"])
        names = [n for n, _p in calls]
        self.assertEqual([p for n, p in calls if n == "sch_attach_power_flags"][0]["flags"],
                         [{"reference": "#FLG1", "hosts": ["R1.2", "R2.1", "R3.1"]}])
        self.assertLess(names.index("sch_draw_planned_wires"), names.index("sch_attach_power_flags"))
        # the router knows nothing of the planned wire it would have to meet: it is not asked to wire the flag
        self.assertNotIn("sch_route_relation_connection", names)
        pins = [(c["reference"], c["pin"]) for n, p in calls if n == "sch_add_pin_power_terminals" for c in p["connections"]]
        self.assertEqual(pins, [("R1", "2"), ("#FLG1", "1")])

    def test_the_symbol_stands_on_the_wire_when_the_server_finds_it_a_place(self):
        calls, policy = self.run_workflow(self.PLAN, backbone_intent(), {"drawn": [{"net": "+5V"}], "rejected": []},
                                          on_wire={"placed": True, "point": [5.0, 0.0]})
        stood = [p for n, p in calls if n == "sch_attach_power_symbol"]
        self.assertEqual(stood, [{"net": "+5V", "near": "R1.2", "hosts": ["R1.2", "R2.1", "R3.1"]}])
        self.assertNotIn("sch_add_pin_power_terminals", [n for n, _p in calls])
        self.assertEqual([d["selected"] for d in policy["decisions"]], ["backbone_wire"])

    def test_with_no_place_on_the_wire_the_symbol_takes_the_producing_pin_a_terminal(self):
        calls, _policy = self.run_workflow(self.PLAN, backbone_intent(), {"drawn": [{"net": "+5V"}], "rejected": []},
                                           on_wire={"placed": False, "reason": "no_free_place"})
        names = [n for n, _p in calls]
        self.assertLess(names.index("sch_attach_power_symbol"), names.index("sch_add_pin_power_terminals"))
        self.assertEqual([c["pin"] for n, p in calls if n == "sch_add_pin_power_terminals" for c in p["connections"]], ["2"])

    def test_the_backbone_symbol_comes_after_the_terminals_of_every_other_supply_and_ground(self):
        ends = (PinEndpoint("R1", "2"), PinEndpoint("R2", "1"), PinEndpoint("R3", "1"))
        intent = SchematicIntent(
            symbols=tuple(SymbolIntent(r, "Device", "R", "1k") for r in ("R1", "R2", "R3", "R4")),
            nets=(NetIntent("+5V", ends, kind="power", routing="label", scope="global"),
                  NetIntent("+3V3", (PinEndpoint("R4", "1"),), kind="power", routing="label", scope="global"),
                  NetIntent("GND", (PinEndpoint("R4", "2"),), kind="ground", routing="label", scope="global")))
        calls, _policy = self.run_workflow(self.PLAN, intent, {"drawn": [{"net": "+5V"}], "rejected": []})
        order = [c["net"] for n, p in calls if n == "sch_add_pin_power_terminals" for c in p["connections"]]
        self.assertEqual(order[-1], "+5V")
        self.assertEqual(set(order), {"+5V", "+3V3", "GND"})

    def test_the_placement_file_names_the_symbol_pin(self):
        from backend.schematic.ladder_plan import Backbone
        self.assertEqual(planned_wires.backbone_symbol_pins({"+5V": Backbone((("U1", "2"), ("U2", "3")), ("U1", "2"))}), {"+5V": "U1.2"})
        self.assertEqual(planned_wires.backbone_symbol_pins({}), {})
        document = {"wires": {"+5V": [{"points": [[0, 0], [5, 0]]}], "A": [{"points": [[0, 1], [5, 1]]}]},
                    "wire_tips": {"+5V": {"R1.2": [0, 0]}, "A": {"R1.2": [0, 1]}}, "backbones": {"+5V": "R1.2"}}
        loaded = planned_wires.nets_for_drawing(document)
        self.assertEqual(loaded["+5V"]["symbol_pin"], "R1.2")
        self.assertNotIn("symbol_pin", loaded["A"])


class TerminalRoomRetryTests(unittest.TestCase):
    def test_a_terminal_with_no_exit_retries_from_the_same_sheet_with_room_kept_round_its_pin(self):
        from backend.schematic import direct_build
        with tempfile.TemporaryDirectory() as directory:
            sheet_file = Path(directory) / "x.kicad_sch"
            sheet_file.write_text("before", encoding="utf-8")
            seen = []

            def route(_root, schematic_file, _intent):
                seen.append(list(workflow._planned_keep_clear))
                if len(seen) == 1:
                    schematic_file.write_text("planned wires drawn", encoding="utf-8")
                    raise RuntimeError("TOOL_EXECUTION_FAILED: No unobstructed power terminal exit from B1.4 at "
                                       "(67.31, 25.40) for net GND")
                return ("ok", schematic_file.read_text(encoding="utf-8"))

            workflow = SimpleNamespace(_planned_wires={"A": {}}, _route_semantic_nets=route)
            with mock.patch.dict(os.environ, {planned_wires.ROUTE_FROM_PLAN_ENV: "1"}):
                result = direct_build._route(workflow, Path(directory), sheet_file, None)
        self.assertEqual(result, ("ok", "before"))
        self.assertEqual([[{k: v for k, v in item.items() if k != "reason"} for item in call] for call in seen],
                         [[], [{"point": [67.31, 25.4], "label": "B1.4"}]])
        self.assertIn("No unobstructed power terminal exit from B1.4", seen[1][0]["reason"])     # why, for the record


if __name__ == "__main__":
    unittest.main()
