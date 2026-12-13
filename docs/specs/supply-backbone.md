# Design: supply backbones (a supply net that runs through a chain is drawn as one wire)

Main @ 7c9db0d. Read-only study: no build, solve or check_all was run. The evidence is the 14 fixtures (`tests/fixtures/ladder/*.json`), the human corpus sheets (`scripts/ci/sandbox/corpus_snapshot`), read with `kicad_geometry.measured_scene_from_kicad` + `wire_nets.wire_network`, and the review pictures. The scripts are in this folder: `survey.py`, `human.py`, `rule2.py`.

## 0. What the code does today, and the gap

The roles and the plan already treat these nets as wires. Only the net style and the drawing stage discard that.

- `ladder_roles.classify` already computes `chain_rails = chain_nets & set(rails)` (line 602). These are supply nets that a block declares among its `inputs`/`outputs` and that consecutive chain parts hold, so they are a stage's output and the next stage's input. It then **drops** them from `Roles.rails` (line 694). Example: piaa's `roles.rails` is `{GND}` only.
- The plan hangs parts from them as wires: piaa `C16`/`D17` hang on wire `+5V` at host `U9.4`, bms `C17`/`C18` on `+3V3` at `L2.2`. The solver also gives such a net a `wire_y` from the row (`ladder_solve._model`, around line 664, which does not look at the style) and lands the hang tips on it.
- `placement_plan.net_style` makes every `kind` power/ground net `style="power"`. So the solver puts **no wire** on it. It reserves a 7.62 mm stub per pin instead (lines 1333-1355), adds rail-pin slots (lines 879, 994, 1290) and the obstacle rooms in `plan_routes`. `direct_workflow._route_semantic_nets` (line 663) then calls `sch_add_pin_power_terminals` for every pin.

So the plan draws a backbone, and the style and the build turn it into eight stubs. This idea has not been tried before: there is no trace of it in the spec's 4b log or in the git history. The only nearby work is `power_pull` (d1d32b2 to d28e309), which pulls parts and draws no wire.

## 1. The rule

**A supply net is drawn as one wire carrying one power symbol (a *backbone*) when all three of these hold:**
1. It is a positive or negative supply (never ground) with at least 2 part pins.
2. It is a chain rail in the roles' sense: a chain net that is also a rail, meaning it is one stage's output and the next stage's input.
3. Its pins sit on one row cluster, with at most two stragglers. The row cluster is the plan row holding most of its pins: chain parts on that row, parts hung on it, and parts hung from a host on that row. A pin counts toward the cluster only where the wire runs: on a part of the row, or on a part hung on this very net. A part hung from another wire that reaches the supply by its far pin (a pull-up, a capacitor under another) is a straggler (tightened in step 2). A straggler is any other pin, and every straggler must be on a part with at most 2 pins (an LED resistor, a capacitor, a test point). A multi-pin part on another row means the net reappears at another stage. In that case the net keeps symbols in step 1 and is split into several backbones in step 4.

**Every other power net keeps one symbol per pin.** This covers ground, rails that no stage passes on (op-amp supply pins, bias resistors) and one-pin feeds (VBUS). The criterion uses only the netlist, the block declarations and the plan's rows and hangs. It names no part.

### Rule vs the human originals (all 14 fixtures; supply nets only, ground is below)

"Engine now" is the number of symbols today, one per pin. "Human" gives the number of wire groups among the net's pins and the number of symbols on them.

