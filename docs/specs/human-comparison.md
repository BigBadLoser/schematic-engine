# Engine sheets beside the human originals

Measured by `scripts/ci/compare_human.py` (read-only; no engine behaviour changed). Engine side: the newest build of each gate
sheet under `$SBX_WORK_DIR/runs/*-check-<sheet>`, all from the default full gate of 2026-12-11 (06:06 to 06:16 for the corpus,
05:55 to 05:57 for the demos); each one's wire mm, corners and crossings equal `tests/fixtures/check_all/expected.json`, so none
is a switch-on run. Human side: the original sheet (corpus snapshot; for the four demos KiCad's own demo folder, passed with
`--demos-dir`, which is not in the repository), **cut down to the same reference designators** as the engine's drawing
(`demo_lm317`: R2 and R5 are not on the human sheet and are left out of both sides). Cut: the human symbols with those
references, the wire joining their pins (a wire that runs on to a part that is not kept is trimmed back to the last kept pin or
branch), and the power symbols and net labels on that wire or within 30 mm of it along the wire. The engine side goes through
the same code (it keeps everything, and reproduces the gate's wire/corner/crossing counts exactly).

Definitions. Body box: union of the symbol body outlines (no pins, no text). Wire groups: electrically separate wire pieces
after the cut. Corners per group: corners / groups. Straight fraction: of the groups that join two or more parts, those
drawn as one segment. Nearest centre: for each part, the distance from its body centre to the nearest other body centre;
median over parts, and the smallest. Hang pitch: x distance between neighbouring two-pin parts standing upright on the same
side of one horizontal wire (directly, or through a vertical drop). Main row: the y with the most horizontal wire; "on main row
axis" counts two-pin parts with both pins at that y; "touching main row" counts parts with a pin on a wire at that y.
Crossings and wire mm come from `sbx.kpi.compute`, the checker the gate uses. `corpus_bitaxe_power` is **unmatched**: it did not
build in the newest gate (known failure, MCP Pro timeout), so there is no engine drawing to measure.

## Sheets

| sheet | engine build | against gate record | human source | references matched | not on the human sheet |
|---|---|---|---|---|---|
| demo_buck | 20261211T055517Z | same as the gate record | buck_conv.kicad_sch | 8/8 | - |
| demo_lm317 | 20261211T055526Z | same as the gate record | power_supply.kicad_sch | 12/14 | R2 R5 |
| demo_opamp | 20261211T055555Z | same as the gate record | generic_opamp_bip.kicad_sch | 14/14 | - |
| demo_ampac | 20261211T055712Z | same as the gate record | amplifier-ac.kicad_sch | 23/23 | - |
| corpus_bitaxe_power | - | - | - | - | UNMATCHED: no engine drawing in the newest gate build (the sheet did not build) |
| corpus_bms_supply | 20261211T060640Z | same as the gate record | power_supply.kicad_sch | 14/14 | - |
| corpus_gamma_preamp | 20261211T060813Z | same as the gate record | preamp.kicad_sch | 11/11 | - |
| corpus_gamma_sipm | 20261211T060908Z | same as the gate record | sipm_board.kicad_sch | 15/15 | - |
| corpus_piaa_power | 20261211T061053Z | same as the gate record | power.kicad_sch | 14/14 | - |
| corpus_pico_hbridge | 20261211T061201Z | same as the gate record | h_bridge.kicad_sch | 10/10 | - |
| corpus_pmod_hv | 20261211T061237Z | same as the gate record | HV-BOARD.kicad_sch | 8/8 | - |
| corpus_tally_power | 20261211T061255Z | same as the gate record | power.kicad_sch | 23/23 | - |
| corpus_tally_timecode | 20261211T061448Z | same as the gate record | timecode.kicad_sch | 19/19 | - |
| corpus_uno_r4_power | 20261211T061639Z | same as the gate record | Power.kicad_sch | 30/30 | - |

## Per sheet

### Size (human / engine)

| sheet | parts matched | body width | body height | body area | parts per 100 mm2 | aspect w/h | extent w (bodies+wire) | extent h |
|---|---|---|---|---|---|---|---|---|
| demo_buck | 8/8 | 106.4 / 62.2 | 29.8 / 29.8 | 3176 / 1857 | 0.25 / 0.43 | 3.57 / 2.09 | 106.4 / 66.0 | 34.9 / 37.5 |
| demo_lm317 | 12/14 | 118.9 / 107.4 | 34.3 / 29.2 | 4076 / 3138 | 0.29 / 0.38 | 3.47 / 3.68 | 128.3 / 107.4 | 39.4 / 35.6 |
| demo_opamp | 14/14 | 138.2 / 78.5 | 31.8 / 85.1 | 4387 / 6678 | 0.32 / 0.21 | 4.35 / 0.92 | 141.0 / 81.0 | 38.1 / 97.8 |
| demo_ampac | 23/23 | 164.6 / 125.1 | 68.1 / 89.7 | 11204 / 11216 | 0.21 / 0.21 | 2.42 / 1.40 | 164.6 / 125.1 | 76.2 / 105.4 |
| corpus_bms_supply | 14/14 | 142.5 / 103.4 | 24.6 / 34.0 | 3511 / 3519 | 0.40 / 0.40 | 5.78 / 3.04 | 148.8 / 113.0 | 27.9 / 47.0 |
| corpus_gamma_preamp | 11/11 | 128.0 / 92.2 | 42.9 / 106.2 | 5495 / 9789 | 0.20 / 0.11 | 2.98 / 0.87 | 133.3 / 92.2 | 49.5 / 121.9 |
| corpus_gamma_sipm | 15/15 | 127.6 / 152.4 | 39.6 / 43.2 | 5061 / 6581 | 0.30 / 0.23 | 3.22 / 3.53 | 139.7 / 167.6 | 52.1 / 50.8 |
| corpus_piaa_power | 14/14 | 157.2 / 141.0 | 37.6 / 21.3 | 5910 / 3008 | 0.24 / 0.47 | 4.18 / 6.61 | 157.2 / 146.1 | 41.4 / 33.0 |
| corpus_pico_hbridge | 10/10 | 113.0 / 57.1 | 42.7 / 50.3 | 4823 / 2874 | 0.21 / 0.35 | 2.65 / 1.14 | 119.4 / 62.2 | 52.1 / 62.2 |
| corpus_pmod_hv | 8/8 | 213.6 / 76.2 | 29.7 / 30.2 | 6348 / 2303 | 0.13 / 0.35 | 7.19 / 2.52 | 230.1 / 83.8 | 33.0 / 34.3 |
| corpus_tally_power | 23/23 | 152.4 / 123.2 | 65.5 / 85.7 | 9987 / 10560 | 0.23 / 0.22 | 2.33 / 1.44 | 154.7 / 126.5 | 71.4 / 95.2 |
| corpus_tally_timecode | 19/19 | 177.8 / 98.0 | 57.9 / 101.3 | 10297 / 9936 | 0.18 / 0.19 | 3.07 / 0.97 | 177.8 / 100.3 | 61.2 / 114.3 |
| corpus_uno_r4_power | 30/30 | 178.1 / 210.8 | 58.4 / 131.6 | 10402 / 27738 | 0.29 / 0.11 | 3.05 / 1.60 | 183.1 / 215.9 | 71.1 / 144.8 |

### Wire (human / engine)

| sheet | wire mm | corners | wire groups | corners per group | corners per 100 mm | crossings |
|---|---|---|---|---|---|---|
| demo_buck | 138.4 / 68.6 | 2 / 1 | 10 / 10 | 0.20 / 0.10 | 1.4 / 1.5 | 0 / 0 |
| demo_lm317 | 340.4 / 189.2 | 11 / 9 | 9 / 13 | 1.22 / 0.69 | 3.2 / 4.8 | 1 / 0 |
| demo_opamp | 209.6 / 233.4 | 7 / 5 | 19 / 20 | 0.37 / 0.25 | 3.3 / 2.1 | 0 / 0 |
| demo_ampac | 495.3 / 299.7 | 12 / 11 | 25 / 25 | 0.48 / 0.44 | 2.4 / 3.7 | 1 / 0 |
| corpus_bms_supply | 276.9 / 238.8 | 5 / 13 | 17 / 21 | 0.29 / 0.62 | 1.8 / 5.4 | 1 / 0 |
| corpus_gamma_preamp | 214.6 / 242.6 | 7 / 9 | 13 / 17 | 0.54 / 0.53 | 3.3 / 3.7 | 4 / 0 |
| corpus_gamma_sipm | 355.6 / 328.9 | 6 / 14 | 15 / 17 | 0.40 / 0.82 | 1.7 / 4.3 | 0 / 0 |
| corpus_piaa_power | 221.0 / 174.0 | 5 / 8 | 9 / 26 | 0.56 / 0.31 | 2.3 / 4.6 | 0 / 1 |
| corpus_pico_hbridge | 245.1 / 306.1 | 6 / 7 | 16 / 14 | 0.38 / 0.50 | 2.4 / 2.3 | 0 / 2 |
| corpus_pmod_hv | 172.7 / 213.4 | 4 / 11 | 11 / 14 | 0.36 / 0.79 | 2.3 / 5.2 | 0 / 2 |
| corpus_tally_power | 410.2 / 299.7 | 17 / 16 | 23 / 40 | 0.74 / 0.40 | 4.1 / 5.3 | 3 / 1 |
| corpus_tally_timecode | 467.4 / 369.6 | 9 / 18 | 17 / 22 | 0.53 / 0.82 | 1.9 / 4.9 | 0 / 3 |
| corpus_uno_r4_power | 466.1 / 767.0 | 12 / 27 | 31 / 42 | 0.39 / 0.64 | 2.6 / 3.5 | 0 / 5 |

### Spacing (human / engine)

| sheet | nearest centre, median | nearest centre, min | hang pitch, median | hang pitch, min | pitch pairs |
|---|---|---|---|---|---|
| demo_buck | 15.7 / 11.7 | 11.4 / 10.4 | 19.05 / - | 19.05 / - | 1 / 0 |
| demo_lm317 | 12.5 / 11.4 | 7.6 / 7.6 | 10.79 / 8.26 | 7.62 / 7.62 | 4 / 4 |
| demo_opamp | 11.6 / 12.8 | 9.9 / 9.7 | 19.05 / - | 19.05 / - | 1 / 0 |
| demo_ampac | 15.2 / 10.8 | 6.7 / 6.7 | - / 6.35 | - / 6.35 | 0 / 6 |
| corpus_bms_supply | 10.3 / 8.9 | 10.2 / 8.1 | 10.16 / 8.89 | 10.16 / 8.89 | 3 / 2 |
| corpus_gamma_preamp | 11.4 / 19.4 | 7.6 / 7.6 | 7.62 / - | 7.62 / - | 2 / 0 |
| corpus_gamma_sipm | 12.7 / 11.6 | 5.1 / 10.7 | - / 8.89 | - / 3.81 | 0 / 4 |
| corpus_piaa_power | 12.1 / 10.9 | 6.8 / 7.6 | - / - | - / - | 0 / 0 |
| corpus_pico_hbridge | 17.5 / 12.4 | 17.5 / 12.4 | - / - | - / - | 0 / 0 |
| corpus_pmod_hv | 23.5 / 12.7 | 16.5 / 9.3 | - / - | - / - | 0 / 0 |
| corpus_tally_power | 11.7 / 12.8 | 6.2 / 7.8 | 19.05 / - | 6.35 / - | 4 / 0 |
| corpus_tally_timecode | 13.1 / 9.6 | 7.6 / 8.0 | - / - | - / - | 0 / 0 |
| corpus_uno_r4_power | 8.9 / 12.7 | 5.1 / 7.6 | 7.62 / 10.16 | 5.08 / 7.62 | 9 / 7 |

### Shape (human / engine)

| sheet | power symbols | power nets | symbols per power net | part-joining wire groups | straight | straight fraction | 2-pin parts on main row axis | parts touching main row |
|---|---|---|---|---|---|---|---|---|
| demo_buck | 5 / 6 | 1 / 2 | 5.00 / 3.00 | 5 / 5 | 2 / 5 | 0.40 / 1.00 | 1 / 2 | 2 / 6 |
| demo_lm317 | 2 / 7 | 1 / 2 | 2.00 / 3.50 | 8 / 7 | 1 / 1 | 0.12 / 0.14 | 0 / 0 | 0 / 8 |
| demo_opamp | 11 / 16 | 3 / 4 | 3.67 / 4.00 | 9 / 7 | 1 / 3 | 0.11 / 0.43 | 2 / 1 | 4 / 5 |
| demo_ampac | 14 / 16 | 2 / 3 | 7.00 / 5.33 | 11 / 11 | 1 / 3 | 0.09 / 0.27 | 2 / 1 | 4 / 7 |
| corpus_bms_supply | 12 / 17 | 3 / 3 | 4.00 / 5.67 | 7 / 6 | 2 / 3 | 0.29 / 0.50 | 2 / 0 | 3 / 1 |
| corpus_gamma_preamp | 12 / 14 | 2 / 3 | 6.00 / 4.67 | 5 / 5 | 0 / 1 | 0.00 / 0.20 | 1 / 0 | 3 / 1 |
| corpus_gamma_sipm | 7 / 9 | 1 / 2 | 7.00 / 4.50 | 8 / 8 | 2 / 4 | 0.25 / 0.50 | 0 / 0 | 0 / 3 |
| corpus_piaa_power | 13 / 27 | 5 / 6 | 2.60 / 4.50 | 6 / 4 | 1 / 4 | 0.17 / 1.00 | 2 / 3 | 6 / 7 |
| corpus_pico_hbridge | 4 / 8 | 2 / 3 | 2.00 / 2.67 | 8 / 8 | 4 / 6 | 0.50 / 0.75 | 0 / 0 | 0 / 1 |
| corpus_pmod_hv | 7 / 12 | 2 / 3 | 3.50 / 4.00 | 4 / 3 | 0 / 1 | 0.00 / 0.33 | 1 / 0 | 2 / 1 |
| corpus_tally_power | 15 / 32 | 6 / 6 | 2.50 / 5.33 | 17 / 8 | 4 / 7 | 0.24 / 0.88 | 0 / 2 | 0 / 4 |
| corpus_tally_timecode | 8 / 14 | 2 / 3 | 4.00 / 4.67 | 12 / 10 | 3 / 3 | 0.25 / 0.30 | 0 / 0 | 3 / 2 |
| corpus_uno_r4_power | 20 / 37 | 6 / 7 | 3.33 / 5.29 | 15 / 11 | 5 / 3 | 0.33 / 0.27 | 2 / 0 | 10 / 5 |

## Medians over the sheets

| metric | human median | engine median | median of engine/human | sheets |
|---|---|---|---|---|
| body width | 142.49 | 103.38 | 0.73 | 13 |
| body height | 39.65 | 50.29 | 1.31 | 13 |
| body area | 5495.21 | 6580.63 | 1.00 | 13 |
| parts per 100 mm2 | 0.24 | 0.23 | 1.00 | 13 |
| aspect | 3.22 | 1.60 | 0.53 | 13 |
| wire mm | 276.86 | 242.57 | 0.86 | 13 |
| corners | 7 | 11 | 1.29 | 13 |
| corners per 100 mm | 2.42 | 4.26 | 1.47 | 13 |
| corners per group | 0.40 | 0.53 | 0.98 | 13 |
| crossings | 0 | 0 | 0.00 | 5 |
| nearest centre, median | 12.52 | 11.69 | 0.90 | 13 |
| nearest centre, min | 7.62 | 8.03 | 1.00 | 13 |
| hang pitch, median | 10.16 | 8.89 | 0.88 | 3 |
| power symbols | 11 | 14 | 1.71 | 13 |
| straight fraction | 0.24 | 0.43 | 2.00 | 11 |
| parts touching main row | 3 | 4 | 0.67 | 9 |

## Reading

Where the engine differs, over 13 matched sheets (human / engine, medians over sheets):

* **Narrower and taller.** Body-box width is smaller in 11 of 13 sheets (median ratio 0.73; 143 / 103 mm), height larger in 10
  of 13 (median ratio 1.31; 40 / 50 mm). Aspect ratio 3.2 / 1.6; the engine's is under 2 on 7 sheets, the human's on none.
  Total body area is about the same (median ratio 1.00): the engine uses a similar area, but stacked, not in one row.
  The width gap is largest on corpus_pmod_hv (0.36), pico_hbridge (0.51), tally_timecode (0.55), demo_opamp (0.57),
  demo_buck (0.58). Exceptions: corpus_gamma_sipm (1.19) and corpus_uno_r4_power (1.18), where the engine is wider.
* **More bends for the wire it draws.** Corners per 100 mm of wire 4.3 / 2.4 (higher in 11 of 13); corners 11 / 7 (more
  in 8 of 13). Corners per wire group are about equal (0.53 / 0.40), so the extra corners come from more, shorter wire pieces
  with a bend each. Wire length is shorter in 8 of 13 sheets (median ratio 0.86). Crossings: human 10, engine 14 in total;
  the engine has them on uno_r4_power (5), tally_timecode (3), pico_hbridge and pmod_hv (2 each), piaa_power and tally_power (1 each);
  the human on gamma_preamp (4), tally_power (3), and demo_lm317, demo_ampac and bms_supply (1 each).
* **More power symbols, not one at the rail's end.** Engine 14 / human 11 per sheet (median ratio 1.71, more on every one of the 13
  sheets); symbols per power net 4.5 (engine) / 3.7 (human) on the median sheet. The human shares one symbol along a rail; the engine puts one
  at each part.
