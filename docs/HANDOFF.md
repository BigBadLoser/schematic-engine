# Handoff: where the schematic engine stands

Read this first, then `docs/specs/ladder-placer.md` (the specification: rules, the plan/legaliser seam in 4b, multi-unit
parts in 4c, and a record of every solver experiment with its numbers). Last updated 2026-11-29.

## What the engine is for

It draws a KiCad 10 schematic from a netlist so that a person would accept it as drawn by hand. It is judged against
KiCad's demo sheets and a corpus of open-hardware sheets, by pictures first and counts second.

## Where it is used (read 2026-11-29 from the companion repository's v3 specification)

The engine is the drawing half of BigBadLoser/kicad-ai-engineering-companion, a Windows desktop assistant for KiCad 10
("the model chooses intent; deterministic software performs mechanics"). What that means for this engine:

- **Its input comes from a language model**, as a semantic design: functional blocks (members, category, purpose),
  interfaces (a rail, a bus, a signal; kind and participants) and relationships. Blocks will exist; whether each
  block's inputs and outputs are stated as cleanly as the hand-written ones in `scripts/ci/sandbox/sbx/corpus.py` is
  not settled: the companion has no code yet that builds this engine's intent (its main branch is read-only).
- **Whole new sheets come first (owner, 2026-11-29):** a design and its requirements are discussed, then a new sheet is
  made; changes and additions to an existing sheet come later as a project progresses. So drawing a whole sheet from
  nothing is the right first target; drawing a block into existing work, and hierarchy (POWER, MCU, DISPLAY as
  sheets), are later items.
- **How microcontroller sheets are meant to work (owner, 2026-11-29):** the sheet is cut into its blocks, joined by
  label stubs; the engine as it is, with its rules, runs on each block; the blocks are then arranged. Pieces: the
  blocks come from the intent; a cut rule (a net crossing a block boundary becomes a label stub on each side, supply
  nets stay power symbols); the per-block run (exists; a hub block with many label stubs is untested); the arrangement
  of blocks as titled regions on a grid (missing: the old block floorplanner went with the trial loop). Human
  baselines: `docs/reviews/2026-11-29-mcu-baselines.md`.
- **Microcontroller sheets with named nets are central**, not a later extra; the corpus is mostly power and analogue.
- **It runs on the user's Windows machine** while they wait; results must not depend on the platform (Windows and
  Linux have already differed on two sheets), and minutes per sheet is slow for a conversation.
- The specification asks for: consistent signal flow, local wires, meaningful net names, clean alignment, reasonable
  spacing, useful headings.

## How the owner wants the work done

These are standing rules from the owner; keep them.

- **Readability over compactness.** A crossing is a readability fault, but some crossings are necessary: crossings are
  priced (50 mm of wire each), never banned. A wire through a body is priced at 150 mm, a short at 300 mm.
- **General rules only.** No rule may name a circuit or a part. A fix must be a rule that would apply to any sheet.
- **Established libraries over home-made heuristics** (CP-SAT for placement, KiCad and MCP Pro for drawing). Downloading
  packages and cloning repositories is fine.
- **Evidence with every change:** the 14-fixture table (below), pictures for sheet changes, and a plain statement of
  what got worse. The four demos must not get worse **in the picture** (owner, 2026-11-29): a small change in counts
  (a few mm, a corner) that a reader would not call worse is acceptable for a general rule, and the owner judges the
  before/after pictures. Their sheets are the regression gate.
- **Labels only for power nets** until the microcontroller fan-out work starts.
- **Time every real-sheet test** (placement seconds and build seconds) so the direct path can be compared over time.
- **Working style:** one orchestrating session reviews and merges; cheaper agents implement in their own git worktrees
  under `.worktrees/` and hand back with tables. Resume a finished agent with a new item rather than starting a fresh one
  (a fresh agent has to rebuild its context, which costs the most). Agents commit on their branch only; the orchestrator
  merges to `main` and pushes (standing permission).

## Layout of the repository