| sheet | net (pins) | engine now | rule (step 1) | human | agrees? |
|---|---|---|---|---|---|
| amp (demo) | +12V (6) | 6 | symbols (a rail: supply attachments, not chain) | KiCad demos are not on this machine | ? |
| opamp (demo) | +5V (4), -5V (2) | 4, 2 | symbols (rails) | not on machine | ? |
| buck, lm317 (demos) | none (GND only) | | no change | | |
| bms_supply | +3V3 (4) | 4 | **wire**, 1 symbol | 1 wire, 2 symbols + PWR_FLAG on it | yes |
| piaa_power | +24V (2) | 2 | **wire** | 1 wire, 1 symbol | yes |
| | +5V (7) | 7 | **wire** (R32 a straggler) | 1 wire (104 mm), 1 symbol | yes |
| | +3V3 (2) | 2 | **wire** | 1 wire, 1 symbol | yes |
| | VBUS (1) | 1 | symbol | 1 | yes |
| pmod_hv | +5V (3) | 3 | **wire** | C10+L1 wired; J7 has its own symbol | close (we also join J7) |
| uno_r4_power | +3.3V (2) | 2 | **wire** (TP17 a straggler) | 1 wire | yes |
| | +5V (4) | 4 | **wire** | D2+R36+TP16 wired; U5 has its own symbol 8 mm away | close |
| | VDD (5) | 5 | **wire** (C13, TP15 stragglers) | 1 wire, 5 pins | yes |
| | VCC (3) | 3 | symbols (no block declares it) | 1 wire J5-D1-TP14 | **no** |
| tally_power | +3V3 (4) | 4 | **wire** (R24, TP15) | 1 wire | yes |
| | +5V (9) | 9 | symbols (U7 is on another row) | 6 groups (C26+U7, D3+R23+TP16, 4 single) | partly (step 4) |
| | +BATT (5) | 5 | symbols (SW6, 3 pins) | 2 groups | partly (step 4) |
| | +VIN (5) | 5 | symbols (U6 on another row) | 2 groups | partly (step 4) |
| tally_timecode | +3V3 (4) | 4 | symbols (rail) | C19+R18+U5 wired; R20 single | partly |
| gamma_preamp | VCC (5) | 5 | symbols (rail) | 5 symbols | yes |
| pico_hbridge | VCC (3) | 3 | symbols (rail) | Q1+Q2 wired; J1 single | partly |
| gamma_sipm, bitaxe | none (bitaxe uses labels) | | | | |

**Ground** stays one symbol per pin. That is also what the human does on every sheet, with two exceptions: the ground pins of one part are joined (bms U3.1+9, piaa U9.3+5, uno U3.6+13, J5.2+3), and tally_power draws grounded capacitor rows. Both belong to review cause 3, not to this rule.

**Disagreements, and whether they matter:**
- uno VCC: the jack-to-diode net sits inside the dc_jack block, and no block declares it. That matters on one net. The fix is a roles extension in step 4: a rail that is the only path from a block's seed to its sink is a chain net of that block.
- The tally_power +5V/+BATT/+VIN family: the human draws each of these as 2 to 6 local wires, and the rule keeps them all as symbols. Nothing gets worse than today. Step 4 adds the splitting.
- tally_timecode, pico: the human joins a bypass capacitor to its chip pin and joins two matched pins. These are other idioms (review causes 2 and 3) and outside this rule.
- pmod J7 and uno U5: the rule also wires a pin that the human gave its own symbol. A reader would not call this worse.

Of the 15 supply nets with 2 or more pins, 8 are wired. The human wires all 8, though 2 of them with one pin split off. Only one net the human wires fully is missed (uno VCC). No demo changes.

## 2. Where it lives

