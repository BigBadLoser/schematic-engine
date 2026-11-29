"""``hub_groups``: hubs, pin-owned groups and islands (docs/specs/hub-blocks.md section 1, the table of the probe blocks).

The pin counts are those of the symbols in the sheets' own libraries (ESP32-C3-MINI-1 36, SN65HVD230 and the RS-485
transceiver 8, RP2040 57, the 4-pin crystal, the QSPI flash 9, the 12-pin headers, solder bridges 3, test points 1); every
other part has two pins.
"""
from __future__ import annotations

import unittest

from backend.schematic import NetIntent, PinEndpoint, SchematicIntent, SymbolIntent
from backend.schematic.hub_groups import hub_groups
from scripts.schematic_corpus_circuits import CORPUS_CIRCUITS
from scripts.schematic_validation_fixtures import build_fixture

PINS = {
    "corpus_bms_c3__module": {"U5": 36, "TP12": 1, "TP13": 1},
    "corpus_bms_c3": {"U5": 36, "TP12": 1, "TP13": 1, "U1": 8, "D8": 3, "TP2": 1, "TP3": 1, "U2": 8},
    "corpus_bms_c3__can": {"U1": 8, "D8": 3, "TP2": 1, "TP3": 1},
    "corpus_bms_c3__rs485": {"U2": 8},
    "corpus_rp_micro__mcu_core": {"U1": 57, "Y1": 4},
    "corpus_rp_micro__flash": {"U2": 9},
    "corpus_rp_micro__board": {"J2": 12, "J3": 5, "J4": 12, "SB1": 3, "SB2": 3, "TP1": 1, "TP2": 1, "TP3": 1},
}
# the 14 sheets check_all builds
GATE = ("demo_buck", "demo_lm317", "demo_opamp", "demo_ampac", *(
    f"corpus_{name}" for name in ("bitaxe_power", "bms_supply", "gamma_preamp", "gamma_sipm", "piaa_power", "pico_hbridge",
                                   "pmod_hv", "tally_power", "tally_timecode", "uno_r4_power")))


def groups_of(key: str):
    intent = CORPUS_CIRCUITS[key]()
    counts = {s.reference: PINS[key].get(s.reference, 2) for s in intent.symbols}
    return intent, hub_groups(intent, counts)


def owned(found) -> dict[tuple[str, ...], tuple[tuple[str, ...], tuple[str, ...]]]:
    return {g.parts: (g.hub_pins, g.labels) for g in found.owned}


class BmsModuleTests(unittest.TestCase):
    """bms module: U5 (36 pins, 16 signal, 13 labelled); R68 C47 S2 on U5.8; TP12 on U5.22; TP13 on U5.23; C19, C46 islands."""

    def test_the_module_is_the_hub(self):
        _intent, found = groups_of("corpus_bms_c3__module")
        self.assertEqual([(h.reference, h.pins, h.signal_pins, h.leaving_pins) for h in found.hubs], [("U5", 36, 16, 13)])

    def test_the_reset_network_and_test_points_are_owned_by_their_pins(self):
        _intent, found = groups_of("corpus_bms_c3__module")
        self.assertEqual(owned(found), {
            ("C47", "R68", "S2"): (("U5.8",), ()),
            ("TP12",): (("U5.22",), ()),
            ("TP13",): (("U5.23",), ()),
        })
        self.assertEqual(found.unowned, ())

    def test_the_decoupling_is_an_island(self):
        _intent, found = groups_of("corpus_bms_c3__module")
        self.assertEqual(sorted(g.parts for g in found.islands), [("C19",), ("C46",)])