* **Nearest-centre distance is about equal to a little smaller**: median over sheets 11.7 / 12.5 mm (ratio 0.90; smaller in 9 of
  13); the smallest distance is about the same (median over sheets 8.0 / 7.6 mm). So parts are not packed closer in a row; the engine's crampedness is
  mostly the narrower, taller footprint and the stacking, plus four sheets where the nearest distance is clearly smaller
  (engine / human: demo_buck 11.7 / 15.7, demo_ampac 10.8 / 15.2, pmod_hv 12.7 / 23.5, tally_timecode 9.6 / 13.1; pico_hbridge 12.4 / 17.5).
* **Hang pitch** (upright parts side by side on a rail): only three sheets have pairs on both sides: demo_lm317 10.8 / 8.3 mm
  (human / engine), bms_supply 10.2 / 8.9, uno_r4_power 7.6 / 10.2 (the engine is wider there). The engine is 1.3 to 2.5 mm tighter on two
  of three; too few sheets for a firm claim.
* **Straight nets**: the engine's fraction of one-segment part-to-part nets is higher (0.43 / 0.24; higher in 12 of 13 sheets): the engine draws short direct nets and then spends its bends on the long ones; the human draws fewer
  but longer bent ones.
* **On one rail**: human sheets have a 2-pin part on the main row axis in 8 of 13 sheets (series parts in the row), the engine
  in 5; parts touching the main row, median 3 / 4 but 9 of 13 sheets measurable and mixed (human higher on bms_supply, uno_r4_power, preamp; engine higher on lm317, sipm, tally_power). This measure is weak (below).