- **Roles** (`ladder_roles.py`): expose what is already computed. Add `Roles.chain_rails: tuple[str, ...]` (sorted) instead of only subtracting it from `rails`, about 5 lines.
- **Plan** (`ladder_plan.py`): add `Plan.backbones: dict[net, Backbone(pins, symbol_pin)]`, computed in `plan_and_layout`/`plan_from_record` from the rows and hangs using the rule above. Serialise it as an optional key so old fixtures still load. `symbol_pin` is where the one symbol goes: the backbone pin of the first chain part in flow order (the producer's output pin, e.g. U9.4 on piaa). Add a helper `wired_nets(plan, nets)` that returns the Connections with `style="wire"` for the backbone nets. This is new plan data built on the existing trunk/hang machinery, not a new role, because `plan_routes` already draws a net with 3 or more pins as a trunk at the height of its hangs.
- **Solver** (`ladder_solve.py`): this needs almost no change, because a backbone simply arrives with `style="wire"`. The consequences are:
  - Its pins lose the per-pin stub and slot reservations, so rows tighten.
  - It gains wire length and crossing terms. Stragglers (piaa R32/D18, uno TPs) are now pulled toward the backbone, which addresses part of review cause 2.
  - One new item: keep the existing power terminal reservation (the `power_rects` path) for `symbol_pin` only, so the one symbol is guaranteed room.
  - `power_pull` reads only `style=="power"` nets, so backbones leave it automatically.
- **Sandbox** (`scripts/ci/sandbox/sbx/ladder.py` `_placements`, `fixture_document`): apply `wired_nets` after `plan_and_layout` and before `legalise`/`describe`, and record backbones in the fixtures. Pass the backbone pins to the build by setting `NetIntent.routing="wire"` on those nets. Step 4 adds a pin subset.
- **Drawing** (`direct_workflow._route_semantic_nets`): a power net with `routing=="wire"` goes to `wire_net(semantic endpoints)`, so it joins the one grouped `sch_route_relation_connection` call. Its symbol and flags are added **after** that call:
  - One power symbol at `symbol_pin`'s wire: a new `sch_attach_power_symbol` in `mcp_extended_server.py` that writes the symbol, then reuses `flag_attachment.plan_flag_attachment` + `flag_edit.attach_flag` (the code `sch_attach_power_flags` already uses to stand a power-library symbol on a wire of its net). It prefers the reserved spot, then any free point on the wire. If neither is free, it falls back to today's terminal at `symbol_pin`, so the build never fails. A net with no library symbol gets one global label, as `sch_add_pin_power_terminals` does now (labels for power nets are allowed).
  - **PWR_FLAG**: unchanged mechanism. `sch_attach_power_flags` rides on the backbone wire, which is what the human did on bms (a PWR_FLAG on the +3V3 wire). It must run after the route call, not after terminals.

## 3. Steps

1. **Decision and style only, offline.** Add `Roles.chain_rails`, `Plan.backbones`, `wired_nets` and their unit tests, then solve plus `plan_routes` pictures (sandbox `picture`) for piaa, bms and pmod. The demos: their nets and plans come out byte-identical (they have no backbone). That *is* the demo evidence: assert identical Connections and the same cached placements.
   - Expected piaa picture: one horizontal +5V wire at U9.FB height from U9.4 to U10.VI, with C16 and D17 hanging below, L1 rising from U9.OUT to it and R32 pulled under it. +24V becomes a short J8-D14 wire, +3V3 a U10.VO-C17 wire.
   - Expected bms picture: L2-R28 become one +3V3 run, with C17/C18 hanging below (today they stand above with their own symbols).
   - A defect to expect: **D16 (piaa) and D2 (uno) sit on the row between two pins of the same backbone.** The wire must pass the diode's body, or detour around it, to reach U10/U5. That is step 2.
   - Size: 3 files, about 120 lines plus about 80 lines of tests. Risk: low (no build path touched).
2. **Plan: blocks that only feed or only load a backbone hang from it.** A block whose input is a supply with no other pin on the sheet (VBUS) and whose output is a backbone does not sit on the row. It hangs as a column on the supply side, like the human's D16. A block with no outputs fed only by a backbone (piaa power_led) hangs below it. Files: `ladder_layout.py`, `ladder_plan.py`, about 100 lines. Risk: medium (the row grammar), but only sheets with backbones change.
3. **Drawing. DONE 2026-12-04 (branch `backbone-drawing`; the solver reservation is NOT done, see below).** The `direct_workflow` routing branch, `sch_attach_power_symbol`, the solver's `symbol_pin` reservation and the flag ordering. Build piaa, bms, pmod and uno, take pictures, update `expected.json` for the changed sheets. Files: `direct_workflow.py`, `mcp_extended_server.py`, `ladder_solve.py`, about 150 lines. Risk: **high**, see section 4.
4. **Splitting and extensions.**
   - A net whose pins fall on several rows becomes one backbone per row cluster, each with one symbol (tally_power's +5V/+BATT/+VIN). This needs `Connection` to carry a pin subset, or a split name such as `+5V~2` for the remainder in the solver plus a pin list for the build.
   - A one-pin tap on a backbone becomes an attachment: the tap rule in `classify` (line 617) excludes all rails today.
   - The block-internal rail rule fixes uno VCC.
   - About 150 lines. Risk: medium.
5. **Revisit `power_pull`** (see below).

## 4. What gets worse or is at risk

- **Wire length and crossings go up by design.** piaa's +5V alone is about 100 mm in the human sheet. The checker table's wire mm rises on piaa, bms, pmod, uno and tally_power. Crossings can appear where a signal used to pass between two stubs and now meets a continuous horizontal wire (pmod +5V vs +HV is already crossed today). Numbers need a solve; I could not determine them.
- **The router does not follow the plan.** `wire_net` with 3 or more pins goes to `plan_shared_net` (the router's own Steiner tree), not the solver's planned trunk. A 7-pin backbone is the longest net these sheets have, so this is the main build risk. HANDOFF item (2) ("router follows the solver's planned wires") reduces it.
- **tally_power** builds only narrowly, and +3V3 becomes a wire reaching R24 (the power LED) and TP15. If that build breaks, the fallback is that a straggler that is a hang of another hang (R24) does not count as a straggler.
- **Symbol placement:** if the reserved spot is taken by text or flags, the symbol may land at a less natural junction. The fallback keeps the build alive.
- **Demos:** the rule leaves all four unchanged. ampac's +12V feeds collector and bias resistors that hang *above* their own wires (supply attachments). No stage passes it on, so it stays 6 symbols. Whether KiCad's own ampac drawing wires +12V I could not check (the demo sheets are not on this machine). The review's complaint there (six heights) is an alignment issue of the same family as cause 3.
- **`power_pull`:** backbones leave it, since it reads only `style=="power"` nets. It cannot be retired after step 1: uno still has J5/TP14 on the undeclared VCC net, and the other test points become wired only in step 4. Recommendation: log in check_all whether the pull re-solve fires. Retire it when it fires on no sheet after step 4, and drop the HANDOFF idea of making it always-on.

## 5. Questions for the owner

1. **May the rule rely on blocks' declared inputs/outputs?** These are written per circuit in `sbx/corpus.py`, and the intent author provides them in the companion. *Recommend yes.* They are design input, not circuit names, and roles already depend on them. Step 4 adds a structural fallback for undeclared internal rails.
2. **Wire the whole net with at most 2 small stragglers first, and split per row later (step 4)?** *Recommend yes.* It changes nothing on nets where it is unsure.
3. **ampac +12V:** leave it as symbols under this rule, and treat "a block's supply attachments share one supply line" as a separate later rule judged by picture, together with the ground baseline (cause 3)? *Recommend yes*, because it is a different idiom and the demos are the gate.
4. **Order relative to "router follows the plan":** *Recommend* steps 1 and 2 now (offline, plan only), and step 3 after or together with the router work. Step 3 can still go first if the owner accepts more fallback symbols and some detours on 4 or 5 corpus sheets.
5. **Where the one symbol goes:** at the producer's output pin, reserved by the solver (deterministic), or wherever the attachment finds room? *Recommend the producer pin*, with free placement only as the fallback.
6. **Negative supplies:** wire them under the same rule when they are chain rails, with the symbol hanging? *Recommend yes* (no fixture has one today).

## Owner's decisions (2026-11-29)

All six questions answered yes, as recommended: the rule may rely on the blocks' declared inputs and outputs; whole nets are
wired first and nets that span rows are split later; ampac's +12V stays symbols (a shared supply line is a separate later
rule); steps 1 and 2 now, step 3 together with "the router follows the solver's wires"; the one symbol goes at the producing
pin; negative supplies follow the same rule.

## Step 3 as built (2026-12-04)

Switch `KICAD_AI_SUPPLY_BACKBONE=1` only; with it unset every sheet builds as before (the 14-sheet gate is identical).

- The sandbox carries `Plan.backbones` to the build: `placement.json` gains `"backbones": {net: "REF.PIN"}` (`planned_wires.backbone_symbol_pins`, set in `sbx/ladder._placements`); `planned_wires.nets_for_drawing` gives that net's plan a `symbol_pin`.
- `DirectWorkflow._draw_planned_wires` treats a power (never ground) net whose plan has a `symbol_pin` as a wire net: its planned trunk goes in the same `sch_draw_planned_wires` write as the signal nets, and its power flags ride on that wire (`sch_attach_power_flags`, as for any planned net).
- `DirectWorkflow._attach_backbone_symbol` then puts the ONE symbol at `symbol_pin` with `sch_add_pin_power_terminals` for that single pin (the terminal planner, short-stub rule included). There is no new `sch_attach_power_symbol` tool: the planner already finds the place next to the planned wire. A flag that found no place on the wire is wired to the net by the router.
- A backbone net whose plan is rejected, or whose pins do not match the sheet (`tip_mismatch`: a test point the build moves after the solve), falls back to today's symbol on every pin and is listed under "fallback nets".
- Not done: the solver's `symbol_pin` reservation. The solver refuses a pin in two nets ("pin belongs to multiple nets"), so a one-pin power net for the symbol pin cannot be added from outside; the reservation needs a model change in `ladder_solve.py` (a stub/slot reservation for one pin of a wire net, which invalidates the solver cache for every sheet). Until then the planner finds room at the producing pin; on piaa, bms and pmod it did.
- Open: test points the roles leave in `other` are moved by the build (`others_column`) after the solve; keeping them where the plan hung them gives them no terminal room (tally_power TP16 and uno TP15 fail with no exit), so nets with such pins stay symbols (tally_power +3V3, uno +3.3V and +5V).

## Test points on a backbone, as built (2026-12-06, branch `backbone-testpoints`)

What moved the test points: not the build and not the page fit but the sandbox harness's `others_column`
(`sbx/ladder.py`, called in `ladder_pose` and `sbx/run.py`). It parks every part in `roles.other` in a row below the sheet,
because the solver places no such part. A test point on a supply rail is in `roles.other` (the tap rule excludes rails). With
the switch on, `hang_from_backbones` hangs a test point on a backbone net as a tap, so the plan and the solver DO place it
and the backbone's wire is planned to its tip; but `ladder_pose` still held the original roles, so the harness parked it, and
`planned_wires.derive_translation` rejected the net as `tip_mismatch`. The test points on nets drawn as symbols (+5V on
tally_power, VDD and VCC on uno) are not in the plan and stay parked, as before.

What changed:
- `sbx/ladder._layout` reports the one-pin `other` parts that sit on a backbone net and that the placement placed;
  `ladder_pose` takes them out of `roles.other`, so they stay where the solver put them. Any other part stays parked (a
  part with two pins, or one the placement placed on no backbone: gamma_preamp's C5 did change when this was wider, so it
  is not).
- The one symbol of a backbone stands ON the wire (`sch_attach_power_symbol`, new: the flag planner's place search, wire
  cut at the symbol's pin, symbol standing up, near the producing pin), not on a stub from the pin; the stub crossed a
  neighbour's ground leg on tally_power. With no free run, or a negative rail, the pin gets today's terminal.
- Backbone symbols are placed after every other supply and ground terminal.
- A flag that finds no place on a backbone's wire gets a terminal of its own (like a flag on a symbol net) and no longer a
  router connection: the router does not know the planned wire and refused it as a conductor of unknown ownership (uno +5V).
  That flag's terminal is a second +5V symbol on uno; the net is still one wire with one symbol on the circuit.

Result with the switch on (wire mm / corners / crossings / fallback nets), main before to after: tally_power 294.6/16/1/1 to
299.7/15/1/0; uno_r4_power 833.1/24/4/2 to 834.4/26/5/0; piaa_power 184.2/7/0 to 179.1/6/0; bms_supply and pmod_hv
unchanged; the other eight sheets unchanged; the switch off is byte-for-byte today's gate. uno has one crossing more than
switch-on before: the backbone wire R36 to D2 to U5 now exists and R38's drop crosses it (the solver planned it so; the
switch-off sheet also has 5). The one-symbol-per-pin fallback for a single unreachable pin (option b) was not needed.
The failure of the earlier attempt (other nets' terminals with no exit) did not reproduce.

## Backbone polish, as built (2026-12-06, branch `backbone-polish`)

Four picture problems with the switch on; none touched `ladder_solve.py`, `ladder_plan.py` or `placement_refinement.py`.

- **Captions** (`wire_labels.plan_caption`): a caption now keeps 5.08 mm sideways and 2.54 mm above or below from the captions
  already written (the ordinary 0.8 mm clearance only when no place keeps that), and the smallest block writes first, so a block
  that stands inside another's extent on a rail takes the place over its own parts. Cause: piaa's Buck block spans U9..D17 and holds
  Usb Diode's extent; captions were 0.8 mm apart and read as one phrase ("Power Led Ldo"). Changes switch-off pictures too (piaa,
  pmod_hv, tally_power).
- **Flag with no place on a backbone** (`flag_attachment.plan_flag_attachment(name_hidden=True)`, used by `sch_attach_power_flags`):
  a flag on a wire has its name hidden (`flag_edit`), yet the planner reserved room for the name (4.4 mm up or down, 8.6 mm wide). When
  no place has room for the name, a second search reserves the graphic alone. uno's +5V backbone (a 1.27 mm jog between R36, D2 and
  U5) had none, so its flag got a terminal of its own (a second +5V symbol).
- **Symbol search** (`upright_only`, `sch_attach_power_symbol`): the best place by reach was a sideways one (rotation 90), which the
  tool then refused, hiding the upright places farther on the wire.
- **pmod +5V loop** (`planned_wires.straight_trunk`, `plan_drawing`): the solver draws a net's trunk at the height of its hung parts
  with a leg up from each pin on another row (J7.1 and L1.1 on one row, C10 a row below: a U around C10). For a backbone the
  build also tries one straight wire along the row most pins are on with the other pins dropped to it, and keeps it where
  `shape_price` (length, 50 mm a crossing, 2 mm a corner) is lower and `validate_net` passes. Only backbones are tried, so switch-off
  sheets cannot change.
- **bms output capacitors: not fixed, a solver change.** C17 and C18 hang 8.89 mm apart (body 3.8 mm plus `gap_mm` 2.54 mm plus
  rounding to the grid); their texts need about 4.1 mm each (`text_widths` in the fixture is 4.14), plus the field placer's
  `GAP_MM` 1.05 and `MARGIN_MM` 1.0. Required in `_solve`, in the hang loop: for hung parts sharing (wire, side), consecutive by rank,
  `left(b) >= right(a) + gap + text_widths[a] + 2.05 mm`; and for the last of them the same room to the next body or wire on that
  row. The solver has no text widths today (the heuristic layout takes `text_widths` and does not use them).

## Text room beside backbone hangs, a repair after the solve, as built (2026-12-11, branch `text-room-repair`)

The five attempts on `backbone-hang-spacing` put the rule into the joint solve and reshuffled unrelated sheets. Here the joint
solve is untouched; the rule is used after it, in the pattern of the wire polish (`backend/schematic/ladder_wires.py`,
`repair_text_room`, called in `sbx/ladder._placements` before the polish, only for a plan with backbones;
`KICAD_AI_TEXT_ROOM_REPAIR=0` turns it off).

- `ladder_solve.py` gains one hook and nothing else: `_REPAIR_RULE`, None in every joint solve, called inside `_solve` after the
  anchors with the model's pieces (and a `costs` list that joins every objective at the power pull's weight). The repair sets it
  for its pinned call only.
