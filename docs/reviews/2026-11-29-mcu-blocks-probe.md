# Microcontroller sheets cut into blocks: what the engine does today (probe of 2026-11-29)

The question: can the engine, unchanged, draw a microcontroller sheet when it is cut into blocks joined by label stubs and
each block is drawn alone? Sheets: bms-c1 `esp32-c3` (19 parts) and rp-micro (43 parts with SW1). Engine at main 3e09b05,
nothing in `backend/` changed. Builds: solver (cpsat, seeds 7,11,13,17,19), runs `20261129T193354Z-mcu-bms`,
`20261129T193705Z-mcu-rp`; where the solver refused the plan, the heuristic layout (`20261129T194506Z-mcu-rp-heur`).
Pictures (engine left, human region right; a failed build shows its state at the failure):
`/tmp/claude-0/-home-user-schematic-engine/ef81c31f-8f02-546a-880b-b883ac5af0ac/scratchpad/mcu-blocks/pics/*.png`.

## What was added (sandbox only)

- Fixtures `corpus_bms_c3`, `corpus_rp_micro` (whole sheets, blocks = the human's regions) and `corpus_<sheet>__<block>`
  (one block alone), `probe=True` so `check_all` leaves them out. rp-micro's RP2040 region split by hand: `mcu_core`
  (U1, crystal Y1/C3/C4/R3, USB series R1/R2), `decoupling_1v1` (C1 C5 C7), `decoupling_3v3` (C2 C6 C8-C13).
- The cut rule (`corpus.cut`): a net with pins inside and outside the block becomes `routing="label"` (the sheet's scope
  if it has one, else local) on every pin inside; rails stay power symbols. It needs only the blocks' members.
- Ingestion fixes in the converter: KiCad 6 sheets keep references in `symbol_instances` (rp-micro's symbols say `C?`;
  geometry lookup failed "Reference not found: C7"); a symbol placed under a local `lib_name` (`SW_Push_1`) reaches the
  netlist with no library and `SymbolIntent` refuses it ("library is required"). A flagged signal net keeps label routing.

## Results

| sheet / block | result | reason | picture against the human |
|---|---|---|---|
| bms whole | fails | label stub: no exit at U5.26 USB_D- | U2 placed on U5's NC pins, parts scattered: not acceptable |
| bms module (hub) | fails | label stub: no exit at U5.27 USB_D+ | R68/C47/S2/TP12/TP13 piled into the left label column; caps parked below |
| bms can | drawn, ERC refuses | U1.1 input has no driver (its driver is in the module block) | close: U1 and D8 fine, but R56/R64/C37 and the TPs float off with labels instead of the wired split termination |
| bms rs485 | drawn, ERC refuses | U2.2/3/4 inputs undriven | good; C21 is a column of power symbols below instead of beside |
| rp whole | fails | solver refuses plan (duplicate row `+3V3`); heuristic: MCP routing call times out (60 s) | 11 decoupling caps in a row above U1 with a symbol each; crystal and USB parts far from their pins |
| rp mcu_core (hub) | fails | solver refuses plan (R2 lane: missing row pin); heuristic: label stub at U1.34 | right-hand labels drawn well until C3 sits in their column; R1, R2, Y1, R3, C4 far from USB_DP/DM, XIN/XOUT |
| rp decoupling_1v1 / 3v3 | **built**, netlist PASS | | not a row: one cap turned sideways, the rest each with its own +V and GND symbol and bare flags |
| rp usb | fails | route CC2 meets a wire | D-/D+ pins get a label each (4 labels for 2 nets), R7 and F1 parked below |
| rp power | fails | PWR_FLAG on the labelled RAW net gets a label stub, no exit | parts not placed by the plan; flags far away |
| rp flash | drawn, ERC refuses | U2.6 CLK undriven | QSPI_CS gets three labels, two through R5's body |
| rp board | fails | solver: hang host LD1 not placed; heuristic: label stub J2.5 | connectors, switches, LED scattered |

Two blocks build; four more draw completely and are refused only by ERC.

## The hub block

Roles: the MCU is a one-part chain. In the bms module R68, C47, S2 are attachments on NRST hung above and below U5.8,
TP12/TP13 hang from the I2C pins, and C19/C46 (decoupling on 3V3) are `other`. In rp mcu_core R1 becomes a chain stage
before U1 while R2 is a lane from U1.46 (one differential pair, two roles), Y1 its own chain row, C3 a hang at XIN, R3 a
span. The 13 / 37 label nets add nothing to roles or plan; they appear only as pin reach. What goes wrong, in general
terms: (1) the plan puts pin-owned parts and leftovers into the corridors the labels need, and does not put crystal and
series resistors at the pins they belong to; (2) the label stub planner places one stub at a time and gives up on a
2.54 mm pin column once a neighbour, text or a part is in the way: both hubs die there, as does connector J2.

## The cut rule and the whole sheet

The cut is computed from the blocks alone. Decided by hand: the RP2040 split; label scope; that a crossing net with several
pins inside gets a label on each pin (the engine has no "wire inside, one label at the edge" style); and nothing tells ERC
that a label carries a driver from another block (the human uses directed hierarchical labels). Missing to assemble a
sheet: any arrangement of blocks (`align_groups` and `seed_placement` remain in `placement_refinement.py` but nothing in
`backend` calls them; no floorplanner); titles exist (block captions are written above each block); no check that labels
agree across blocks; no row shape for decoupling.

Ingestion: project and embedded libraries resolve (Espressif, LibreSolar, rp-micro); hierarchical and global labels are
kept only on one-pin nets, local labels (bms CAN_TX ...) are ignored, so the whole rp sheet has 0 labels and 49 wired
nets; no DNP or multi-unit parts here (but `_split_units` matches KiCad 7 formatting only); no-connects come through.

## General gaps, ranked

1. Label stubs on dense pin columns (a stub/label fan-out per pin side, with a fallback instead of a hard failure): large.
2. Plan for a hub: keep each labelled pin's corridor free, put pin-owned parts at their pin, treat a pin pair alike; the
   solver's refusals (lane row pin, duplicate side row, hang host) on these plans: large.
3. Block arrangement on a grid with titles, and the whole-sheet pass from per-block results: large.
4. Labels with direction or an ERC rule for cut nets: small to medium.
5. A crossing net with several pins inside: wire inside, one label: medium.
6. Decoupling as a row on a rail (one power symbol per row): medium (same cause as handoff item 1 of the picture review).
7. Power flag on a labelled net: small.
8. Ingestion (KiCad 6 references, local lib_name, local labels): small, done in the converter for the first two.