| path | what it is |
|---|---|
| `backend/schematic/ladder_roles.py` | roles: chains, rails, trunks, hangs, rungs, lanes, stacks, clamps, units |
| `backend/schematic/ladder_plan.py` | the plan (rows, hangs, spans, columns; no coordinates) and `plan_routes` |
| `backend/schematic/ladder_layout.py` | the heuristic layout of a plan: the baseline the solver is scored against |
| `backend/schematic/ladder_solve.py` | the CP-SAT legaliser; `legalise(plan, symbols, nets, seeds=)` |
| `backend/schematic/ladder_check.py` | the checker: counts of a placement and whether it keeps the plan |
| `backend/schematic/direct_build.py`, `direct_workflow.py` | draw a placement through MCP Pro, run the checks, render |
| `backend/kicad/` | MCP Pro client, in-process server, extended server tools (`mcp_extended_server.py`) |
| `tests/fixtures/ladder/` | the 14 fixtures (4 demos, 10 corpus circuits) the solver and checker run on |
| `tests/fixtures/direct/` | committed placements and expected counts for the CI demo build |
| `scripts/ci/sandbox/` | the experiment sandbox; its `.work/` (ignored, about 4 GB) holds the venv, runs and corpus |

## Running things

**Work now runs in a Linux cloud container (4 cores).** Set it up once: KiCad 10 as in `.github/workflows/schematic-direct.yml`
(`add-apt-repository ppa:kicad/kicad-10.0-releases`, then `apt-get install --no-install-recommends kicad kicad-symbols`),
then `python3 scripts/ci/sandbox/sandbox.py bootstrap --yes` (venv with the pinned ortools and kicad-mcp-pro, Node packages,
elkjs). The corpus sheets and the demo run are committed (`scripts/ci/sandbox/corpus_snapshot`, `recorded`), so no clones
are needed. The Python is `scripts/ci/sandbox/.work/venv/bin/python` on Linux. `tests/fixtures/check_all/expected.json` is
recorded on this Linux machine; the Windows-recorded numbers differed on tally_power and tally_timecode.

Use the sandbox's Python for everything: `scripts/ci/sandbox/.work/venv/bin/python` (Windows: `venv/Scripts/python.exe`), with `PYTHONPATH=.` from
the repository root. In a worktree, also set `SBX_WORK_DIR` to the main clone's `scripts/ci/sandbox/.work`.

```bash
python -m unittest discover -s tests/unit
python -m backend.schematic.ladder_check tests/fixtures/ladder/amp.json
python scripts/ci/sandbox/sandbox.py run --label NAME --placement ladder --placement-from rec-1 --placement-pick demo_buck=7 --fixtures demo_buck
```

Solver switches for the sandbox: `KICAD_AI_LADDER_SOLVER=cpsat` (solver instead of the heuristic) and
`KICAD_AI_LADDER_SEEDS=7,11,13,17,19` (the seed portfolio). Demo picks used for every comparison:
`demo_buck=7, demo_lm317=5, demo_opamp=11, demo_ampac=5`. Corpus circuits run as `corpus_<name>` fixtures.

`python scripts/ci/check_all.py` builds all 14 sheets from scratch (solver, five seeds; `--seeds 1` for a pass/fail check),
prints one row per sheet and exits non-zero when a sheet stopped building or got worse in throughs, shorts or crossings
against `tests/fixtures/check_all/expected.json` (`--update` rewrites it; known failures are recorded there). The solver's
answers are cached under `scripts/ci/sandbox/.work/cache/placements/`, keyed by the plan, symbols, nets, seeds, budget and
the source of `ladder_solve.py`, `ladder_plan.py` and `placement_refinement.py`; `KICAD_AI_LADDER_CACHE=0` turns it off.
A cold run took about 58 minutes, a warm one (all cached) about 8.

CI (`.github/workflows/`) runs the unit suite and builds the four demos from committed placements.

## Results now

Done since the last handoff (2026-10-17): field text continues to a larger budget only when a solve ends unproven
with collisions left (tally_timecode 3 to 0 and tally_power 6 to 0 colliding labels; the demos never trigger it); a net
joining opposite pins of one part is a side row beside it (the op-amp follower loop).

Solver placements scored by the checker on the solver's own wires, five seeds (7, 11, 13, 17, 19), deterministic budget
20 per seed, on the committed fixtures. Columns: wires through a body / clearance faults / shorts / crossings / wire mm.