class ProbeTableTests(unittest.TestCase):
    def test_bms_whole_sheet(self):
        _intent, found = groups_of("corpus_bms_c3")
        self.assertEqual([(h.reference, h.signal_pins, h.leaving_pins) for h in found.hubs], [("U5", 16, 8)])
        self.assertEqual(set(owned(found)), {("C47", "R68", "S2"), ("TP12",), ("TP13",)})
        self.assertEqual(sorted(g.parts for g in found.islands), [("C19",), ("C21",), ("C36",), ("C46",)])

    def test_bms_can_transceiver(self):
        _intent, found = groups_of("corpus_bms_c3__can")
        self.assertEqual([(h.reference, h.pins, h.signal_pins, h.leaving_pins) for h in found.hubs], [("U1", 8, 5, 4)])
        self.assertEqual(owned(found), {
            ("R21",): (("U1.8",), ("CAN_STB",)),
            ("C37", "D8", "R56", "R64", "TP2", "TP3"): (("U1.6", "U1.7"), ()),
        })
        self.assertEqual([g.parts for g in found.islands], [("C36",)])

    def test_bms_rs485_owns_nothing(self):
        _intent, found = groups_of("corpus_bms_c3__rs485")
        self.assertEqual([(h.reference, h.signal_pins, h.leaving_pins) for h in found.hubs], [("U2", 6, 6)])
        self.assertEqual(found.owned, ())
        self.assertEqual([g.parts for g in found.islands], [("C21",)])

    def test_rp_mcu_core(self):
        intent, found = groups_of("corpus_rp_micro__mcu_core")
        self.assertEqual([(h.reference, h.pins, h.signal_pins, h.leaving_pins) for h in found.hubs], [("U1", 57, 39, 35)])
        self.assertEqual(owned(found), {
            ("C3", "C4", "R3", "Y1"): (("U1.20", "U1.21"), ()),       # the crystal across XIN/XOUT, rail pins not counted
            ("R1",): (("U1.47",), ("USB_D+",)),
            ("R2",): (("U1.46",), ("USB_D-",)),
        })
        self.assertEqual(found.islands, ())
        self.assertEqual([[g.parts for g in alike] for alike in found.alike(intent)], [[("R1",), ("R2",)]])

    def test_rp_flash(self):
        _intent, found = groups_of("corpus_rp_micro__flash")
        self.assertEqual([h.reference for h in found.hubs], ["U2"])
        self.assertEqual(set(owned(found)), {("R4", "R5")})
        self.assertEqual(owned(found)[("R4", "R5")][0], ("U2.1",))
        self.assertEqual([g.parts for g in found.islands], [("C15",)])

    def test_rp_board_two_connectors(self):
        _intent, found = groups_of("corpus_rp_micro__board")
        self.assertEqual([(h.reference, h.signal_pins, h.leaving_pins) for h in found.hubs], [("J2", 12, 10), ("J4", 10, 10)])
        self.assertEqual({parts: pins for parts, (pins, _labels) in owned(found).items()},
                         {("SB1",): ("J2.3",), ("SB2",): ("J2.4",), ("R8", "SW2"): ("J4.3",)})
        self.assertEqual(sorted(g.parts for g in found.islands),
                         [("J3",), ("LD1", "R9"), ("SW1", "TP1"), ("TP2",), ("TP3",)])


class RuleTests(unittest.TestCase):
    def test_no_gate_sheet_has_a_hub(self):
        """None of the 14 sheets has a labelled signal net, so none has a hub, whatever its pin counts."""
        for name in GATE:
            with self.subTest(sheet=name):
                intent = build_fixture(name)
                found = hub_groups(intent, {s.reference: 100 for s in intent.symbols})
                self.assertFalse(found.is_hub_block)

    def test_a_part_of_three_signal_pins_is_not_owned(self):
        hub_nets = tuple(NetIntent(f"OUT{i}", (PinEndpoint("U1", str(i)),), routing="label") for i in range(1, 6))
        nets = (*hub_nets,
                NetIntent("A", (PinEndpoint("U1", "6"), PinEndpoint("Q1", "1"))),
                NetIntent("B", (PinEndpoint("Q1", "2"), PinEndpoint("R1", "1"))),
                NetIntent("C", (PinEndpoint("Q1", "3"), PinEndpoint("R1", "2"))))
        intent = SchematicIntent(
            symbols=(SymbolIntent("U1", "L", "U", "u"), SymbolIntent("Q1", "L", "Q", "q"), SymbolIntent("R1", "L", "R", "r")),
            nets=nets)
        found = hub_groups(intent, {"U1": 8, "Q1": 3, "R1": 2})
        self.assertEqual([h.reference for h in found.hubs], ["U1"])
        self.assertEqual(found.owned, ())
        self.assertEqual([(g.parts, g.reason) for g in found.unowned], [(("Q1", "R1"), "Q1 has 3 signal pins")])

    def test_a_part_with_few_leaving_pins_is_no_hub(self):
        nets = tuple(NetIntent(f"OUT{i}", (PinEndpoint("U1", str(i)),), routing="label") for i in range(1, 4))
        intent = SchematicIntent(symbols=(SymbolIntent("U1", "L", "U", "u"),), nets=nets)
        self.assertFalse(hub_groups(intent, {"U1": 8}).is_hub_block)


if __name__ == "__main__":
    unittest.main()