- **Rule** (the branch's geometry): two parts hung above or below their wires, at least one on a backbone, side by side by gap
  + the left part's text width (`text_widths(intent)`) + 2.05 mm, or one above the other by gap + 1.27 + 2.05 mm.
- **Trigger, narrowed (attempt 2).** Attempt 1 repaired every pair short of the rule. With the switch on that rule finds short
  pairs on bms, piaa (8), tally_power (1) and uno (1), and only bms has a text collision; the repair fired on tally_power
  (accepted, TP15 moved, 297.2 to 309.9 mm) and on bms it found no placement (C17/C18, also short of the rule, cannot be spread
  between their pinned hosts). Attempt 2 repairs a short pair only where one of its parts' text has no place at all among the
  field placer's candidates (`field_placement`'s inner and outer rings, beside, above, below, at the tight margin 0.3 mm), clear
  of the placed bodies, the solver's wires and the room of a power symbol (5.08 by 2.54 mm) at each pin of a power net. On the
  five sheets that is D9 on bms alone; every text of piaa's, tally_power's and uno's short pairs has a place.
- **Repair.** The part whose text has no place is freed, every other part pinned (`anchors=`); the rule is hard for its short
  pairs, and every other pair with a free part may get no shorter than it was; a free part's move costs as much as wire. Then
  at most three widenings: its neighbours on its wire; the pairs' other parts and their wire neighbours; parts whose bodies lie
  within 4 grid steps, free to move 2 (`around=`). Accepted only when those pairs keep the rule, no pair is shorter, every text
  that had a place still has one and the stuck one has one, and wires through a body, shorts and crossings are not higher;
  otherwise the joint solve's placement stands, the same object.