| circuit | result | note |
|---|---|---|
| amp (demo) | 0 / 0 / 0 / 0 / 246.2 | the human sheet has 1 crossing |
| buck (demo) | 0 / 0 / 0 / 0 / 40.6 | |
| lm317 (demo) | 0 / 0 / 0 / 0 / 177.0 | |
| opamp (demo) | 0 / 0 / 0 / 0 / 172.5 | |
| gamma_sipm | 0 / 0 / 0 / 0 / 280.7 | |
| gamma_preamp | 0 / 0 / 0 / 0 / 185.2 | |
| piaa_power | 0 / 0 / 0 / 0 / 39.4 | |
| pmod_hv | 0 / 0 / 0 / 0 / 142.2 | |
| tally_power | 0 / 1 / 0 / 0 / 82.6 | |
| bms_supply | 0 / 4 / 0 / 0 / 141.0 | after taps |
| pico_hbridge | 0 / 3 / 0 / 2 / 271.8 | one A-B crossing is forced by the plan |
| tally_timecode | 0 / 1 / 0 / 2 / 327.8 | multi-unit LM358, taps, jacks, follower side row; was 6 / 20 / 3 / 9 / 677 |
| uno_r4_power | 0 / 0 / 0 / 2 / 539.0 | |
| bitaxe_power | 0 / 22 / 0 / 40 / 2711.7 | places, but its plan is poor |

Real-sheet builds of the four demos (netlist PASS, 0 crossings): buck 68.6 mm, LM317 205.7, op-amp 235.0, amplifier
330.2 (run `20261013T203220Z-ladder-solve-4`, before the full drop margin). tally_timecode builds on a real sheet:
run `20261014T161401Z-seeds-1`, picture `tally_final.png` in its artifact folder. A real-sheet build takes 20 to 90 s
plus the solve (1 to 4 minutes at five seeds); the old trial loop took 6 to 30 minutes per sheet.

## Open items, in priority order

**Next session starts here (2026-10-18).** Building every sheet from scratch (`scripts/ci/check_all.py`) showed that
plan-level counts had hidden real build failures. On main `fd202a5` these corpus sheets still do not build; the first
two have fixes waiting, the next two a confirmed plan:

- **bitaxe_power and uno_r4_power:** branch `fix-uno-bitaxe` merged 2026-11-29 (`d38ea28`). Both fixes clear their
  earlier failures; both sheets now fail in routing. uno: the re-solve from the heuristic layout is still spread (parts
  at x ~ 970 mm) and a route crosses #FLG3; work under way on branch `power-pull` (a closeness term in the objective
  for parts joined only by power nets). bitaxe: route SW crosses Q2's body; goes with the router fix below.
