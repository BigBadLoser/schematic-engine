# Picture review: engine sheets vs the human originals (main @ be1dbe7, runs 20261129T0611-0616Z)

KiCad's demo sheets are not on this machine (no `share/kicad/demos` next to kicad-cli), so I judged the four demos on their own merits.

## 1. Verdict per sheet
- **demo_buck**: yes. It is clean. The VOUT label is squeezed against the L101 pin.
- **demo_lm317**: with reservations. Text collides around U1: the "rect" label and the "LM317_TO-220" value sit on the D2 bypass loop.
- **demo_opamp**: with reservations. The op-amp stage sits at the bottom, and the "in" wire runs down the left edge to R2. The V1/V2 supply symbols (+5V/−5V) are jammed together.
- **demo_ampac**: with reservations. Six +12V symbols sit at six different heights, and the block titles float away from their parts.
- **corpus_bms_supply**: no. The output is not drawn as one line. +3V3 is split into four symbol stubs (L2, C17, C18, R28), and the FB divider loops under U3.
- **corpus_gamma_sipm**: with reservations. R17‖TH1 is drawn as two vertical parts joined by U-shaped detours. The RC ladder (R20–C22) is good.
- **corpus_piaa_power**: no. +5V appears as 8 separate symbols, so the power path cannot be read. There is no wire from J8 to D14; each has its own +24V symbol.
- **corpus_pmod_hv**: no. C10 and C13 are interleaved, the +5V wire crosses the +HV wire, and the two titles overlap.
- **corpus_tally_timecode**: no. The output jack J8 sits under the input jack J7 with tangled wires. C19 is stranded at the bottom, and the R18/R19 divider steps sideways.
- **corpus_uno_r4_power**: no. The J5→D1→C13/C19→VIN input chain is scattered across the top. TP14–TP17 are parked in a row at the bottom, and there are loops on U3's left side.

## 2. General causes, ranked
1. **The power path is cut into power-symbol stubs (about 30%).** The engine gives every pin on a supply net its own power symbol. The human draws the main power path as one continuous horizontal wire, hangs the caps below it, and uses one symbol per net. Seen in: piaa (+5V at U9.FB, L1, C16, D16, D17, U10, R32; +24V at J8 and D14), bms (+3V3 at L2, C17, C18, R28), uno (VCC at J5/D1; VDD at D1, U3, C13; +5V at R36, D2, U5), pmod (+5V at J7, L1, C10), ampac (+12V six times). This is a **placement-plan issue**: a supply net that runs through a chain is classed as a rail, not as the chain's backbone.
2. **Parts that only touch rails, and connectors, are parked away from their partners, against the signal flow (about 20%).** Seen in: uno TP14–TP17 in a bottom row and J5 on its own; tally C19 stranded, and output jack J8 on the left beside J7 (the human puts it at the far right); piaa R32/D18 (the power LED) in the Input area; opamp and ampac supply sources V1/V2/V3 in a top-left corner. The human puts decoupling caps next to their pin, test points on their net, and output connectors on the right. **Placement plan**: nothing pulls these parts toward their partners.
3. **No common ground or rail baseline, and grounded pins not tied together (about 15%).** The engine's GND symbols land at 4–8 different heights per sheet, and each ground pin gets its own symbol: bms U3 pins 1/9 at two heights, gamma U9 pins 3/4, uno U3 pins 6/13, piaa U9 pins 3/5. The human joins those pins and lines the grounds up in a row (see the cap rows in bms and pmod). **Solver objective**: it has no alignment term for rail terminals. Merging the pins is a **routing** fix.
4. **Small standard shapes are not recognised, so the router makes detours (about 15%).** A divider is drawn stepped instead of as a straight vertical stack (tally R18/R19; bms R28/R31 with the FB wire looping under U3). A parallel pair is drawn as two vertical parts joined by U-loops (gamma R17‖TH1 and the Q4 base wire). Uno R35/R37 loop around U3. The pmod and tally tangles also fall here. **Placement plan** (local templates), then **routing**.
5. **Text placement (about 15%).** Values and references overlap bodies and wires: bms "VSS8D3M10-M3/I" over U3; lm317 "rect" and "LM317_TO-220"; tally LTC_IN on top of DET_IN; piaa the NCP1117 value over a PWR_FLAG; gamma "Thermistor_PTC" printed far from TH1, with the TH1 reference on the body. Labels sit mid-wire or are rotated (ampac VOUT, tally LTC_RX). Block titles drift away from their members or overlap each other (pmod; uno "Dc Jack"; piaa "Buck"; ampac "Output Stage"). PWR_FLAG diamonds without text are scattered on parts (opamp R5/R7/U1, ampac R8, pmod C10/C12). **Text/label issue.**
6. **Crossings on corpus sheets (minor).** A rough count of wires passing over wires gives pmod 2, tally 4, uno 7, gamma 1, piaa 1, demos 0. A few of these may be pass-throughs at junctions. **Routing.**

## 3. Where the engine matches or beats the human
- The demos have no crossings, and lm317 and buck read cleanly left to right.
- The gamma RC ladder (R20/C21/R21/C22) and the uno output cap row (C15–C18) match the human idiom.
- The ampac differential pair Q2/Q3 is mirrored and easy to recognise.
- No DNP clutter.

## 4. Images
Engine left and human right, or engine above and human below when both drawings are wide:
`/tmp/claude-0/-home-user-schematic-engine/ef81c31f-8f02-546a-880b-b883ac5af0ac/scratchpad/review/sbs_<sheet>.png` for each of the 10 sheets. The demos show the engine sheet alone.

## Uncertainty
- The percentages are my judgement, not measurements.
- The human crops are the bounding box of the given parts plus 18 mm, so some neighbouring context is cut or added.
- I did not check pin-level electrical correctness.
