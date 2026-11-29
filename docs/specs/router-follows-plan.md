# Design: the router follows the solver's planned wires

Main @ 1f364bc. This is a read-only study. No build, solve or check_all was run. The evidence comes from existing runs (`.work/runs/20261129T18*-check-*`, plus uno `20261129T071651Z`, which built, and five failed runs) and the solver cache (`.work/cache/placements/*.json`). The scripts are in this folder: `measure.py` (planned vs drawn, per net, output in `per_net.tsv`), `audit.py` (would the planned wires pass on the built sheet?) and `audit_failed.py` (the same check on placements whose build failed).

**Recommendation: option (a).** Draw the solver's own wires in one batched, validated write, before the terminals. Hand a net to today's router only when it has no plan or its plan fails validation. Put the whole path behind a switch that is off by default.

## 1. What the solver knows

`ladder_solve.legalise` returns `Placements.wires` (built in `drawn_routes`). These are **full polylines in mm** for every net with `style=="wire"` whose pins all sit on parts the plan places: the trunk, each pin's lead and drop, feedback runs, and a stack's junction wire. Side rows, lanes, taps and hangs are all included, because they all come out as trunk plus legs.

What the solver does not legalise:
- **Power nets.** It draws no wire for them. It only reserves a 7.62 × 2.54 mm straight stub per pin, kept clear of bodies and foreign wires.
- **Label nets.** It reserves a 5.08 mm conductor.
- **Pins on parts outside the plan.** These get a T-estimate from `ladder_plan.attach_unplanned`, which only the checker uses. The build then moves those parts again (`sbx/ladder.others_column`, not the checker's `others_row`). Measured: tally C19 and uno TP14 sit elsewhere on the sheet than the plan assumed.

The wires are stored in the cache, but `sbx/run.py` throws them away (`moved, note, _wires = …`, then `poses_from_symbols`), and `placement.json` carries no wires.

Coverage, measured on 10 built sheets: all 73 wire nets have solver polylines. Every planned pin tip lands on the real KiCad pin tip after a single translation (100% on 8 sheets; 94% and 98% on tally and uno, where one part was moved after the solve). The translation is the layout shift plus a 3.81/5.08 mm anchor convention, so the build has to derive it from the pin tips. It cannot simply reuse the shift.

**Planned vs drawn today (measured):**

| sheet | wire nets | identical | drawn length on the plan | planned / drawn mm | planned / drawn corners | largest differences |
|---|---|---|---|---|---|---|
| buck | 5 | 5 | 100% | 40.6 / 40.6 | 0 / 0 | — |
| lm317 | 8 | 2 | 67% | 177.2 / 170.2 | 11 / 10 | adj, rect: router 3 corners where the plan has 2 |
| opamp | 7 | 4 | 50% | 172.7 / 163.8 | 6 / 4 | out: router shorter (35.6 vs 40.6) |
| ampac | 11 | 7 | 80% | 242.6 / 234.9 | 14 / 10 | |
| piaa_power | 4 | 4 | 100% | 39.4 / 39.4 | 0 / 0 | — |
| bms_supply | 6 | 3 | 67% | 149.9 / 142.2 | 10 / 7 | VIN: 0% of it on the plan |
| gamma_sipm | 8 | 4 | 69% | 280.7 / 312.4 | 13 / 10 | **N_Q4_2: 76 → 116 mm, 3 → 5 corners** (the review's U-loop) |
| pmod_hv | 3 | 1 | 82% | 142.2 / 137.2 | 8 / 5 | −HV |
| tally_timecode | 10 | 4 | 52% | 315.0 / 304.8 | 15 / 17 | LTC_RX +7.6 mm, 2 → 4 corners; MIC_PASSTHROUGH 3 → 6; VREF: router 12.7 mm shorter |
| uno_r4_power | 11 | 5 | 72% | 557.5 / 520.7 | 14 / 17 | OFF +12.7 mm; N_C14_2 2 → 5 corners; ISL_VCC: router 32 mm shorter |
| **total** | 73 | 39 (53%) | 69% | 2118 / 2066 | 91 / 80 | |

The router matches the plan exactly on about half the nets. Where it differs, it goes both ways:
- It is **shorter** on the demos and on some trunks (VREF, ISL_VCC). The plan always puts a lead of at least one gap before a drop and uses a trunk-and-drops shape. The router draws L shapes and Steiner trees.
- It **detours** on the harder corpus nets (gamma Q4 base, tally, uno).

**Would the planned wires pass on the real sheet?** I tested them against the measured scene: real bodies, pins, power symbols and wires.
- The real symbol graphics sit inside the solver's bodies on every part the solver placed (largest protrusion 0.0 mm; 0.25 mm only on the two parts moved after the solve). So the box gap does not matter.
- **6 of 92 planned nets** across the 15 sheets (10 built, 5 failed) have a conflict. Every one is with something the build places on its own, after the solve:
  - a GND terminal (tally #PWR07, pmod #PWR05 and its stub, gamma_preamp #PWR06, tally_power #PWR24);
  - a riding PWR_FLAG (bms #FLG2);
  - a label stub (bitaxe SCL);
  - one estimated, pre-route text box. Fields are placed after routing.
- On the failed placements, the planned wire for the net that broke the build is clean for pico `A`, tally_power `N_R28_1`, uno `ISL_VCC` (#FLG3) and bitaxe `SW` (Q2). Only gamma_preamp `N_R4_2` runs through a GND symbol, which the terminal stage put there.
- Terminals leave their straight reservation often: 15 to 35% are doglegs on corpus sheets (uno 13 of 31).

## 2. Options

| option | what changes | size | risk | effect on the failure classes |
|---|---|---|---|---|
| **(a) draw planned wires, router as fallback** | Carry the wires to the build. A new batched tool `sch_draw_planned_wires` validates each net and writes it. The wires go on the sheet **before** labels and terminals. Unplanned and rejected nets go to today's grouped call unchanged. | ~300 lines + ~100 test | medium (the picture changes) | Body and stub failures go away on planned nets, because the solver proved them clear and the terminals now avoid the wires. The result is deterministic: integer CP-SAT output, with no node or float step. Detours go (gamma −39 mm, uno OFF −12.7 mm). Supply-backbone step 3 becomes straightforward. |
| (b) libavoid with checkpoints | A new node script on `libavoid-js` 0.5.0-beta.5. It exposes `Checkpoint`/`setRoutingCheckpoints` and `JunctionRef`; the `elkjs-libavoid` wrapper the engine uses today does not. Feed it planned corners and junctions, and power-stub reservations as obstacles. | ~200 JS + ~150 Py | medium-high | It comes close to the plan, but nudging and penalties still move segments. The floating-point and platform drift stays, routes can still fail validation, and the 60 s timeout risk stays. |
| (b′) planned junctions as point endpoints | `sch_route_relation_connection` already takes `point1`/`point2`, and `direct_junction_route` keeps axis-aligned legs straight. Send each pin→junction leg of the plan's tree. | ~60 lines | low | It fixes the topology (no U-loops between branches), but the router still owns the legs. A partial fix. |
| (c) hybrid by net class | Planned wires for trunks, hangs, stacks and backbones; the router for 2-pin nets. | like (a) | medium | The 2-pin differences point both ways (router better on opamp `out` and the lm317 diode nets, worse on uno OFF and tally DET_OUT). It keeps platform drift and leaves the remaining 2-pin route failures unsolved. Not a principle worth having. |

(a) is the only option where the wire the checker scores is the wire on the sheet, so the solver's objective finally prices what gets drawn. Its weak spot is the plan's own wire shape (the demo lengths). The fix for that belongs in the solver (step 3), not in a second brain. Option (b′) is a reasonable fallback router later on.

## 3. The seam

- **Data.** `placement.json` gains an optional `"wires"` key in the format `ladder_fixture.wires_from_json`/`load_wires` already reads, with one addition: each route names its end pins as tokens (`"ends": ["U1.3", …]`), so the build does not depend on the fixture's net order. It is produced in `sbx/run.py` (`ladder_placement`, `corpus_placement`) from `LadderResult.wires`. The wires stay in the solver frame.
- **Frame and validation.** `sch_draw_planned_wires(nets, wires)` in `mcp_extended_server.py` does this in order:
  1. Derives the translation by matching every planned pin to its real tip. They must all agree to 1e-3 mm, otherwise that net falls back.
  2. Validates with the predicates that `sch_route_relation_connection` already uses, factored out: `_segment_hits_bounds` against measured bodies (the `drawn_body_bounds` path), foreign pins, `connects_or_overlaps` against conductors already drawn, and text reservations (estimated text only warns, as today).
  3. Writes every accepted net in one transaction with MCP Pro's `wire_block` + `_transactional_write_to_schematic` (the pattern of `sch_add_pin_net_labels`). It writes coordinates **unsnapped**, because 464 of 8426 cached route coordinates are off the 1.27 mm grid (pins with off-grid offsets). Snapping them would detach the drops.
  4. Returns the rejected nets with a reason.
- **Order** in `DirectWorkflow._route_semantic_nets`:
  1. planned wires;
  2. labels;
  3. power terminals. `terminal_sheet` already sees every wire on the sheet, and the solver kept the straight 7.62 mm exit free.
  4. `sch_attach_power_flags`. Riding flags are excluded from validation as they are today (`riding_flags`) and ride on the planned wires.
  5. the grouped router for the rest;
  6. `sch_add_missing_junctions` (the existing stage puts dots on the trunk T's);
  7. fields.
- **An illegal planned wire** falls back to the router for that net only. `routing-policy.json` records `"routing_engine": "solver_plan"` or `"fallback:<reason>"`, and check_all gets a "fallback nets" column. A fallback is a signal of a plan or solver defect, not a silent repair.
- **After the build**, the netlist, connectivity, ERC and visual-QA gates stay exactly as they are.
- **Supply backbones**: a backbone arrives as a `style="wire"` net, so it is drawn as its planned trunk, and `sch_attach_power_symbol` adds the one symbol at `symbol_pin` afterwards.

## 4. Performance (measured from the run logs)

| sheet | `sch_add_wire` calls, mean latency | router call | terminal calls |
|---|---|---|---|
| ampac | 44 × 103 ms | 3.6 s | 3.8 s |
| tally_timecode | 51 × 84 ms | 3.8 s | 2.6 s |
| uno_r4_power | 89 × 238 ms | 15.3 s | 16.8 s |
| bitaxe_power | 55 × 1.5 s | 60 s (timeout) | 53–59 s in one call |

The cost per call grows with sheet size, because every call re-reads and rewrites the file. Option (a) replaces libavoid plus one call per segment with one validated transaction. Estimate: bitaxe's wires drop from more than 60 s to a few seconds. **The terminals need the same batching:** 53 s on bitaxe in any option. A batched writer exists already (`wire_block`). No new MCP Pro tool is needed.

## 5. Steps

1. **Smallest step**, about 2–3 days, ~300 lines:
   - the switch `KICAD_AI_ROUTE_FROM_PLAN=1`, off by default;
   - carry the wires (`sbx/run.py`, `placement.json`, `direct_build.build_direct(planned_wires=)`);
   - `sch_draw_planned_wires`;
   - the workflow branch and the new order.

   Solver files do not change, so the placement cache stays valid and the placements are byte-identical. Prove it on **demo_opamp** (the gate: 3 nets differ, plan +8.9 mm) and **corpus_gamma_sipm** (the N_Q4_2 U-loop, −39 mm). Deliver before/after pictures, the per-net source and the build seconds. Unit tests: tip matching, validation rejection leading to fallback, and one-transaction writing.
2. **All 14 sheets** with the switch on, about 1 day plus one check_all: the 14-row table with fallback counts, and batched terminal writes so bitaxe gets past the timeout.
3. **Plan shape where the router beat it**, about 2–3 days, solver files: allow an L for a sideways pin instead of lead, drop and trunk; reconsider the trunk height on VREF and ISL_VCC. It is measured by the checker first with no build, then by pictures. Risk: this changes the placements on all 13 sheets.
4. **Flip the default** after the owner's picture review. The router stays for unplanned nets and fallbacks; `route_with_priced_crossings` stays.
5. **Supply-backbone step 3** on top.

**What must stay switchable:** the env switch (off means today's path exactly), the per-net fallback, and `expected.json` untouched until the flip. Steps 1–2 change no solver source, so nothing the 13 building sheets depend on moves.

## 6. What gets worse or is at risk

- **The demo counts.** Drawing the plan as it stands adds +23.6 mm and +7 corners over the four demos (lm317 +7 mm, opamp +8.9 mm, ampac +7.7 mm). This is a small count change for the owner to judge by picture; step 3 targets it. VREF (+12.7 mm) and ISL_VCC (+32 mm) also get longer.
- **The plan's faults become visible.** The router no longer hides a poor plan: bitaxe's planned 40 crossings would be drawn. That is honest, but its picture gets worse.
- **Nets on parts outside the plan** (the T-estimates) stay with the router until the build places "others" the way the checker does.
- **Dogleg terminals** may lose room they used to take. The straight exit is reserved, but the doglegs were often the planner's choice.
- **Off-grid coordinates** must be written unsnapped. A wrong snap would split a net (the netlist gate catches it).

## 7. Questions for the owner

1. Is the drawn wire the solver's wire, even where the router drew shorter (demos +7–9 mm, +1–4 corners each)? *Recommend yes, judged by picture, with step 3 to close the gap.*
2. When a planned wire fails validation, should that net fall back to the router (or the build fail)? *Recommend fallback, logged and counted in check_all.*
3. Is the fallback today's router, or libavoid with checkpoints (b)? *Recommend today's router for now; (b′) later if fallbacks are frequent.*
4. Is the condition for flipping the default "13 still build, demos not worse in the picture"? *Recommend yes.*
5. Should this go before supply-backbone step 3? *Recommend yes: backbone step 3 rides on step 1.*
6. May estimated text yield to planned wires (fields move afterwards), as it does today? *Recommend yes.*

## Owner's decisions (2026-11-29)

Yes to all six: the drawn wire is the solver's wire even where the router drew shorter, judged by picture; a planned wire
that fails validation falls back to the router for that net, logged and counted in check_all; the fallback is today's
router; the default flips when the 13 sheets still build and the demos are not worse in the picture; this goes before
supply-backbone step 3; estimated text gives way to planned wires.