- **bms**: D9 alone moved down 19 grid steps (its SW drop crosses FB: rejected); no wire neighbours (same try); the pairs' other
  parts was needed: C17 and C18 hang above the +3V3 wire instead of below it.

Result with the switch on (wire mm / corners / crossings, field collisions): bms_supply 245.3/11/0, 3 to 289.6/12/0, 0;
piaa_power 174.0/5/0, pmod_hv 201.9/9/2 (2 fallback), tally_power 297.2/14/1, uno_r4_power 826.8/25/5: unchanged (the repair
does not fire there). The switch-off gate (full `check_all.py`, cold, 2026-12-11) matches `expected.json` on every row, 13 of 14 (bitaxe the known failure).

What got worse: bms is 44 mm longer and one corner more; the output capacitors stand above the converter's row with the +3V3
wire rising over them and coming back down to R28 (a U over the PWR_FLAG), the +3V3 symbol hangs under the wire, and the
"Feedback" caption moved over C24 and L2. D9's value is now clear and readable. The picture trades a collision for a less usual
shape; the owner judges. The text check is an estimate of the field placer (it knows no other text and no symbol it has not
been told about), so it can miss a text that collides only with another text.

## Room for a part's own text on any sheet, as built (2026-12-12, branch `text-room-all`)

Switch `KICAD_AI_TEXT_ROOM_ALL=1`, off by default; unset or `0`, every sheet is built as before. Not a re-solve of the
placement: the cheapest mechanism that worked is more places in the field placer (`backend/schematic/field_placement.py`,
`_room_candidates` and `_make_room`, called in `plan_fields` after `_clear_of_wires`). `ladder_solve.py`, the plan and
`repair_text_room` are untouched, so the solver cache stays warm.