## Trust

Least trusted first. (1) *Main row* measures: the definition (the busiest horizontal wire) picks different lines on the two
sides, and the human often draws two rails; treat as an illustration. (2) *Wire mm, corners and crossings of the human side*:
the human connects many nets with net labels (pico_hbridge A and B, the left half of bms, the sheet-edge nets), which have no
wire, so the human has less wire and fewer corners where the engine draws the connection; the engine's "more bends" is partly
this. (3) *Hang pitch*: only 3 sheets have pairs on both sides. (4) *Power symbols per net*: the human's far-away symbols
beyond 30 mm of wire are not counted, and a power symbol set directly on a pin is counted the same as one on a stub.
(5) *Body box*: includes far-flung parts (a connector the human put 100 mm away: pmod_hv's J5 and J7 on the right of the
human sheet), which widens the human box; the cropped pictures show it. (6) Parts per area depends on the body box and so on (5).
Body boxes come from library outlines, not text, which are the same on both sides.

Pictures (human cropped to the matched parts on top, engine below, same scale; largest body-area gap, plus bms_supply and tally_timecode):
`/tmp/claude-0/-home-user/ef81c31f-8f02-546a-880b-b883ac5af0ac/scratchpad/human-compare/*_human_vs_engine.png`
(corpus_pmod_hv, corpus_piaa_power, demo_buck, corpus_pico_hbridge, corpus_bms_supply, corpus_tally_timecode).

