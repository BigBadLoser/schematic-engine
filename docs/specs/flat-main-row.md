# Design: the main chain on one line (a flatter plan)

Main @ b57d210. Design only: no code changed, no solve or gate run. Evidence: the 14 fixtures
(`tests/fixtures/ladder/*.json`, loaded with `ladder_fixture.load` and printed with `Plan.summary()`), the placements of the
2026-12-11 default gate (`$SBX_WORK_DIR/runs/*-check-<sheet>/artifacts/*/placement.json`), the human originals
(corpus snapshot; KiCad's `generic_opamp_bip.kicad_sch` for the op-amp demo) and the pictures of
`docs/specs/human-comparison.md`.

## 0. The problem in one paragraph

Against the human originals the engine's sheets use the same body area but are folded: median width÷height 1.6 against
3.2, 4.3 corners per 100 mm of wire against 2.4 (`docs/specs/human-comparison.md`, "Medians"). A person lays a functional
block's main chain on one straight row, hangs two-pin parts to ground below it, stands a feedback divider upright on the
rail, and puts the blocks left to right. The engine draws each block's chain straight too, but puts the *next group of
blocks* under the first one, and a divider lies on the row's end.

## 1. Diagnosis from the code

### 1.1 The path a fold takes

1. **Roles** give each block one chain (`ladder_roles._chain_for_block`, ladder_roles.py:292). That part is fine: every
   block's own chain is one row.
2. **The heuristic layout groups the blocks into rows greedily** (`ladder_layout._plan_blocks`, ladder_layout.py:1123-1132):
   a block joins a row only when an ordering edge runs from **the row's last block** to it; any other block starts a new
   row. There is no notion of a main line: the first row is whatever the topological order put first, and a block fed
   from the middle or the start of a row, or joined to it only through a connector's fan-out pin, always gets a row of
   its own.
3. **Every new group is stacked under the previous ones**, left-aligned (ladder_layout.py:342-379, `dy = bottom + 2*gap`;
   the docstring at ladder_layout.py:212-215 states it as a rule: "parallel circuits fed by one input as separate groups,
   not one long row").
4. **The plan turns that into a total top-to-bottom order of all rows of all groups**: `plan_from_record` sorts every row
   by the heuristic's y and makes each the `above` of the next (ladder_plan.py:425-433).
5. **The solver makes the order hard**: consecutive rows keep `row_y(next) >= row_y(prev) + hung height + 2*gap`
   ("row spacing", ladder_solve.py:1017-1031) and `row.above` adds "row stacking" (ladder_solve.py:1032-1035). So two
   groups can never stand level, whatever the prices. With the rows forced to different heights, wire length and the
   symmetric extent term (`right - left + bottom - top` at equal weight, ladder_solve.py:1867-1882) make "under the
   first group, left-aligned" the cheapest place.
6. **Hangs on a power-style net float**: a hang whose wire is drawn as symbols (a chain rail with the backbone switch
   off) gets its wire height from its own first pin (ladder_solve.py:781-785), so it may stand anywhere; the bms output
   capacitors stand above the row with a symbol each. The backbone switch removes this (the net becomes a wire).

So the fold is decided in the **plan** (steps 2 to 4); the solver obeys it (step 5) and the prices only choose among
stacked layouts. A price change alone (the `flat-prices` branch) cannot put a second group beside the first: the
vertical order of rows is a hard constraint. It can only widen spacing and shorten what hangs.

### 1.2 Four sheets

Plans as `Plan.summary()` prints them (hangs left out where they say nothing about the fold). "Groups" is
`len(plan.sequence)`.

**bms_supply** (1 group; human 142×25 mm, engine 103×34 mm, aspect 5.8 / 3.0):

```
row input_protection#0 (chain): D1[1] U3[3]
row output_filter#0 (chain, under input_protection#0): L2[1] R28[1]
hang C22,C23,C40 on VIN below of U3.3 / C17,C18 on +3V3 below of L2.2 / R31 on FB below of U3.5 / D9 on SW below of U3.8
blocks: input_protection [D1], buck_controller [U3], output_filter [L2], feedback [R28]
```

One line already: the two chain rows are a step at U3 (VIN pin 3 and SW pin 8 at different heights, the rule of
ladder-placer section 4 rule 3), not a fold. The fold is the **feedback block**: its chain `[R28]` is appended to the row
after L2 (the interface net +3V3), so R28 lies horizontally at the row's end and R31 hangs below FB at U3.5; FB then runs
from R28's far end back under the row to U3 (the long FB wire in the picture, 3 of the 13 corners). The person stands
R28 over R31 upright on the +3V3 wire with FB running right from U3.5 to their midpoint. Second cause: C17/C18 float
above the row (1.1 item 6). The width gap (103 against 142 mm) is spacing: hang pitch 8.9 against 10.2 mm, parts packed
by wire length, a price matter.

**pmod_hv** (2 groups; human 214×30, engine 76×30; aspect 7.2 / 2.5):

```
row input_filter#0 (chain): J7[1] L1[1] B1[2]
row hv_output#0 (chain, under input_filter#0): J5[3]
blocks: input_filter [J7, L1], hv_converter [B1], hv_output [J5]
```

J5's only signal link is -HV to B1 pin 5, which is on B1's input side and is not a through pin, so no ordering edge
runs from the row's last block (B1) to it: new group, stacked under (ladder_layout.py:1131). The person puts J5 (and J7)
at the sheet's right edge. A second, larger cause is outside this design: J7 carries both the line's first net (+5V) and
its last (+HV), so the +HV wire runs from B1's output back over the whole row to J7 (the U across the top). The person
draws +HV and -HV as power symbols, not wires (see question 5).

**tally_timecode** (2 groups; human 178×58, engine 98×101; aspect 3.1 / 0.97):

```
row U5:2#0 (chain): U5:2[6]
row VREF (side, under U5:2#0)
row trrs_in#0 (chain, under VREF): J7[T] C21[1] U5:1[2] U5:3[]
row trrs_out#0 (chain, under trrs_in#0): C22[2] J8[T]
blocks: trrs_in [J7], coupling [C21], comparator [U5:1], trrs_out [C22, J8], U5:2 [U5:2]
```

trrs_out has no ordering edge from the comparator (its input LTC_TX reaches only a test point); its one link to the
line is MIC_PASSTHROUGH, a fan-out pin of J7 to a fan-out pin of J8. So it is a new group, stacked 35 mm under (J8 at
y 87.6 against J7 at 53.3 in the gate placement). The person draws J8 at the right end of J7's row with
MIC_PASSTHROUGH one straight line between them. U5:2 above the row is the person's shape too (the reference buffer
stacked over the stage it feeds) and must stay. U5:3, the power unit, is appended at the row's end by the "beside" rule
(ladder_plan.py:435-452); once something follows on the row it goes to the supplies column, as the person draws it.

**demo_opamp** (2 groups; human 138×32, engine 79×85; aspect 4.4 / 0.92, the worst demo):

```
row bjt_stage#0 (chain): C2[1]                      (the step at Q1's collector)
row source#0 (chain, under bjt_stage#0): V3[1] C1[1] Q1[2]
row opamp_stage#0 (chain, under source#0): R2[1] U1[2]
column from (margin): V1 V2
blocks: source [V3], bjt_stage [C1, Q1, C2], opamp_stage [R2, U1], supplies [V1]
```

The source's net `in` feeds both stages (C1 and R2). The row takes source then bjt_stage; opamp_stage meets the row's
*first* block, so it is a new group under (37 mm lower: U1 at y 90 against Q1 at 53). KiCad's own drawing puts all of it
on one band, left to right: V3 (x 136), R2 (147), U1 (169), the supplies V1/V2 (204), C1 (226), Q1 (250), C2 (263),
R7 (271), all at y 86 to 108.

### 1.3 The other ten, in one line each

One group, one line already (the width gap is spacing, a price matter): buck, lm317, piaa_power, uno_r4_power,
bms_supply (plus the divider above). pico_hbridge is stacked pairs (a different shape, correct). amp's second group is
the collector network stacked over its collector (the person's shape). gamma_preamp: the row runs R5 → R1 → U7 and the
amplifier U2, fed from R5 (the row's *first* part), is a new group under: the greedy row start chose the reverse of the
signal flow (reference → bias → protection → amplifier would be one line). gamma_sipm and tally_power: groups joined
only through a part on no chain (gamma_sipm's Q4) or through rails drawn as symbols (tally_power's +5V, +BATT): no wire
joins them, see "when not to join".

## 2. The rules

Vocabulary. The **block graph**: one node per block that is on a chain row (not a lone supply, not hung from a control
pin, not stacked over a pin), one directed edge per ordering edge `_plan_blocks` already finds (`edges`), one undirected
edge per `links` pair. A **group** is what `_plan_blocks` makes a row today (a chain of blocks that the heuristic places
together, steps included). A **line** is a left-to-right sequence of groups whose main rows should be level.

The established methods these follow: layered drawing (Sugiyama, Tagawa and Toda 1981) with flow left to right; the
straightening of long paths in coordinate assignment (Gansner, Koutsofios, North and Vo 1993, the "priority" weights
that make an edge through a chain of dummy nodes count more; Brandes and Köpf 2001, aligning each node with a median
neighbour into straight blocks; Sander 1996, "linear segments"); all three are options of ELK Layered
(`nodePlacement.strategy` NETWORK_SIMPLEX / BRANDES_KOEPF / LINEAR_SEGMENTS, `priority.straightness`), which netlistsvg
uses to draw circuits and which is already in the sandbox (elkjs). The longest path of a directed acyclic graph (one
topological pass) is the standard way to pick a spine. Series-parallel decomposition (Valdes, Tarjan and Lawler 1982)
names what hangs off a series spine: a parallel branch that rejoins is a hang or a span, one that does not is a
branch. None of these is used as a library here: the plan keeps its own grammar and CP-SAT keeps placing; what is taken
is the decision rule (a heaviest path is the spine; straightness is a weighted preference in the coordinate step, not a
constraint).

**Rule 1: the main line is the heaviest path.** In the block graph, take the path with the most chain parts (ties: the
wider total chain body width, then the order of the roles), following ordering edges forward and `links` either way.
Its blocks form the first group; the remaining blocks are grouped as today. Today's greedy "the row's last block" is
the special case where the first path found is the heaviest. (gamma_preamp: U7 → R1 → R5 → U2, if step 1 confirms the
edges allow it.)

**Rule 2: a return block hangs, it does not extend the line.** A block whose chain is all two-pin parts, whose input
net is on the line, and whose last net reaches a *non-through* pin (control, feedback, adjust) of a part already on the
line, closes a loop. It is not appended to the row: its parts hang from the line's wire at its input net as an upright
stack, the first hung on that net (host: the line pin the net leaves), the next hung from the first one's far pin (a
hang of a hang, already allowed: ladder-placer 4b, "an LED under its series resistor"), down to the rail. The returning
net becomes a free trunk to the control pin. (bms: R28 then R31 upright under +3V3 beside C17/C18, FB from U3.5 to
their midpoint.) A two-pin part between two non-adjacent chain nets stays a Feedback span as today.

**Rule 3: an edge part stands at the line's end.** A group made of a one-sided part (a connector, a jack) with at most
one two-pin part in series, whose only signal links to the line are nets on fan-out pins or on a non-through pin of a
line part, goes at the right end of the line (at the left end when every link is to the line's first block). It joins
the line as its own group: side by side, level preferred (section 3), not appended to the row, because no chain net
runs from the row's end into it. (tally_timecode: C22–J8 right of U5:1; pmod_hv: J5 right of B1.)

**Rule 4: short sibling branches stand side by side.** Where one line net feeds two or more groups that never rejoin
(a shared source), and there are at most two such branches, each one group, they form one line: the branch with fewer
parts nearer the fork, the shared net reaching the farther one as a wire along the line. Three or more branches, or a
branch of its own with several rows, stay stacked as today (the person stacks a bank of parallel channels). (opamp:
V3 | R2 U1 | C1 Q1 C2, as KiCad's sheet.)

**When not to join** (all stated on roles and graph structure):

- a block reached only through a rail drawn as power symbols (multi-rail sheets: tally_power's charger and regulator):
  no wire runs between them, so a line buys no straight wire; arranging such blocks is the open "block arrangement"
  item, not this design;
- a block whose output enters a non-through pin of a line part and does not continue the line (a reference or bias
  stage, tally_timecode's U5:2 into VREF; an op-amp stage that feeds a control pin): it stays stacked over or under that
  pin (today's hang and stack rules, ladder_layout.py:1050-1080), as the person draws it;
- a return block (rule 2): hung, never in line;
- a line whose estimated width (the heuristic layout's group widths plus 2*gap between groups) would exceed
  `LINE_WIDTH_MM` (proposed 250 mm, A4 landscape's drawable width): the line breaks at the block boundary with the fewest
  nets across it, and the rest is stacked as today (the person wraps the same way);
- a part with six or more pins (a hub) and its lanes: the hub-blocks design owns it.

## 3. What the plan gains and what the solver does with it

Rules 1 and 2 need **no new data and no solver change**: rule 1 changes which blocks share a row (`Row.order`,
`Plan.sequence`), rule 2 emits `Hang`s instead of a row member. The solver holds a chain part on its row with today's
hard "row pins" (ladder_solve.py:635), as it does for every chained block now. Their switch acts in the planner only, so
a sheet whose plan does not change keeps its solver cache key and gives the identical placement: the gate shows exactly
which sheets moved. That is how these two avoid the lesson of the handoff (a freedom or rule added to the joint solve
fixed its target and reshuffled unrelated sheets, measured four times): they never reach the model of a sheet they do
not fire on.

Rules 3 and 4 need new data, because the groups stand side by side with no chain net between their rows:

```python
@dataclass(frozen=True)
class Line:
    """Groups drawn side by side, left to right, their main rows level where the price allows."""
    groups: tuple[tuple[str, ...], ...]   # per group, left to right: the names of its rows (chain, trunk, side), top to bottom
    level: tuple[str, ...]                # per group: the row that carries the line (its first chain row)

Plan.lines: tuple[Line, ...] = ()          # written to JSON only when non-empty, like backbones; old fixtures load unchanged
```

`plan_from_record` fills it from a record of the joins (a new `LayoutRecord.lines`, filled where `_plan_blocks` applies
rules 3 and 4; the heuristic layout places a joined group to the right, `dy = 0`, instead of below). The rows of a line
still appear in `Plan.rows`, but `above` links only rows of the same group; the row after the line is `above`-linked to
the line's lowest row.

What the solver does (all inside `if plan.lines:`; a plan without lines builds the same model, term for term):

1. **Order across, not down.** For the groups of one line, the vertical "row spacing" and "row stacking" between rows of
   *different* groups are not written; instead each group's parts keep left of the next group's:
   `max(right of group k's bodies) + 2*gap <= min(left of group k+1's bodies)` (hard, with the `extrema` helper). This
   is a hard order, but it replaces a hard order (down becomes across), so the model keeps its size, its pruning
   (`row_edges` for rows of one group) and its feasibility: what was legal stacked is legal side by side with the
   groups' x apart. The rows before and after the line keep the vertical order against every row of the line.
2. **Level is a price.** For consecutive level rows a, b: `_LEVEL_WEIGHT * |row_y(a) - row_y(b)|` plus `_STEP_MM`
   when they differ (a boolean, the two corners of the step), in the wire-and-extent and weighted objectives.
   Proposed start: `_LEVEL_WEIGHT` = the wire weight (a mm of step costs a mm of wire) and `_STEP_MM` = 10 mm, about two
   corners and a fifth of a crossing, so a level line wins over a step unless the step saves a crossing or a long
   detour.

Why a price for level and not equality: the two rows' heights are set by different parts' pins (a jack's T pin and a
capacitor's pin, a source's tip and a resistor's), and a hard equality would turn a grid's mismatch into an
infeasible plan or a forced detour; a step of one grid that saves a crossing is the better drawing, and only a price
lets the solver take it (the standing rule: crossings priced, never banned; the same holds for steps). Why the across
order is hard: it is the line itself (the decision the plan makes), and leaving the groups free in both axes would
hand the solver the block arrangement as a disjunction over every pair of groups, the kind of freedom that reshuffled
sheets before.

Unchanged: `Row`, `Hang`, `Span`, `Column`, `Backbone`; the checker; the wire polish and the text-room repair (they
take the placement as given).

## 4. Steps

Each step is one agent, one branch under `.worktrees/`, one switch, off by default, at most three fix attempts, one cold
gate. Evidence for every step: `scripts/ci/check_all.py` (the 14-sheet table against `expected.json`, plus placement
and build seconds), `scripts/ci/compare_human.py` before and after on the changed sheets (width÷height, corners per
100 mm, wire mm, crossings, power symbols, and the medians over the 13 matched sheets), and human/before/after pictures
of every changed sheet. The switch off must reproduce `expected.json` exactly.

**Step 1. The line report, no switch, no solve (about 15 minutes, no gate).** A read-only function
`ladder_plan.line_report(roles, symbols, nets)` and a script that prints, for the 14 fixtures: the block graph, the
heaviest path, and which of rules 1 to 4 would fire and on which blocks, plus the "not join" reasons. Unit tests on toy
intents (a chain with a return divider; two sibling branches; a passthrough connector pair; a rail-only pair, which
must not join). Evidence: the table. Expected: rule 2 on bms (maybe uno), rule 1 on gamma_preamp, rule 3 on
tally_timecode and pmod_hv, rule 4 on opamp; nothing on buck, lm317, piaa_power, pico_hbridge, amp. Stop and report if a
rule fires on a sheet where the person's drawing does not have that shape.

**Step 2. Rule 2, return blocks hang (`KICAD_AI_FLAT_RETURNS=1`, planner only).** In `ladder_layout._plan_blocks` and
the hang placement: the return block's parts become hangs of hangs. Evidence: bms (and any step-1 sheet) before/after;
all other sheets cache hits and identical. Run with the backbone switch on as well (bms is a backbone sheet: the divider
now hangs on +3V3 beside C17/C18, where the text-room repair works). Accept if bms has fewer corners and no more
crossings, and the picture shows the divider upright on the rail.

**Step 3. Rule 1, the heaviest path (`KICAD_AI_FLAT_SPINE=1`, planner only).** Replace the greedy row start in
`_plan_blocks` (ladder_layout.py:1123-1132) by the heaviest path, then today's grouping for the rest. Evidence:
gamma_preamp and whatever step 1 listed; the rest identical. Accept on aspect up and corners per 100 mm down on the
changed sheets with no crossing more.

**Step 4a. `Plan.lines` and the solver's across order, no price (`KICAD_AI_FLAT_LINE=1`).** The `Line` data, JSON round
trip, the record hook, the heuristic placing a joined group to the right, the solver's item 1, and rule 3 (edge parts).
This edits `ladder_solve.py`, so the gate is cold for all 14; with the switch off every row must equal `expected.json`,
and with it on every sheet without a line must too (that is the check that the model did not leak). Evidence:
tally_timecode and pmod_hv. Without the price the groups will stand side by side at whatever heights wire length
likes; that alone should take most of the height out.

**Step 4b. The level price (same switch).** Item 2. Evidence: the same two sheets; the price's two numbers and a
second setting tried (for example `_STEP_MM` 5 and 20) with their tables. Stop if the sheets without a line change.

**Step 5. Rule 4, sibling branches (`KICAD_AI_FLAT_SIBLINGS=1`, planner, uses lines).** opamp is a demo: the regression
gate. Evidence: the opamp picture beside KiCad's and the current one, for the owner; the other three demos identical.

**Step 6. Together.** All switches on, with and without `KICAD_AI_SUPPLY_BACKBONE=1`, on main and on `flat-prices` if it
has merged: a 2 × 2 (or 2 × 2 × 2) table of the 13-sheet medians and the five changed sheets' pictures. The owner then
decides the defaults.

## 5. Risks, and what stops the work

- **Longer wire, by design.** A passthrough net drawn along the line (tally's MIC_PASSTHROUGH), the shared source wire
  to a farther sibling (opamp's `in`), a return wire back to a control pin (bms FB) are each longer than today. That is
  the person's drawing (readability over compactness); the checker's wire mm will rise on the changed sheets.
- **New crossings.** A long net along the line meets the ground drops of the parts hung on it (tally: R21, R22). Ground
  stubs are reservations, so the wire runs under them; if a sheet gains more than one crossing net, stop and report.
- **Wrong-way wires.** A net that leaves a line part on its input side to reach a group placed at the right end (pmod's
  -HV from B1 pin 5 to J5) makes a U round the part. If the picture is worse than today's stacking, rule 3 needs the
  net's pin side: join at the right end only when the link leaves a line part to the right or downward.
- **The demo gate.** opamp changes in step 5 only. If any other demo changes in any step, stop: a rule fired where it
  should not.
- **Model leak.** Step 4 edits the solver: if a sheet without a line changes with the switch on, stop and find the term;
  do not tune around it.
- **Timing.** Side-by-side groups have more pairs within the 30 mm lazy radius than stacked ones; watch the placement
  seconds (handoff: time every real-sheet test). Stop if a sheet's solve time doubles.
- **Stop conditions** in general: three failed attempts at a step; any build that stops building; a demo worse in the
  picture; throughs or shorts up anywhere.

**The supply backbone switch.** Backbones make lines longer and straighter (one wire with hangs), so they help; the two
interact on bms (step 2 moves the divider onto +3V3, next to the output capacitors whose text room the repair after the
solve already fixes; the repair must be rerun and may fire differently) and on pmod (the +HV wire that runs back to J7
is a chain rail drawn as a wire; see question 5). Measure both switch states in every step that changes a backbone sheet
(bms, pmod, piaa, tally_power, uno).

**The `flat-prices` branch** (dearer bends and sheet height) works inside the stacked order and cannot put two groups
level (1.1 item 5), so it is the remedy for the single-group sheets (buck, lm317, piaa, uno, bms's spacing) and this
design for the multi-group ones; they overlap on bms and on any sheet whose solve reacts to height. Both edit
`ladder_solve.py` only in step 4, and the handoff's rule is one solver-file branch at a time: steps 1 to 3 (planner only)
can run while `flat-prices` is open; step 4 starts after it merges or is dropped, and its gate is measured on top of it.
A dearer height also makes item 2's price relatively cheaper: recalibrate `_STEP_MM` on whichever prices are then
current.

## 6. Questions for the owner

1. **Width limit:** break a line at a block boundary above 250 mm (A4 landscape), or let the page fit move to A3 and
   keep one line? *Recommend breaking at 250 mm*: the widest of the 13 matched human drawings is 230 mm (pmod_hv, its
   connectors at the sheet edge included).
2. **Sibling branches** (opamp): reverse the October rule "parallel circuits fed by one input are separate groups" for
   two short branches, keeping it for three or more? *Recommend yes*: KiCad's own drawing does it, and a bank of
   channels still stacks.
3. **Return blocks:** a feedback divider stands upright on the output rail and its net runs back to the controller's pin
   (the person's shape), instead of lying at the row's end? *Recommend yes.*
4. **Level as a price, the across order hard:** accept that a joined group is always right of the line (the plan
   decides), with only its height left to the solver's prices? *Recommend yes*, for the reasons in section 3.
5. **Rails that run back against the flow** (pmod's +HV and -HV, from the converter's output to connectors at the line's
   two ends): draw such a chain rail as power symbols, as the person does, rather than a wire across the sheet? It is a
   supply-backbone question (a chain rail whose pins lie at both ends of a line is not a backbone). *Recommend yes*, as a
   separate small step in that strand.

   *As built (2026-12-12, branch `rail-symbols`, `KICAD_AI_RAIL_SYMBOLS=1`, off by default).* pmod's +HV and -HV are
   signals in the engine's input (the person's +HV/-HV symbols are a project library's, which the corpus converter does
   not read as power), so "power symbols" here is the engine's equivalent for a named signal drawn without a wire: a
   local label on a stub at each pin (`style="label"`, `routing="label"`, a mechanism that already existed end to end).
   The test (`ladder_lines.back_runs`) is structural: a net drawn as a wire, no rail, every part it touches on one line
   (`plan_lines`: a `Line`'s groups left to right, else one placed group) or hung on that very net, touching exactly two
   line parts, one a one-sided part (a connector) at the line's first or last place, and the other part's pin on it facing
   away from that end. Such a wire leaves its pin away from the connector and must turn back over that part and all
   between. A passthrough between two end jacks (their pins face each other), a chain net and a net that leaves the line
   are not selected. On the 14 fixtures, four variants each, it selects pmod_hv's +HV and -HV and nothing else.
   The sandbox (`sbx/ladder.py`, `_placements`) plans once, and when the rule fires plans again with those nets as labels;
   the placement file's `"label_nets"` tells the build (`scripts/schematic_direct_smoke.py`) to draw them with
   `routing="label"`. `ladder_solve.py` and `ladder_plan.py` are untouched, so every other sheet keeps its solver cache.
   Gate with the switch on: the 12 other building sheets are numerically identical to `expected.json`; pmod_hv
   246.4 mm / 9 corners / 2 crossings / 2 fallback nets to 137.2 / 6 / 2 / 0, no throughs, shorts or field collisions;
   body box 101.6 × 18.8 to 90.2 × 19.6 mm (aspect 5.41 to 4.61; the person's 7.19). The +HV wire over the row and the
   -HV U under the converter are gone. What is worse or still unlike the person's: the output capacitors C13 and C12,
   hung on +HV and -HV, are no longer held at the converter's pins (the solver gives a hang on a net without a wire no
   pull toward its host, item 6 of 1.1): C13 stands under J7 at the left end and C12 beside J5; the sheet is narrower,
   so its aspect falls. Switch off: the gate equals `expected.json`.

   *As built, hung parts at their host (2026-12-13, branch `label-hosts`, `KICAD_AI_LABEL_HOSTS=1`, off by default).*
   A part hung on a net drawn with labels now stands at the pin it serves, joined by a short real wire that carries the
   net's label; only the far pins get a label each. The host is the plan's own: the plan made with the net as labels
   still hangs the part from a pin (`Hang.host`), and `ladder_lines.label_hosts` keeps a net when all its hung parts
   serve one pin, that pin is on the net, its part is not hung on the net and is not a one-sided part (a connector),
   and at least one pin is left for a label. `split_label_hosts` gives the solver the group (host pin first, then the
   hung parts' pins) as a wire under the net's name and the far pins as a label net under a derived name (the solver
   keys nets by name). The plan is not made again: a plan of the cut net loses the join to the end connector and drops
   that connector's group under the line. Planner and build plumbing only (approach a): `sbx/ladder.py` (`_placements`,
   `label_hosts`, `drawn_nets`), `sbx/run.py` writes `"label_hosts"` into the placement file and the planned wire
   against the group's pins, `planned_wires.nets_for_drawing` marks that wire (`"label_host"`), and
   `DirectWorkflow` draws it although the net is a label net (`_draw_planned_wires`), labels the far pins only, writes
   one label on the short wire with the net-name placer (`_write_names_and_captions`) and, where no stretch of the wire
   is clear, on a stub at the host pin (`_label_host_pins`). Both pieces carry the net's name, so the netlist check
   passes. `ladder_solve.py` and `ladder_plan.py` are untouched; only pmod_hv's solver input changes.
   On the 14 fixtures (four variants each) it fires on pmod_hv only: C13 on B1's +VOUT, C12 on its -VOUT. Gate with the
   switch on: the 12 other building sheets are identical (the built `.kicad_sch` files have the same lines as with the
   switch off); pmod_hv 137.2 mm / 6 corners / 2 crossings to 137.2 / 8 / 1, no throughs, shorts, field collisions or
   fallback nets. The +HV label stands on C13's wire; -HV's wire (pin to C12, which stands left of the pin) has no clear
   stretch, so its label is on a stub from the -VOUT pin that turns under the converter. C12's wire crosses the
   0_VOUT ground wire (the person's drawing has the same crossing). Worse: 2 more corners. Switch off: the gate equals
   `expected.json`. Pictures: scratchpad `label-hosts/corpus_pmod_hv_human_before_after.png`.
6. **Order of work:** steps 1 to 3 now (planner only, parallel to `flat-prices`), step 4 after `flat-prices` is decided?
   *Recommend yes.*

### Owner's decisions (2026-12-11)

Yes to all six: (1) a line breaks at a block boundary above 250 mm; (2) two short sibling branches may stand side by
side, three or more stay stacked; (3) a feedback divider stands upright on the output rail with its net running back to
the controller's pin; (4) the left-to-right order of a line is hard and its level is a price; (5) a chain rail whose pins
lie at both ends of a line is drawn with power symbols; (6) build rules 1 and 2 now (steps 2 and 3), rules 3 and 4 later.

## 7. As built

Detection is `backend/schematic/ladder_lines.py` (step 1); the planner reads it behind two switches, both off by default,
both in `ladder_layout.ladder_layout` (ladder_layout.py:224-232). Neither touches `ladder_plan.py` or `ladder_solve.py`,
so the solver cache key moves only for a sheet whose plan moves. With both switches unset or `0` every fixture's plan
equals main's (`tests/fixtures/flat_rows/main_plans.json`, four variants per fixture: as stored, with backbones, and both
with the chain rails drawn as power symbols as a real build has them; `tests/unit/test_flat_rows.py`), and the default
gate equals `expected.json` row for row.

**Step 2, rule 2 (`KICAD_AI_FLAT_RETURNS=1`).** `ladder_lines.hang_returns` turns each return block `return_blocks`
finds into attachments: the part on the entry net hangs below that net's wire from the line part the net leaves (the
last along the line), each next part from the one before by their shared net, and a part the roles hung on one of the
block's nets from a line part (bms: R31 under U3.5) hangs from the block's part instead. The returning net is then free
in the plan and the solver runs it back to the control pin. One change to detection: the entry net may be a chain rail
drawn as power symbols (the fixtures hold bms's +3V3 as a wire, a real build as symbols; without this the rule would not
fire in the build); `line_report` on the 14 fixtures is unchanged. Fires on bms_supply (and bitaxe_power, which still
fails on the MCP timeout). bms plan: `hang R28 on +3V3 below of L2.2 rank 2`, `hang R31 on FB below of R28.2`.

| bms_supply | wire mm | corners | crossings | fields | body w × h | aspect | corners /100 mm |
|---|---|---|---|---|---|---|---|
| main | 238.8 | 13 | 0 | 0 | 103.4 × 34.0 | 3.04 | 5.4 |
| switch on | 185.4 | 5 | 0 | 0 | 108.2 × 27.2 | 3.98 | 2.7 |
| main, backbone on | 289.6 | 12 | 0 | 0 | | | |
| switch on, backbone on | 207.0 | 6 | 0 | **1** | | | |

(human: 142.5 × 24.6, aspect 5.78, 1.8 corners /100 mm.) The long FB loop round the row is gone; R28 stands upright
over the FB junction with R31. With the backbone on, R28 stands on the +3V3 wire beside C17/C18 as the person draws it,
but D9's value text now collides with L2's reference (one field collision; the text-room repair works on hung parts'
text only). Every other sheet is a cache hit and unchanged with the switch on.

**Step 3, rule 1 (`KICAD_AI_FLAT_SPINE=1`).** `ladder_lines.main_line` returns the heaviest path when rule 1 fires;
`_plan_blocks(spine=)` makes it the first row in path order and groups the rest as before. Fires on gamma_preamp only:
`row reference#0: U7 R1 R5 U2` instead of `R5 R1 U7 | U2`.

| gamma_preamp | wire mm | corners | crossings | body w × h | aspect | corners /100 mm |
|---|---|---|---|---|---|---|
| main | 242.6 | 9 | 0 | 92.2 × 106.2 | 0.87 | 3.7 |
| switch on | 226.1 | 9 | 0 | 133.9 × 79.5 | 1.68 | 4.0 |

(human: 128.0 × 42.9, aspect 2.98.) The fold is gone: reference, bias, protection and amplifier read left to right on one
row. Corners per 100 mm rose only because the wire is shorter with the same corners. Height stays large because the two
decoupling capacitors (rail-only, not on any line) stand above and below; that is the block-arrangement item, not this
rule. Every other sheet is a cache hit and unchanged with the switch on.

**Step 4, rule 3 (`KICAD_AI_FLAT_LINE=1`, off by default; 4a and 4b in one switch).** Detection is `ladder_lines`'s rule 3
as step 1 corrected it (a connector group that joins the line only through fan-out pins, or feeds a non-first line block
as a side input). `ladder_lines.edge_joins` gives each such group with its end, the line part it joins and its own part on
the joining net. **The end rule was changed:** the spec's "left end when every link is to the line's first block" put
tally_timecode's output jack at the left, where the person draws it at the right (its one link, a passthrough net, is to
the first block's jack). `line_end` now decides by the line's terminals and then by signal direction: a line that starts
at a one-sided part (it enters the sheet through a connector) and does not end at one has its other terminal, the edge
group, at the right; one that ends at a one-sided part and does not start at one, at the left; otherwise a group that
feeds the line and is fed by none of it is an input (left), anything else an output (right). Both sheets get "right",
as both human drawings have it (tally J8; pmod J5, which the person also puts at the right edge, with J7 beside it).

Planner: `ladder_layout` places a joined group (a group of its own, not stacked, after its partner group) right of
everything placed so far (left for a left join), two gaps clear, its row level with the row of the line part it joins,
and records `LayoutRecord.lines`. `plan_from_record` writes `Plan.lines` (`Line`: per group its rows, its level row and
its parts; JSON only when non-empty), lists a line's rows together, group after group, and links `above` only within a
group (a line whose rows have another group's row among them is dropped). Solver (`ladder_solve._solve`, all under
`if plan.lines`): no row spacing or stacking between rows of different groups of one line; instead one cut variable per
pair of neighbouring groups with every body of the left group a gap left of it and every body of the right one a gap
right of it (one hard order for another); the rows before and after the line are spaced against every group's first and
last row; body exclusions across groups are implied and not written. Level is a price in the wire-and-extent and
weighted objectives: `_LEVEL_WEIGHT` (1) times |Δrow_y| at wire weight plus `_STEP_MM` (10 mm) when the rows differ,
and the same price in `_true_cost` and `_seed_price`. The checker's row-order test reads a line's groups side by side.
Without lines every fixture's plan (four variants) and the first CP-SAT model of the two power-rail variants equal
main's (`tests/fixtures/flat_lines/default_plans.json`, `default_models.json`, `tests/unit/test_flat_lines.py`).

Gate: with the switch off all 14 rows equal `expected.json`; with it on the 12 sheets without an edge group are
numerically identical to `expected.json` (same plan, same model), and the two that fire:

| sheet | setting | wire mm | corners | crossings | fallback | body w × h | aspect | corners /100 mm | solve s |
|---|---|---|---|---|---|---|---|---|---|
| tally_timecode | off | 369.6 | 18 | 3 | 0 | 98.0 × 101.3 | 0.97 | 4.9 | 103 |
| | 4a, no price | 534.7 | 20 | 1 | 0 (1 field collision) | | | | 105 |
| | 1/mm + 5 mm a step | 543.6 | 26 | 3 | 0 | | | | 104 |
| | **1/mm + 10 mm a step** | 509.3 | 22 | 0 | 0 | 125.7 × 103.9 | 1.21 | 4.3 | 103 |
| pmod_hv | off | 213.4 | 11 | 2 | 2 | 76.2 × 30.2 | 2.52 | 5.2 | 7 |
| | 4a, no price | 240.0 | 8 | 1 | 2 | | | | 7 |
| | 1/mm + 5 mm a step | 241.3 | 10 | 1 | 2 | | | | 7 |
| | **1/mm + 10 mm a step** | 246.4 | 9 | 2 | 2 | 101.6 × 18.8 | 5.41 | 3.7 | 8 |

(human: tally 177.8 × 57.9, aspect 3.07, 1.9 corners /100 mm; pmod 213.6 × 29.7, aspect 7.19, 2.3.) Without the price the
output jack stands 57 mm above the input jack; at 5 mm a step tally is level but tangled and pmod's J5 steps down a row.
At 10 mm both are level. tally: the jacks stand at both ends of one band with the stage between, as the person draws
it, and the three crossings are gone; the passthrough net runs under the stage rather than straight along the jacks' row
(a straight run would cross the stage's ground drops), which is most of the extra wire. Height does not fall: the
reference buffer stacked above and the bypass capacitor alone below set it (the block-arrangement item). pmod: J5 stands
right of the converter, level; the long +HV wire from the converter back over the row to J7 is still the dominant fault
and -HV now makes a U under the converter to J5: both are owner question 5 (rails at both ends drawn as power symbols),
a separate step. What got worse: wire length on both (tally +140 mm, pmod +33 mm), tally corners 18 to 22.

**Step 5, rule 4 (`KICAD_AI_FLAT_SIBLINGS=1`, off by default; branch `flat-siblings`).** Detection is `line_report`'s
rule 4 as step 1 wrote it (one net, drawn as a wire, feeds two components of the block graph that never rejoin, each one
of today's groups). The planner applies it in `ladder_layout.ladder_layout` right after `_plan_blocks`, through
`ladder_lines.sibling_join`, and reuses rule 3's machinery: the far branch is a joined group at the right end
(`LayoutRecord.lines`, then `Plan.lines`), placed two gaps right of what is placed, its part on the shared net level with
the fork's part on it. `ladder_solve.py` and `ladder_plan.py` are untouched; with the switch unset or `0` every plan is
main's (`test_flat_rows`, `test_flat_lines`, `test_rail_symbols` unchanged; `tests/unit/test_flat_siblings.py`).

**What changed against the definition above, and why.** (1) *Two groups, not three.* "V3 | R2 U1 | C1 Q1 C2" reads as
three groups, but the fork and the near branch are joined by a chain net (the source's output is the near branch's
input), so the fork's own row simply continues into the near branch, and only the far branch becomes a group beside it:
the line is (fork + near) | far. Splitting the fork off as a group of its own would drop the row pins that hold the
fork and the near branch on one height, for nothing. (2) *Applied on the planner's groups, not on today's greedy rows.*
`line_report` reads the rows `_plan_blocks` makes without rule 1; the planner's rows can differ (rule 1 reorders them).
`sibling_join` therefore re-checks the shape on the groups it is given: one branch must be the tail of the fork's group
(every block after the fork) and the other a whole later group; anything else (a branch split over groups, the fork in
the middle of other blocks' row with more after it, a stacked group) leaves the plan alone. (3) *The width limit* of
"when not to join" is applied to the joined line (chain widths of both groups plus two gaps against `LINE_WIDTH_MM`).
(4) *Which part is level:* the fork's part on the shared net and the far branch's first part on it (the wire that runs
along the line), not the near branch's last part.

On the 14 fixtures (four variants each, after rules 1 and 2) it fires on `opamp` only: plan `row source#0: V3 R2 U1`,
`row bjt_stage#1: C2`, `row bjt_stage#0: C1 Q1`, `line: source#0 | bjt_stage#1,bjt_stage#0 (level bjt_stage#0)`.

| demo_opamp | wire mm | corners | crossings | throughs | fields | fallback | body w × h | aspect |
|---|---|---|---|---|---|---|---|---|
| main | 233.4 | 5 | 0 | 0 | 0 | 0 | 78.5 × 85.1 | 0.92 |
| switch on | 315.5 | 8 | 0 | 0 | **1** | 0 | 119.1 × 52.1 | 2.29 |

(KiCad's drawing: 138.2 × 31.8, aspect 4.35.) The sheet now reads left to right on one band: source, op-amp stage, BJT
stage, as KiCad draws it; the other 12 building sheets are cache hits and numerically identical. What is worse: the
shared net `in` is drawn by the solver as one trunk over the op-amp stage (above its feedback resistor) with drops to
the source, R2 and C1, a long loop (+82 mm wire, +3 corners); the person draws that net with a label at C1 instead. One
field collision: U1's 37 mm value text has no free place beside the op-amp (the BJT stage now stands two gaps to its
right, the source to its left) and stays over the -5V stub; the solver reserves no room for a part's own text and the
text-room repair runs only on backbone sheets. Height is still set by the supplies column above the line (the
block-arrangement item). Switch off: the gate equals `expected.json`.