- **Trigger:** after the field solve, a text whose chosen place still collides (with a wire, a symbol, a pin, a fixed text
  or a junction, or with another chosen text): exactly what the gate counts as a field collision. A sheet with none is
  not touched (checked: 12 of the 13 building sheets give the same schematic, uuids and write order aside).
- **Wider places:** the four sides again, every half grid step (0.635 mm) from the first ring (1.05 mm) out to 10.16 mm,
  slid along the symbol (above and below: from the text's end 1 mm over the symbol's left end to its start 1 mm over the
  right end; beside: from a line above the symbol to a line below it). Only places clear of everything at the normal margin
  (1.0 mm) are kept, the part's own pin stubs included; the 24 cheapest, priced at the gap from the symbol plus a fifth of
  the distance off its axis (0.6 per mm) and the side's preference.
- **Choice:** the stuck texts gain those places; a text whose chosen place lies on one of them may move among its own
  places; every other text keeps its place (its row is cut to its chosen place). That small choice is solved again (the
  same CP-SAT model) and taken only when the sheet's collisions fall; else the first choice stands.

Result (wire mm / corners / crossings / throughs / field collisions / fallback nets): with rule 4 on
(`KICAD_AI_FLAT_SIBLINGS=1`), demo_opamp 315.5/8/0/0/1/0 to 315.5/8/0/0/0/0: the op-amp's 37 mm value text no longer
lies on its -5V stub; it stands under the op-amp, below the -5V symbol (about 9 mm below the pin tips), and the -5V text
moves to the symbol's right. Default state, gamma_sipm 328.9/14/0/0/1/0 to 328.9/14/0/0/0/0: Q4's value (a 13 mm part
number, on TH1's pin) moves to Q4's upper right, over R20's reference. With the backbone on, bms_supply 207.0/6/0/0/1/0 to
207.0/6/0/0/0/0: D9's value (on L2's reference: a text-on-text collision) moves left, beside C24, and C24's value moves
under C24. No other sheet changes, with the switch alone or with rule 4.

