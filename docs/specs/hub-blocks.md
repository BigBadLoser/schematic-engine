# Design: hub blocks (label columns and pin-owned parts, planned together)

Main @ cb15eb8. Read-only study: no build, solve or check_all was run. Evidence: the probe pictures and run folders
(`20261129T193354Z-mcu-bms`, `20261129T193705Z-mcu-rp`, `20261129T194506Z-mcu-rp-heur`), and two scripts in this folder.
`hubs.py` / `hubs2.py` apply the criteria below to every demo, corpus and probe intent, taking pin counts and sides from
the symbol libraries. `pintypes.py` reads pin electrical types.

## 0. Why both hubs die (from the code)

- **Stubs.** `sch_add_pin_net_labels` (`mcp_extended_server.py:1150`) plans one stub at a time with `choose_safe_terminal`.
  Each label it places joins `avoid_boxes` for the next stub. The first stubs therefore take doglegs that cut off their
  neighbours ("stub through another terminal 73"). The text is modelled centred on the anchor
  (`presentation_geometry.label_text_bounds`), so a 5.08 mm stub puts half the text back over the pin numbers and its own
  symbol ("end point too close to its own symbol 123", "end symbol on text 51"). When no exit is left it raises. Yet a
  local label's text is 1.524 mm high (`LABEL_RISE + LABEL_DROP` = 1.0 × size), less than a 2.54 mm pin pitch. **Straight
  stubs of one length on a pin column never collide with each other.** Only the order and the doglegs make them collide.
- **Plan.** The solver reserves only a 5.08 mm conductor 2 µm wide for a label pin (`ladder_solve.py:1341`, no text). So
  bodies are free to stand on the label text, and the plan does put R68/C47/S2/TP12/TP13 there.
- **Roles.** A block input that is a label (`USB_D+` on R1) seeds the chain, so R1 becomes a stage while R2 becomes a lane.
  The 4-pin crystal is not "two-pin", so the lane rule cannot take it. Parts held only by rails and labels (LD1+R9) have
  no plan place ("hang host not placed").

## 1. What a hub is

