# Human-drawn microcontroller sheets to use as baselines (search of 2026-11-29)

Found by an agent that rendered and looked at every candidate. Not yet fixtures: none has been run through the engine's
parser. Licences were read from the first line of each licence file only. Part counts exclude power symbols.

## Shortlist, ranked

| # | sheet | MCU | parts | source @ commit | licence | file | notes |
|---|---|---|---|---|---|---|---|
| 1 | rp-micro | RP2040 | 42 | github.com/siderakb/rp-micro @a7baf36 | CERN-OHL-P | `hardware/rp-micro.kicad_sch` | every GPIO on a short stub to a global label; regions divided by dashed lines; two symbols from a local library |
| 2 | stm32g4-usbd-devboard | STM32G431 | 29 | github.com/rafaelmartins/stm32-usbd-devboards @1cd5df4 | CERN-OHL-S | `pcb/stm32g4-usbd-devboard/` | six titled boxes, fan-out entirely by labels; eight DNP parts; one custom symbol |
| 3 | esp-rust-board | ESP32-C3-MINI-1 | 55 | github.com/esp-rs/esp-rust-board @efe1e8a | CERN-OHL-P | `hardware/esp-rust-board/esp-rust-board.kicad_sch` | module, USB-C, charger, buck, sensors, header in titled boxes; local libraries; a logo bitmap |
| 4 | bms-c1 esp32-c3 sub-sheet | ESP32-C3-MINI-1 | 19 | github.com/LibreSolar/bms-c1 @7c2dcc1 | CERN-OHL-W | `kicad/esp32-c3.kicad_sch` | best small first target: module, EN RC and reset, CAN and RS-485 transceivers; hierarchical labels; local R/C symbols |
| 5 | Raspberry Pi RP2040 Minimal R3 | RP2040 | ~37 | datasheets.raspberrypi.com/rp2040/Minimal-KiCAD.zip | MIT | | the vendor's drawing; every symbol in a private library |
| 6 | tallytime mcu | RP2040 | 22 | github.com/micro-henry/tallytime-hardware @31e8794 | CERN-OHL-S | `sheets/mcu.kicad_sch` | MCU core only, a hierarchical label per GPIO, no connector |
| 7 | pico-with-kicad ch05 | RP2040 | 27 | github.com/raspberrypipress/raspberry-pi-pico-with-kicad @6af0b2e | CERN-OHL-P | `eg/ch05/KiCAD_Board_3_Minimal_Full_RP2040.kicad_sch` | standard-library version of 5 |
| 8 | stm32-devboard | STM32F103 | 32 | github.com/devnithw/stm32-devboard @9c80b74 | MIT | `stm32_board.kicad_sch` | the "everything wired" contrast; reasonable, not exemplary |

Reserves: bitaxeUltra `esp32.kicad_sch`; KiCad demo royalblue54L `sch/nRF54L15.kicad_sch`; Arduino UNO R4 Minima redraw.

Rejected (do not search again): STM-LORA (module with a 17-wire bundle); EliteMicro2040 / EnvOpenPico (cramped, overlapping
text); Olimex ESP32-C3-DevKit-Lipo (94 parts, buses); USB_Dongle_KiCad (no licence); RP2040_Mouse (odd ground strapping);
esp32-zxspectrum, silkscreen-pcb, stickhub (too big); dut_hub, prismo, DonCon2040 (modules only); Arduino Nano/Uno/Mega
redraws (noisy labels); tiny_tapeout rp2040; Cynthion debugger. No KiCad files: SparkFun Thing Plus ESP32-C6 / RP2350,
Watchy, WeAct BlackPill, blackmagic-hardware, Olimex RP2040-PICO30. Untried: keyboards, WCH CH32, Adafruit, Pimoroni.

## KiCad's originals of the four demos (gitlab.com/kicad/code/kicad @45bd0b2, `demos/`)

- demo_lm317: `simulation/power_supplies/LM317_power_supply/power_supply.kicad_sch`
- demo_buck: `simulation/power_supplies/buck_conv/buck_conv.kicad_sch`
- demo_ampac: `simulation/amplifier-ac/amplifier-ac.kicad_sch`
- demo_opamp: `simulation/generic_models/generic_opamp_bip.kicad_sch`

## What the best sheets have in common

- **Labels on pins.** Each MCU pin ends in a short stub and a label, the labels in a column. Real wires only for parts
  that belong to a pin: crystal, USB series resistors, EN/RUN RC, BOOT pull-up.
- **Connectors** sit on the right and take the same labels in pin order.
- **Decoupling** is a horizontal row per rail hung from a power symbol, away from the MCU, sometimes with "near pin N"
  notes; only special capacitors (VREG, VDDA) sit at their pin.
- **Usual places:** crystal left of XIN/XOUT, flash left or below, USB top-left. The MCU is never rotated.
- **Regions:** blocks are marked by a title, a box or a dashed divider on a coarse grid; flow inside a block runs left to right.
- Power symbols on every rail, ground pointing down; no-connect flags on unused pins; DNP parts stay drawn.