What got worse: block captions are written after the fields and avoid them, so they shift: on gamma_sipm "Bias
Transistors" and "Bias Filter" move right a few mm; on bms the "Feedback" caption, which had no place before, now appears
above D9's value inside the output filter, away from the feedback divider. A text moved to a wider place is further from
its part (up to 10 mm) and can stand nearer another part's text (sipm: Q4's value just above "R20"; bms: D9's value beside
C24). The owner judges the pictures.

## Backbones per rail, as built (2026-12-13, branch `backbone-rails`)

Measured on 2026-12-12 (HANDOFF, "Backbone stays off"), the global switch made piaa_power clearly better, bms_supply
and pmod_hv worse and tally_power and uno_r4_power mixed. So the question is per rail: which backbone is worth a wire.

### Phase 1: the rails the backbone code selects today

`supply_backbones` (`ladder_plan.py`) picks them; with `KICAD_AI_SUPPLY_BACKBONE=1` the plan is then laid out again
(`hang_from_backbones`). Measured on the plans the sandbox makes (corpus geometry, `back_runs` applied, rules 1 to 4 at
their defaults). "Line parts" are the chain parts of the plan's lines (`ladder_lines.plan_lines`) with a pin on the
rail; "span" is their index range on that line; "neighbours" says whether two of them stand next to each other (the
row is the wire between them); "hung" counts two-pin parts off the line hung on the rail's wire. "Human" is what the
person drew for the same net (wire groups among its pins, read from the corpus sheet).