**Hub:** a part with ≥ `HUB_PINS` (6) pins, of which at least 4 signal pins, and at least half of its signal pins, are on
nets that leave the block. A net leaves the block when it is `routing="label"` and not a rail (the cut's output). The hub
does not need to be a chain part.

**Pin-owned group:** take the block, remove the hub(s), and drop rails and one-pin label nets. Split what is left into
connected groups. A group is owned by hub pins S when all of the following hold:
- every part in it has at most 2 signal pins (rail pins do not count, so a 4-pin crystal with 2 ground pins qualifies);
- every one of its signal nets is internal to the group, on a pin in S, or a one-pin label;
- it carries at most one label per pin in S;
- it touches no other non-hub part.

**Island:** a group that touches no hub pin (only rails and labels).

The rules use pin counts, the net classes, the cut, and pin sides and types. They name no part.

**On the 14 fixtures:** none of them has a single signal net with label routing (`"style": "label"` occurs 0 times in
`tests/fixtures/ladder/*.json`). So no part is newly a hub or pin-owned, and the 13 building sheets cannot change. The
nearest parts are U9 (bitaxe, 11 pins, 0 labelled) and U3 (bms_supply, 9 pins, 0 labelled). The lanes that 4 fixtures
already have (bitaxe U9, bms_supply U3, tally_power U7, uno U3) stay with today's rule, because every new rule below
applies only inside a hub block.

**On the probes** (`hubs2.py`, with "wire inside, one label" applied, see §4):

| block | hub (pins, signal / labelled) | pin-owned groups | islands |
|---|---|---|---|
| bms module | U5 (36, 16/13) | R68 C47 S2 on U5.8 (L); TP12 on U5.22; TP13 on U5.23 | C19, C46 (rails only) |
| bms whole | U5 (36, 16/8) | same | C19 C21 C36 C46 |
| bms can | U1 transceiver (8, 5/4) | R21 on U1.8 + label CAN_STB; R56 R64 C37 D8 TP2 TP3 on the U1.6/7 pair once the size cap is dropped | C36 |
| bms rs485 | U2 (8, 6/6) | none | C21 |
| rp mcu_core | U1 (57, 39/35) | **Y1 C3 C4 R3 on the pair U1.20/21 (L)**; **R1 on U1.47 + label USB_D+; R2 on U1.46 + label USB_D-** (alike) | none |
| rp flash | U2 (9, 6/6) | R4 R5 on U2.1 + label | C15 |
| rp board | J2 (12, 12/10), J4 (12, 10/10) | SB1 on J2.3, SB2 on J2.4, R8 SW2 on J4.3 | J3, LD1+R9, SW1+TP1, TP2, TP3 |
| rp whole, usb, power, decoupling | none (ingestion leaves the whole rp sheet with 0 labels) | | |

This matches the human drawings: the crystal, the series resistors and the NRST RC sit at their pins, and the
decoupling sits elsewhere. The one mismatch is the bms TP12/TP13: the human gives them labels below the block, but their
hierarchical labels were lost in ingestion (`sheet_labels` keeps one-pin nets only). Transceivers, flash and connectors
qualify too, which is how the humans draw them (owner question 1).

## 2. The plan for a hub block

New plan data, as one optional key that old fixtures lack:

```python
@dataclass(frozen=True)
class LabelSlot:   # one label on a hub pin, or at the far end of a pin-owned lane
    pin: str             # "U1.34", or the lane-end tip "R1.1"
    net: str
    scope: str           # local | global | hierarchical
    shape: str           # input | output | bidirectional | passive (see §3)
    length_mm: float     # stub length + text width (+ flag for global labels): text_width_mm(net, 1.524)
Plan.label_columns: dict[str, tuple[LabelSlot, ...]]   # "U1:L" -> slots in pin order
```

**Geometry, a hard constraint in `ladder_solve._model`.** Beside the rail-stub block at about line 1333, add one
rectangle per slot. It runs from the tip outward by `length_mm`, with a half-height of 1.0 mm, and goes into
`power_rects`/`wire_rects` with `stub=True`. Foreign bodies and wires must stay clear of it, exactly as they do for rail
stubs. The rectangles of one column tile at the pin pitch and never meet each other. Pins with no label (owned, rail, NC)
leave a gap in the column.

**Pin-owned groups use existing roles, extended only inside a hub block:**

| human shape (pictures) | carried by | what is new |
|---|---|---|
| R1/R2: pin, series part, label | **lane** (rule 8) whose last net is a one-pin label; a `LabelSlot` at the lane-end tip | lanes may end in a label; a label net never seeds a chain in a hub block (so R1 is no longer a stage) |
| NRST: pin wire with pull-up above, cap and switch below | degenerate lane + **hangs** (existing) | none. The slot rectangles of the neighbouring pins push the hung bodies beyond the column's outer edge, which is where the human put them |
| crystal across XIN/XOUT with load caps and series R | two **lanes** joined by **spans**, the boot-capacitor rule | "two-pin" means "two signal pins" (Y1 has 4 pins, 2 of them GND); a span may end on a sibling lane's net |
| like groups on adjacent pins (R1/R2) | same roles by construction, plus a **tie preference** in the solver's alignment stage: same x for corresponding parts | the tie term |
| islands (decoupling, LD1+R9, BOOT switch+TP) | each island becomes its own block (`<block>~i<n>`), and the existing rule "a block with no interface net starts a new row" puts it below the hub group | the synthetic block; it removes "hang host not placed" |

Stacks and taps are not needed here. The hub stays upright: the human never turns an MCU, and rule 1 already gives it
rotation 0 when no chain pins decide.

## 3. Label placement

**Replace one-at-a-time with columns.** Add a new tool `sch_add_label_columns(columns)` to `mcp_extended_server.py`.
`direct_workflow._route_semantic_nets.label_net` groups label nets by hub side and calls it once per block. For each side
it draws every stub straight, at one length (2.54 mm by default), with the label's `justify` set so the text runs away
from the pin (`label_block` already takes `justify` and `shape`). All of them are validated with the predicates of
`choose_safe_terminal` and written in one transaction, like `sch_add_pin_net_labels`.

**Fallback, per stub, never raise:**
1. the straight stub;
2. today's search (`choose_safe_terminal` doglegs), with the other column labels already known;
3. the label anchored on the pin tip itself (no stub; legal in KiCad);
4. the label written at the tip anyway, reported as `label_collision` in `routing-policy.json` and counted in check_all.

This is like the planned-wire fallbacks. Electrically, steps 3 and 4 touch nothing but the pin.

**With router-follows-plan on:** the solver already holds each slot's straight stub as a conductor. `drawn_routes` emits
it into `Placements.wires` with its end as the anchor, and `sch_draw_planned_wires` draws it. `sch_add_wire_labels`
(which exists) gains `kind/shape/justify` and writes the labels in one call. A label stub is then just a planned wire with
a label at its end. Stubs that the validation rejects go to the fallback chain above.

**Direction.** Global and hierarchical labels get a shape from the pin electrical types on the whole uncut net
(`pintypes.py` shows the libraries carry them). The rule:
- **output:** the block holds the net's only driver pins (output, power_out, tri-state);
- **input:** the block holds only input pins and the driver is outside;
- **bidirectional:** both sides hold driver or bidirectional pins;
- **passive:** all pins are passive.

`NetIntent.drivers` overrides the rule when it is given. Example: CAN_TX is bidirectional on U5 and input on U1 and U2,
so it is drawn as output in the module block and input in the can block. A pin-type reader is needed in
`kicad_geometry` (a parser of `kicad_sym` pins, about 40 lines). **ERC:** a block built alone can never show the driver
of a cut input, so the per-block ERC gate skips "input not driven" on cut nets. ERC of the assembled sheet stays the real
gate. Whether KiCad's ERC accepts the shaped labels on an assembled sheet I could not check without a build.

## 4. The smaller gaps

| gap | decision | reason |
|---|---|---|
| crossing net with several pins inside: wire inside, one label | **in**, step 2 | Without it there is no ownership: the can termination (R56/R64/C37), QSPI_CS (3 labels, 2 through R5) and USB D+/D- (4 labels for 2 nets) cannot be wired. The rule: `corpus.cut`/the intent marks the net `routing="wire"` plus one label slot on the pin of the part with the most pins (the hub, the connector) |
| power flag on a labelled net | **in**, step 2 | Small. Exclude auxiliary flags from `label_net` endpoints and let `sch_attach_power_flags` ride the stub |
| decoupling as a row on a rail | **out** | It is the supply-backbone / review cause 2 item. Here it only becomes an island kept out of the columns. The human's bms C46/C19 on the 3V3 pin wire would be a backbone with one hub pin, a supply-backbone step 4 extension |
| label consistency across blocks | **out** (block arrangement) | This design exposes the per-block label list; the check belongs where blocks meet |
| rp whole "duplicate row +3V3" | out | A whole-sheet plan; name rows `<net>@<host>` when it comes back |

## 5. Steps

Switch `KICAD_AI_HUB_BLOCKS=1`, off by default. Every rule above runs only for a block that has a hub, and none of the
14 fixtures has a labelled signal net. So with the switch off, and even on, the 13 sheets see no change in roles or plan.
That is asserted by a test of byte-identical roles and Connections on all 14 fixtures.

| # | step | files, size | risk | proof |
|---|---|---|---|---|
| 1 | `hub_groups(intent, pin_counts)` (hub, owned groups, islands) as a pure function, with tests; not wired in | `ladder_roles.py` +120, tests +80 | none | the table in §1 as a unit test (bms module first) |
| 2 | `sch_add_label_columns` with the fallback chain; `label_net` grouping; label shapes and the pin-type reader; one label per multi-pin crossing net; flags ride stubs; ERC exemption for cut nets | `mcp_extended_server.py` +200, `direct_workflow.py` +60, `kicad_geometry.py` +40, `sbx/corpus.py` +30, tests +120 | low (only label nets, which no building sheet has) | bms module and rp mcu_core build to the end with today's placement (ugly but complete); rp usb shows 2 labels; pictures against the human |
| 3 | roles: hub chain = hub alone; label nets never seed chains; lanes over two-signal-pin parts, ending in labels; spans between sibling lanes; islands as blocks | `ladder_roles.py` +150, `ladder_layout.py`/`ladder_plan.py` +120 | medium (lane grammar), behind the switch | roles tables for bms module (expected: NRST lane with R68 above, C47/S2 below, TP lanes) and mcu_core (R1/R2 alike, crystal lanes + spans); offline `plan_routes` pictures, no build. Must remove "missing row pin" and "hang host not placed" (whether that alone clears "missing row pin" I could not establish without debugging `plan_from_layout`) |
| 4 | solver: `Plan.label_columns` rectangles; tie preference for like groups | `ladder_solve.py` +120, `ladder_plan.py` +60 | medium. The cache key includes `ladder_solve.py`'s source, so every cached placement re-solves: one cold check_all (about 58 min), which must show 13 identical placements | bms module (8 parts) at five seeds, then mcu_core (7 parts, 57-pin hub); build pictures beside the human regions; solve seconds |
| 5 | slots as planned wires + `sch_add_wire_labels` kinds | `ladder_solve.drawn_routes`, `mcp_extended_server.py` +80 | low | **depends on router-follows-plan being the default** |
| 6 | expose for arrangement: block box including slot rectangles and islands; per label `net, scope, shape, side, anchor, outward` (column slots and lane ends face outward by construction) | `ladder_solve` result +30 | low | JSON in the run folder |

Steps 1–4 work on today's router path. Only step 5 waits for router-follows-plan.

## 6. What gets worse, at risk, and questions

- Blocks get wider: the longest label (`RS485_~{RE}`, about 15 mm) is now reserved on its side. The rp core is wider than
  the engine's broken picture but close to the human's 135 mm.
- rs485 is "good" today and becomes a hub. Its picture could move.
- The heuristic layout (`ladder_layout`) does not know the slot rectangles, so heuristic fallbacks still collide. Step 2's
  fallback keeps them building but ugly.
- Whether CP-SAT finds a 57-pin hub with 35 slot rectangles inside 20 det-seconds is unknown. Slots are fixed relative
  to the hub, so the model should grow little, but I could not measure it.
- The label text model ("centred") was measured with no `justify`. Writing an explicit justify must be checked against a
  render before step 2 relies on it.
- The hub criterion depends on the cut. A sheet given with no blocks has no labels and no hub.

**Questions for the owner:**
1. May transceivers, memories and connectors be hubs by the same rule? *Recommend yes.*
2. Should a label that has no room fall back to the pin tip, with any text collision counted, instead of failing the
   build? *Recommend yes.*
3. For a crossing net with several pins inside, should it be wired inside with one label on the pin of the part with the
   most pins? *Recommend yes.*
4. Should label shapes come from pin electrical types (intent drivers override), with per-block ERC skipping undriven cut
   nets and the assembled sheet's ERC as the gate? *Recommend yes.*
5. Stub style: one 2.54 mm straight stub per column with the text running away from the pin (the human rp puts global
   labels right on the tip)? *Recommend 2.54 mm, with label scope from the intent.*
6. Should like groups on a pin pair be aligned as a tie preference rather than a hard rule? *Recommend tie preference.*
7. Should decoupling stay an island below the hub until the backbone/decoupling-row work? *Recommend yes.*

## Owner's decisions (2026-11-29)

Yes to all seven: transceivers, memories and connectors may be hubs by the same rule; a label with no room falls back
(last, the label on the pin tip, counted as a collision) and never fails the build; a crossing net with several pins
inside the block is wired inside with one label; label direction comes from the pin types on the net, and a block built
alone is exempt from "input not driven" on cut nets (ERC of the assembled sheet is the gate); one straight 2.54 mm stub
per column; like groups are aligned as a preference; decoupling stays its own small block below the hub until the
decoupling-row work.