- **State at the end of 2026-12-12** (the gate exits 0, 13 of 14, in the default state). Read this first.
  - **Measured against the human originals** (`scripts/ci/compare_human.py`, `docs/specs/human-comparison.md`): the
    engine's sheets use the same area and part spacing but are folded. Medians, human / engine: width 142 / 103 mm,
    height 40 / 50, width over height 3.2 / 1.6, bends per 100 mm of wire 2.4 / 4.3, power symbols 11 / 14.
  - **Cause:** inside a block the chain is one row; the plan stacks block groups under each other and the solver
    takes that order as hard, so no price can put two groups level. Design: `docs/specs/flat-main-row.md` (four
    rules; the owner delegated its six questions, all answered yes). `scripts/ci/line_report.py` prints which rule
    fires on which fixture.
  - **Rules 2 and 1 merged and on by default** (`KICAD_AI_FLAT_RETURNS`, `KICAD_AI_FLAT_SPINE`; `0` turns each off;
    planner only). Rule 2, a return block stands upright on its rail: bms_supply 238.8/13/0 to 185.4/5/0. Rule 1,
    the main line is the heaviest path: gamma_preamp 242.6/9/0 to 226.1/9/0, one row. No other sheet moves.
    Known cost: bms with the backbone switch also on has 1 field collision (a diode's value over the inductor's text).
  - **Not merged:** branch `flat-prices` (a bend costs 5 mm, height 0.24 mm per mm; the objective had no bend price
    before). Corners 149 to 128, crossings 14 to 11 over 13 sheets, gamma_sipm, bms and pmod better; uno (a 100 mm
    gap) and tally_timecode (jacks tangled) worse; height does not move. Re-run on top of rules 3 and 4. Its commits
    carry a wrong co-author line: squash on merge.
  - **Not merged, re-run on rules 1 to 3:** branch `flat-prices-2` (a bend 2 mm, height 0.12 mm per mm paid per
    group of wire-joined parts, which stops uno's loose jack group standing 100 mm aside). Over 13 sheets wire
    3850 to 3818, corners 143 to 133, crossings 11 to 11. Better in the picture: uno (767.0/27/5 to 765.0/25/4,
    output row tidier), tally_timecode's coupling row is flat and the sheet 14 mm shorter, gamma_sipm loses its field
    collision. Worse: tally_timecode gains a crossing at the output jack (gate fails), demo_ampac is 20 mm longer
    with a crowded VBASE corner, piaa_power and tally_power each have parts away from their block. Held because a
    demo gets worse; every solve on the worse sheets ends at the deterministic limit, so the result follows the
    search, not the price. Owner may still judge the pictures (scratchpad `flat-prices-2/`); notes in
    `docs/specs/ladder-placer.md` on that branch.
  - **Rule 3 merged and on by default** (`KICAD_AI_FLAT_LINE`, `0` turns it off; `Plan.lines`, groups of one line
    keep a hard left-to-right order in the solver, level is a price of 1 per mm plus 10 mm a step). An edge
    connector stands at the end of the main line: tally_timecode 369.6/18/3 to 509.3/22/0 (jacks at both ends,
    level), pmod_hv 213.4/11/2 to 246.4/9/2 (output connector right of the converter). No other sheet moves.
  - **Rails that run back, merged and on by default** (`KICAD_AI_RAIL_SYMBOLS`, `0` turns it off; owner question 5;
    `ladder_lines.back_runs`, planner and build plumbing only). A wire net wholly on one line, joining an end
    connector to a pin that faces away from it, is drawn with a label at each pin. pmod_hv 246.4/9/2 with 2
    fallback nets to 137.2/6/2 with none; no other sheet selects a net or moves. They are labels, not power
    symbols: the corpus converter reads the person's +HV/-HV symbols as signal nets (possible converter gap).
    Known cost: the two output capacitors on those nets stand by the connectors, not at the converter's pins (a part
    hung on a net with no wire gets no pull to its host in the solver).
  - **bitaxe** now fails with "Schematic connectivity gate failed", not the MCP timeout; still the known failure.
  - **Wider places for a text with no place, merged and on by default** (`KICAD_AI_TEXT_ROOM_ALL`, `0` turns it
    off; `field_placement._make_room`, after the field solve; no re-solve of the placement). A text still on a wire,
    pin, symbol or another text is offered places up to 10 mm out on all four sides; only texts on those places
    may move. gamma_sipm 1 field collision to 0; bms with the backbone on 1 to 0 (but the diode's value then reads
    as a neighbouring capacitor's and the Feedback caption lands in the output filter). Captions shift a few mm.
  - **Rule 4 merged and on by default** (`KICAD_AI_FLAT_SIBLINGS`, `0` turns it off; `ladder_lines.sibling_join`,
    planner only, reuses rule 3's lines). Two sibling branches of one fork stand side by side. Fires on demo_opamp
    only: 233.4/5/0 to 315.5/8/0, body 78.5 x 85.1 to 119.1 x 52.1 (width / height 0.92 to 2.29), 0 field
    collisions with the wider text places. Known cost: the shared input net loops over the op-amp stage (+82 mm).
    Turned on under the owner's "continue as you think best"; a demo, so the owner may still reverse it.
  - Tests that describe the old behaviour now set the switch to `0` themselves; an unset switch means on.
  - **Backbone stays off** (measured on `7c20617`, switch off against on, all 14 sheets; pictures in scratchpad
    `backbone-decision/`). Five sheets change. piaa_power is clearly better and close to the person's drawing
    (174.0/8/1 to 174.0/5/0, one row, one +5V wire). bms_supply is worse (185.4/5/0 to 207.0/6/0: since rule 2
    the off sheet is already one row; on, the output folds under the inductor and a diode's value reads as a
    capacitor's). pmod_hv is worse (crossings 2 to 3, the gate fails). tally_power (299.7/16/1 to 297.2/14/1,
    86 to 70 mm tall, but titles and one regulator stray) and uno (767.0/27/5 to 826.8/25/5) are mixed.
  - **Backbone per rail, merged and on by default** (2026-12-13; `KICAD_AI_BACKBONE_RAILS`, `0` turns it off;
    `ladder_lines.rail_backbones`, planner only). A rail is a backbone when two neighbouring parts of a line both
    have a pin on it and at least 2 two-pin parts hang on it, or when it has exactly two pins on neighbouring
    parts. piaa_power 174.0/8/1 to 174.0/5/0 (one row, one +5V wire); every other sheet keeps its switch-off plan
    and cache key. With this on, `KICAD_AI_SUPPLY_BACKBONE=1` is filtered too; the old unfiltered backbone needs
    `KICAD_AI_BACKBONE_RAILS=0 KICAD_AI_SUPPLY_BACKBONE=1`. Caveats: the test was fitted on five sheets and one
    good rail; pmod's and uno's +5V miss it by one hung part; bms is excluded only because rule 2 takes its
    divider off the row. It says where the engine's backbone helps, not where a person draws a wire (the person
    wires all eight rails; the test keeps three).
  - **Hung parts on a label net stand at their host, merged and on by default** (2026-12-13;
    `KICAD_AI_LABEL_HOSTS`, `0` turns it off; `ladder_lines.label_hosts` / `split_label_hosts`, planner and build
    only). The host pin and the parts hung from it stay a short real wire carrying the net's label; the far pins
    keep a label each. pmod_hv 137.2/6/2 to 137.2/8/1: both output capacitors at the converter's output pins.
    No other sheet moves. Weak spot: the -HV label sits on a stub under the converter body.
  - **Why the backbone loses to symbols on rails the person wires** (diagnosis, no code; scratchpad
    `backbone-why/report.md`). bms +3V3: the solver leaves the rail's height free and lets hung parts stand on
    either side of a sideways host pin, so the rail drops 15 mm under the row and folds back under the inductor
    (`ladder_solve.py` ~801-808, 844-846, 886-887) - needs a solver edit. pmod +5V and uno +5V: the rail is at
    row height but closed at both ends by line pins, one of which the person splits off with its own symbol -
    planner-only fix in `rail_backbones` (needs a backbone over a subset of a net's pins). Most of the measured
    damage on those two is other parts reshuffled by the re-solve, not the rail (not tested).
  - **Owner said yes (2026-12-13)** to re-running the bend and height prices on current main (pictures before any
    default), then the two backbone fixes: split off the lone pin (planner), hold the rail on the row (solver).
  - Text-room repair after the solve merged 2026-12-11 (see the block below).
- **State at the end of 2026-12-06** (the gate exits 0, 13 of 14, in the default state). Read this first; it
  supersedes the two blocks below where they differ.
  - **Defaults flipped 2026-12-02:** the solver's own wires (`KICAD_AI_ROUTE_FROM_PLAN`) and the wire polish
    (`KICAD_AI_WIRE_POLISH`) are on unless set to `0`. The router draws only nets that fall back.
    `tests/fixtures/check_all/expected.json` is recorded in this state: buck 68.6/1/0, lm317 205.7/9/0, opamp
    233.4/5/0, ampac 299.7/11/0, bms_supply 238.8/13/0, gamma_preamp 242.6/9/0, gamma_sipm 328.9/14/0 (1 field
    collision), piaa_power 174.0/8/1, pico_hbridge 306.1/7/2, pmod_hv 213.4/11/2 (2 fallback nets), tally_power
    299.7/16/1, tally_timecode 369.6/18/3, uno_r4_power 767.0/27/5 (wire mm / corners / crossings).
  - Text: a field is placed only where it is clear of wire, symbol, pin and text, with a 0.3 mm margin retry (lm317's
    value text had landed on the regulator body). Captions keep 5.08 mm sideways and 2.54 mm vertically from each
    other; the smallest block writes first.
  - **Supply backbone drawing** (`KICAD_AI_SUPPLY_BACKBONE=1`, still off; `docs/specs/supply-backbone.md`, "Step 3 as
    built" and the two sections after it). With the switch on a backbone net is drawn as a wire with its power symbol
    standing on it, on all five backbone sheets: piaa_power 174.0/5/0, bms_supply 245.3/11/0 (3 field collisions),
    pmod_hv 201.9/9/2 (2 fallback), tally_power 297.2/14/1, uno_r4_power 826.8/25/5. A one-pin part the solver hung
    on a backbone stays there (the sandbox's parking column had moved it); the backbone runs straight along its pins'
    row when that is cheaper; the symbol is upright only; a flag on the wire may hide its name rather than be drawn
    as a second symbol.
  - Open before the backbone can be the default: bms_supply has 3 field collisions with the switch on. They are one
    text: a diode's 15 mm value lying over the backbone's junctions beside it (not the capacitors crowding each
    other, as first diagnosed). Five attempts at giving hung parts text room inside the joint solve (branch
    `backbone-hang-spacing`, not merged; hard rule, same-height rule, priced shortfall) each fixed bms and made
    tally_power and uno worse, with the default state untouched: the fourth measurement of the lesson below. Do not
    try a sixth in the joint solve. Merged 2026-12-11 instead: a repair after the solve
    (`ladder_wires.repair_text_room`, `KICAD_AI_TEXT_ROOM_REPAIR=0` turns it off; runs only for a plan with
    backbones). Where a hung part's text has no free place among the field placer's candidates, that part and the
    other parts of its short pairs are freed, everything else is pinned, and the result is kept only if the room is
    found and no fault count rises. It fires on bms only: 289.6/12/0, 0 field collisions (was 245.3/11/0, 3); the
    other four backbone sheets are numerically unchanged. The bms picture is a trade: the text is clear, but the
    output capacitors stand above the row with the +3V3 wire looping over them and the +3V3 symbol under the wire.
    The owner has not yet judged it. Also
    uno is longer with the switch on (826.8 against 767.0), and the solver does not yet reserve room for the
    backbone's symbol. Note: the solver cache key hashes `ladder_solve.py`, so even a comment edit makes the gate cold.
  - Still open from before: pmod_hv's sideways rail pin B1.4 (2 fallback nets); turn-at-pin in the polish; the
    PWR_FLAG tight against lm317's input pin; gamma_sipm's one field collision; hub blocks steps 3 and 4; block
    arrangement; bitaxe (MCP timeout).
- **State at the end of 2026-12-01** (main `ca3163b`; the gate exits 0, 13 of 14, with every switch off). Read this
  before the 2026-11-29 block below; it supersedes it for the wires strand.
  - Merged, always on: solver wire shapes (wire spacing, a feedback wire turning at a tip, a hung part under a pin of
    its net); text placement (field solve on a pruned model, net names first, captions last and clear of wires);
    page fit (the finished drawing is centred inside the frame, paper chosen to fit; uno is on A3); short power stubs
    (a power symbol takes a 2.54 mm straight stub before it dog-legs, where it keeps its heading and no neighbour's
    place). `scripts/ci/render_sheet.js` renders a built SVG to a cropped PNG.
  - Lesson, measured three times: a wire-shape freedom added to the joint solve fixes its target sheet and reshuffles
    unrelated ones (hang taps: tally_timecode better, uno 731 to 979 mm). Such freedoms now go into the **wire
    polish** (`backend/schematic/ladder_wires.py`, `KICAD_AI_WIRE_POLISH=1`, off): after the joint solve, `_solve` runs
    again with every part pinned and the freedom on, and the new wires are kept only if `_seed_price` is strictly
    lower and no fault count rises. `_HANG_TAP` lives there. A rule that adds constraints (`_TERMINAL_ROOM`,
    `_TIP_SPACING`) is infeasible with parts pinned (wires sit 8.9 mm from a rail pin, the rule wants 11.43); the
    planner was made to fit the solver's reservation instead (short stubs).
  - Where `KICAD_AI_ROUTE_FROM_PLAN=1 KICAD_AI_WIRE_POLISH=1` stands against the default router build (wire mm /
    corners / crossings; router first): buck 68.6/1/0 = 68.6/1/0; lm317 205.7/8/0, 205.7/9/0; opamp 234.9/5/0,
    233.4/5/0; ampac 297.2/10/0, 299.7/11/0; bms_supply 226.1/10/1, 238.8/13/0; gamma_preamp 290.8/13/0, 242.6/9/0;
    gamma_sipm 344.2/12/1, 328.9/14/0; piaa_power 174.0/8/1 both; pico_hbridge 316.2/9/1, 306.1/7/2; pmod_hv
    208.3/10/1, 213.4/11/2 (2 fallback nets); tally_power 320.0/18/2, 299.7/16/1; tally_timecode 367.0/15/4,
    369.6/18/3; uno_r4_power 720.1/28/8, 767.0/27/5.
  - Open on the wires strand: the owner's decision to make the two switches the default; pmod_hv's sideways rail pin
    with no exit (two nets fall back to the router); a sideways pin must run a gap out before it turns (try
    turn-at-pin in the polish); bms_supply's FB trunk cannot rise because a ground stub stands across it; letting
    hung parts move a step or two in the polish (`_solve(around=...)`) if the gap to the router stays.
  - Branches kept, not merged: `polish-terminal-room` (rule sets and a room-count accept test for the polish; no
    sheet changed). Agents: Sonnet for mechanical and diagnosis work, checked by the orchestrator in the pictures;
    Opus only for solver-model changes.
- **State at the end of 2026-11-29** (main `4721921`; the gate exits 0, 13 of 14, with every switch off). Three
  strands, each behind a switch that is off by default, each with a design in `docs/specs/` and the owner's decisions
  at its end:
  - **Wires** (`router-follows-plan.md`, `KICAD_AI_ROUTE_FROM_PLAN`): steps 1 and 2 merged. On: 13 of 14 build, three
    nets fall back; the gammas clearly better, opamp and ampac slightly worse, pico two more crossings. Next is step 3
    (solver wire shapes): nets planned on the same line, the lead-then-drop shape on short nets, room for power
    symbols. The default flips after that, on the owner's picture review.
  - **Supply nets** (`supply-backbone.md`, `KICAD_AI_SUPPLY_BACKBONE`): steps 1 and 2 merged (plan and solver only;
    piaa_power's placement now has the human's structure). The rule was tightened: a part that reaches the supply only
    by its far pin is a straggler. Step 3 (drawing) waits for the wires strand's default. The five corpus fixtures with
    backbones hold the switch-on plans.
  - **Microcontroller sheets** (`hub-blocks.md`, `KICAD_AI_HUB_BLOCKS`; probe in
    `docs/reviews/2026-11-29-mcu-blocks-probe.md`): steps 1 and 2 merged. Label columns draw; seven of ten probe blocks
    build; both hub blocks fail in routing because pin-owned parts are placed in or far from the column. Next: steps 3
    and 4 (roles and solver). Arranging blocks on the sheet has no design yet.
  Solver-file work runs one branch at a time. bitaxe_power's timeout is inside one power-terminal call (not batching).
  Still open from the picture review: the always-on power pull, grounds on a common baseline, text placement; and why
  two sheets differed between Windows and Linux.
- **Build time:** profiled 2026-11-29 (a sheet takes 1.5 to 4.5 minutes alone). The largest cost on the demos is the
  sandbox's refinement replay `engine_pose` (`scripts/ci/sandbox/sbx/ladder.py`), about 60 s, run twice per demo build
  and again in each check_all probe. Next: run it once and cache it on disk (output must be byte-identical), then make
  the check_all probe check the cache before any work. Later: field-text continuation (30 to 70 s where it fires),
  four seeds instead of five on 4 cores.
- **Router patch merged 2026-11-29 (`95ba7cd`):** gamma_preamp, pico_hbridge and tally_power build; 13 of 14 sheets
  build. The cause was not a ban on right-angle crossings (those were allowed) but that the router is never told where
  power stubs are; the fix is a last-resort search (`route_with_priced_crossings` in `backend/kicad/mcp_extended_server.py`).
  The deeper fix stands: the router follows the solver's planned wires.
- **bitaxe_power**, the one sheet that does not build: the routing tool call exceeds the 60 s MCP timeout (about 100
  `sch_add_wire` calls at about 2 s each; `KICAD_AI_MCP_TIMEOUT_SECONDS=300` gets past it), and then the connectivity
  gate fails on net OUT1, which has one pin (U10.7) and no wire.
- **Picture review 2026-11-29** of the ten sheets then building against their human originals: five were judged not
  acceptable. General causes, ranked: (1) a supply net that runs through a chain is cut into a power symbol per pin
  where a person draws one wire (piaa +5V, bms +3V3, uno, pmod, ampac +12V); (2) parts held only by rails, and
  connectors, are parked away from their partners (test points, decoupling, output jacks); (3) grounds have no common
  baseline and one part's ground pins are not joined; (4) dividers and parallel pairs are not recognised as shapes;
  (5) text over bodies, drifting block titles, bare PWR_FLAG diamonds. Item 1 waits for the owner's go on a design step.

Working practice learnt the hard way: give every agent a stop condition and a time box (at most three fix attempts),
never run two agents' build loops at once on the machine (4 cores in the cloud), and check for stray processes when runs feel slow.

1. **tally_timecode pays for the tap corridor.** The fix that made bms_supply build again (a test point keeps its body
   out of its host pin's exit corridor) moved tally_timecode at five seeds from 0 / 1 / 0 / 2 / 327.8 to about
   0 / 2 / 0 / 3 / 375.9. Find a corridor form that keeps bms_supply building without that cost. Context: bms_supply was
   broken by the taps merge 67540f4 (TP5's body across U3.2's row); tally_power never built with the solver's placement
   until the no-connect marker learnt about mirrored symbols (332191f). bms_supply still has 3 colliding labels: its
   field solve stays unproven even at budget 100.
2. **tally_timecode's bypass capacitor C19** still stands alone at the bottom. Two rules were tried and dropped (spec
   4b experiment log; branch `experiment/bypass-rail-hang`): holding it beside the power unit pulls the amplifier stage
   down and costs over 100 mm. A future try must place it clear of the stage's rows.
3. **LM317's last label "collision"** is a margin disagreement, not an overlap: net labels are written after the field
   stage and one lands 0.8 mm from a value, inside the field placer's 1.0 mm margin. Fix by making the label step keep
   the same margin from field text (preferred), or by placing labels before fields. Owner to choose.
F loops round U5B.
4. **Seeds as the default for real builds.** The library default is one seed; the sandbox uses five via
   `KICAD_AI_LADDER_SEEDS`. One seed can land in a spread layout (tally_timecode: 505 mm, once 2000 mm); five converge.
5. **bitaxe_power's plan** (grammar): its second group stands far from the controller, and the plan forces many
   crossings. See the diagnosis in the spec (section 4b log) before changing rules.
6. **Package it for the companion:** rename `backend.schematic` and `backend.kicad` to a proper package name, add a
   `pyproject.toml`, and expose a small surface (intent in, sheet out). Do it when no agent has a branch open, as one
   mechanical commit.
7. **Refresh the demo fixtures' baselines.** The committed demo fixtures predate refinement-scoring changes; regenerate
   them with `sandbox.py ladder-fixtures` and record old and new baseline numbers in the commit. Sheets do not change.
8. **Deterministic sheet writing.** KiCad's written symbol and pin order varies between identical runs; make the writer
   emit a stable order so sheets can be compared as text.
9. **Later:** labels beyond power nets and the microcontroller fan-out work; corpus circuits beyond the ten fixtures.

The companion repository's PR #8 (BigBadLoser/kicad-ai-engineering-companion) is the old home of this engine and is
still open; the owner decides whether to close it.

## Known quirks

- KiCad writes a sheet's symbols and pins in an order that changes between runs of the same code. Compare sheets in a
  canonical form (uuids normalised, children sorted), not as raw text.
- The heuristic layout of tally_timecode cannot be routed (the jacks' tangle); only the solver's placement builds.
- `bitaxe_power` places but poorly: its plan is the problem, not the solver.
- The solver's wall-clock guard (650 s) is a safety net only; results are decided by the deterministic budget and seeds.