| sheet (verdict on) | rail (pins) | line parts, span | neighbours | hung on it | other pins | human | test |
|---|---|---|---|---|---|---|---|
| piaa_power (better) | +5V (7) | U9, U10 at 3..4 of J8-D14-F7-U9-U10 | yes | D16, C16, D17, R32 (4) | L1 (far pin of a hang on another wire) | 1 wire, 1 symbol | **wire** (clause 1) |
| | +24V (2) | J8, D14 at 0..1 | yes | none | none | 1 wire, 1 symbol | **wire** (clause 2) |
| | +3V3 (2) | U10 at 4 (the line's end) | no | C17 (1), hung from U10 | none | 1 wire | **wire** (clause 2) |
| bms_supply (worse) | +3V3 (4) | L2 at 2 (the line's end) | no | C17, C18, R28 (3; R28 stood upright there by rule 2) | none | 1 wire, 1 symbol + PWR_FLAG | symbols |
| pmod_hv (worse) | +5V (3) | J7, L1 at 0..1 | yes | C10 (1) | none | C10+L1 wired, J7 its own symbol | symbols |
| tally_power (mixed) | +3V3 (4) | U6, a group on its own | no | C24 (1) + TP15 (one-pin tap) | R24 (hung from D4) | 1 wire, 1 symbol | symbols |
| uno_r4_power (mixed) | +5V (4) | R36, U5 at 3..4 | yes | D2 (1) + TP16 (tap) | none | D2+R36+TP16 wired, U5 its own symbol | symbols |
| | +3.3V (2) | U5 at 4 (the line's end) | no | TP17 (one-pin tap) | none | 1 wire | symbols |

No backbone net is a `back_runs` net (pmod's label nets are +HV and -HV, which are not chain rails), so that candidate
separates nothing. The candidates checked:

- "the line runs along it" alone: keeps piaa +5V and +24V, but also pmod +5V and uno +5V (worse / mixed).
- "at least two two-pin parts hung on it" alone: keeps piaa +5V, but also bms +3V3 (worse).
- "not when rule 2 stands a part on it": drops bms +3V3 only; pmod, tally and uno stay.
- **"the line runs along it and at least two two-pin parts hang on it"** keeps piaa +5V alone: it separates the rails
  of the better sheet from those of the worse and mixed ones. bms +3V3 fails because only L2 of the line is on it (the
  rail ends the line; rule 2 took R28 off the row), pmod +5V and uno +5V because one part hangs on them.
- Attempt 1 was that test alone. piaa then had +24V and +3V3 as symbols: one row and the +5V wire as with the switch on,
  but 177.8/7/0 (switch off 174.0/8/1, on 174.0/5/0) and C17, hung on +3V3 with a symbol at each pin, stood beside the
  input connector 110 mm from its regulator. Attempt 2 added "a two-pin rail: a line part and a two-pin part hung on it
  from that part" (163.8/5/1: C17 at U10, but +24V's connector crossing came back). Attempt 3, as built, also takes a
  two-pin rail between line neighbours: a point-to-point supply between parts that stand next to each other is one short
  wire.

**Where the person disagrees:** the person draws every one of these eight rails as a wire (pmod +5V and uno +5V with
one pin split off to its own symbol). The test keeps three. The five it drops are the ones where the engine's backbone,
as the solver places it today, made the sheet worse or no better (bms: the output folds under the inductor; pmod: a
crossing more; tally and uno: longer, crowded ends). So the test says where the backbone helps the engine now, not
where a person uses a wire.

### The test

`ladder_lines.rail_backbones` (`backend/schematic/ladder_lines.py`, about line 688), switch `KICAD_AI_BACKBONE_RAILS=1`
(off by default; it implies the backbone machinery, `KICAD_AI_SUPPLY_BACKBONE` need not be set; with both set the
filter applies). A backbone found by `supply_backbones` stays when (1) two parts next to each other on one line of the
plan both have a pin on it and at least `BACKBONE_RAIL_HANGS` (2) two-pin parts off the line hang on its wire, or (2)
it has exactly two pins, on two parts next to each other in the plan: line neighbours, or a line part and a two-pin part
hung on the rail from it. Every other backbone keeps a symbol on every pin. `ladder_lines.plan_rail_backbones` is
`plan_and_layout(..., backbones=True)` with the filter at both of its steps (the first plan and the plan after
`hang_from_backbones`); when nothing is kept it returns the switch-off plan itself. The sandbox chooses the planner in
`sbx/ladder.plan_and_layout`. The filter lives in `ladder_lines.py`, not `ladder_plan.py`, because `ladder_plan.py`'s
source is part of the solver cache key: neither that file nor `ladder_solve.py` changed, so every sheet with no kept
backbone gives the very plan, cache key and placement of the switch off.

### Result

Gate with `KICAD_AI_BACKBONE_RAILS=1`, all 14 sheets (exit 0, 13 built, bitaxe the known failure): only piaa_power
changes, to exactly the unfiltered switch-on sheet (its plan is the same: all three of its backbones pass, solve cached):
174.0/8/1 to 174.0/5/0, throughs 1 to 1, body 141 x 21 to 150 x 24 mm, power symbols 27 to 19. bms_supply, pmod_hv,
tally_power and uno_r4_power come out identical to the switch off (same `placement.json`, same schematic up to uuids
and line order; cache hits), as do the other eight. The no-switch gate matches `expected.json` (exit 0).

What got worse: nothing against the switch off on the 14 sheets. Against the unfiltered switch, tally_power loses its
flatter body (86 to 70 mm tall with the switch on) and uno_r4_power its one-wire output rail. On piaa the "Ldo" caption
stands over the power LED and D14's reference stands apart from its value (as with the switch on). The test's margin is
thin: pmod +5V and uno +5V fail clause 1 by one hung part; a sheet with two capacitors on such a rail would pass. The
fixture plan of bms_supply predates rule 2 (R28 on the row), so on the fixture the test keeps bms +3V3: with
`KICAD_AI_FLAT_RETURNS=0` bms would get its backbone back.
