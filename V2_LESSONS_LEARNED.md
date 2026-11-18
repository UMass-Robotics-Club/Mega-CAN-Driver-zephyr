# MEGA-CAN (GIGE) V1 → V2: Lessons Learned & Fix List

Everything that cost us time or risk during V1 bring-up (Oct 20 – Nov 12, 2026), with the V2 fix.
Sources: bring-up sessions, *Mega-CAN Board Review 10-20-26*, *Mega-CAN BOM Check 10-20-26*, `ON_BOARD_TESTING.md`.

Severity: 🔴 blocked or nearly damaged the board · 🟠 cost real time · 🟡 annoyance / polish

---

## 1. Power

| # | Sev | What happened | V2 fix |
|---|---|---|---|
| P1 | 🔴 | **Back-feed into U7 when bench-powering the 5 V rail (P8).** 5 V on P8 flows backwards through L1 and U7's high-side body diode into U7's input (C11 ≈ P8 − 0.5 V). Above ~4.7 V on P8, U7's input passes its ~4.2 V UVLO, U7 wakes up and fights the supply (~0.3 A draw). We had to run bring-up at 4.4 V. | V2 plan is 5 V-only input, so drop the onboard high-voltage buck. If a buck stays: put a **0 Ω / solder jumper between L1 and the 5 V rail** (open it for bench power), or an ideal-diode/ORing FET, so injecting at the rail can't back-feed the buck. |
| P2 | 🔴 | **No reverse-polarity protection on the bench-power entry (P8).** D2 only protects J3. Swapped jumpers on P8 would put −5 V straight on the rail. | Dedicated, **keyed** bench-power connector with reverse protection (P-FET or ideal diode), or make J3 the only input. |
| P3 | 🔴 | **U7 likely damaged** (FB-to-GND went 2.97 kΩ → 2.0 kΩ). Suspects: the 10/22 run on an unregulated supply with no current readout, and the 10/27 12 V event (5 V rail collapsed, 0.4 A draw). Root cause never confirmed. | Input TVS + bulk cap at J3; follow U7 input-cap layout rules (see P8). Verify the J3 path on a known-good supply before declaring it OK. |
| P4 | 🟠 | **U7 EN pin (pin 5) left unconnected.** It worked only because the TPP36308/TPS54302 have an internal weak pull-up (~1 µA), so it's noise-sensitive. | Tie EN to VIN through a divider (sets a real UVLO) or a pull-up. Never leave EN floating. |
| P5 | 🟠 | **Power-good pull-ups go to 5 V** (R3/R4, 499 kΩ). PG_1.8V doubles as the MCU reset (it only worked because R28 10 kΩ to 3.3 V overpowers it). | Pull PG nets to **3.3 V**. Use a proper reset supervisor or a clean PG→nRESET path. |
| P6 | 🟠 | **High, slow start-up current; OCP tripped on every switch-on above ~3 V.** Large capacitance on the 5 V rail (incl. 6 × 2 × 10 µF CAN split caps) plus half-powered chips between 2 and 3.5 V. | Reduce bulk on the 5 V rail (CAN split caps → 4.7 nF, see C1). Consider a load switch with controlled slew on the 5 V rail. Document: "use CC limit, not OCP, for first power". |
| P7 | 🟡 | **Supply/lead resistance caused UVLO oscillation.** ~4 Ω of breadboard + Dupont + grabber contacts dropped 0.4 V at 0.1 A, parking the board on buck turn-on thresholds: current never settled, readings bounced. | Bench-power input should be a **screw terminal or 2-pin locking connector** rated for amps, not a 2.54 mm pin header. |
| P8 | 🟡 | Input caps far from U7 (from the 10/20 review). | Input caps within ~2 mm of VIN/GND pins, tight SW loop. |
| P9 | 🟡 | P8's two 2.54 mm pins are too close for two test grabbers. | Bench-power terminal plus separate, spaced, labeled rail test points. |

## 2. BOM / assembly

| # | Sev | What happened | V2 fix |
|---|---|---|---|
| B1 | 🔴 | **R1 substituted: 470 kΩ (marked "474") instead of 453 kΩ.** 3.3 V rail runs at ~3.42 V (worst case ~3.6 V, above the PHY's 3.47 V max). The BOM showed a 953 kΩ part (→ ~5 V on the 3.3 V rail) as a possible match. | **Lock critical parts: no substitutions** on feedback resistors, oscillators, regulators, MCU. Review the assembler's BOM match line by line before ordering. |
| B2 | 🔴 | **U5 (PHY 25 MHz) may have been matched to a passive crystal** instead of an oscillator (no output driver → dead PHY). | Lock U5 to an exact oscillator MPN. Footprint that only fits the oscillator. |
| B3 | 🟠 | **U7 substituted: TPS54302 (28 V max) vs TPP363080 (36 V).** Silently lowered the max input. | Lock the part, or design to the substitute's limits. |
| B4 | 🟠 | Q3 (PHY 1.2 V pass FET) had 3 different part numbers in the BOM, so pinout risk. | Single locked MPN; verify G-S-D pinout. |
| B5 | 🟠 | U9 (MCU) had 4 different part-number spellings (CA80/CA90/CA91, 4010/8110). `flash.py` and the DFP pack depend on the exact part. | One exact MPN in the BOM; note it in the firmware README. |
| B6 | 🟡 | J3 barrel jack substituted (Switchcraft RAPC712X vs Kycon KLDX-0202-B): pin size / fit uncertainty. | Lock it, or move to a screw terminal. |
| B7 | 🟡 | 27 duplicate reference designators (USB sheets); schematic didn't compile the USB sheets coherently. | Run Compile + ERC + Update PCB + annotate before every fab release. |

## 3. Debug & programming access

| # | Sev | What happened | V2 fix |
|---|---|---|---|
| D1 | 🔴 | **J2 (SWD) and J4 (UART) were not assembled: bare 1.27 mm pads.** Days lost finding cables/grabbers; ended up with micro-grabbers and soldered wires. | Have the assembler **populate debug headers**, or use a **Tag-Connect TC2030** footprint (no part to place, standard cable). |
| D2 | 🟠 | **J2 is a 20-pin Cortex Debug+ETM (FTSH-110…-007-K).** 2×5 SWD cables collide or confuse; nobody has 20-pin 1.27 mm cables lying around. | Use the standard **10-pin 2×5 1.27 mm SWD** footprint (or TC2030). Trace isn't needed. |
| D3 | 🔴 | **The UART console lives on J4, a 64-pin 1.27 mm header** (TX = pin 41, RX = pin 47). Hard to reach without a breakout. | **Dedicated 3-pin UART header** (TX/RX/GND, 2.54 mm, labeled) **or an onboard USB-UART** (e.g. CP2102N) so one USB cable gives a console. |
| D4 | 🔴 | **Board state is invisible without probing.** V1 has power LEDs (D4/D5/D3/D1), PHY-driven RJ45 LEDs (unreliable, see E2), and **one MCU status LED, D6** (net `EXT_STAT_LED`, R17 1 kΩ, active high). We initially missed D6 and assumed "no LED". During the clock hang, nothing on the board says *where* bring-up stopped. `led0` in `mega_can.dts` = PB31. The R4 schematic sheets show PB31 = USB1_VBUS_EN, but the **built PCB deviates from R4** (the dts already notes the CAN STB lines were re-routed PCB-only), and the teammate saw D6 blink at 1 Hz on this board, so PB31 is most likely `EXT_STAT_LED` on the real board. Confirm in the PCB file. Lesson: keep the schematic in sync with PCB-only changes. | **Status-at-a-glance (user requirement):** a row of labeled LEDs so you can tell what works by looking. Power: VIN, 5V, 3V3, 1V8, ETH_1V2, nRESET released. MCU: 2+ GPIO LEDs (heartbeat + error/boot-stage code, e.g. blink count = stage reached: clocks, UART, PHY, link). PHY: link + activity on fixed-strap LED pins. CAN: per-port TX/RX or one activity LED. Silk-label every LED. Firmware: blink a boot-stage code **before** clock init (on the internal oscillator), so a clock hang is visible. |
| D5 | 🟠 | **USB unusable:** D+/D− swapped at the MCU on both ports, and **R30 (0 Ω) shorts across the U6 VBUS switch** (VBUS always on, can backfeed a laptop). Ruled out USB flashing/console. | Fix the swap and DNP R30. Use USB for console (CDC) and/or DFU flashing. |
| D6 | 🟠 | **Boot ROM halts when a debugger is attached at power-up**, so the app doesn't run until you power-cycle with the probe idle or unplugged. Confusing during bring-up. | Wire **nRESET to the debug connector** and use it (`flash.py` reset-and-run). Document the behavior in the README. |

## 4. Ethernet / PHY

| # | Sev | What happened | V2 fix |
|---|---|---|---|
| E1 | 🔴 | **KSZ9031 strap pins float** (MODE[3:0], CLK125_EN, PHYAD2, LED_MODE). Firmware has to set them with MCU pulls during reset. PHYAD1/0 only via the RJ45 LEDs + 330 Ω (no 10 kΩ), so they're undefined and the PHY address varies board to board. | **Add strap resistors** (10 kΩ up/down) on every strap pin per datasheet; fixed PHY address. |
| E2 | 🟠 | **RJ45 LEDs unreliable / dark.** LED_MODE floating, LED pins double as address straps. No link indication on the board. | Set LED_MODE; correct LED + strap resistor network. |
| E3 | 🟠 | PHY power-on reset RC ≈ 1 ms (R56 10 k × C106 100 nF); datasheet wants ≥ 10 ms. Firmware works around it. | ≥ 10 ms RC (e.g. 100 nF + 100 kΩ) or MCU-controlled reset with a pull-down default. |
| E4 | 🟡 | No GMII series termination (0 Ω only on GTX_CLK/RX_CLK/TX_CLK). Risk of CRC errors at 1000. | 22–33 Ω series resistors at the source on clocks and data. |
| E5 | 🟡 | U4 (TX_CLK mux) select pin has no pull, so it's undefined until firmware drives PA22. | Add a pull resistor to the safe default (gigabit). |

## 5. CAN

| # | Sev | What happened | V2 fix |
|---|---|---|---|
| C1 | 🟠 | Split-termination caps are **10 µF / 10 V** (should be ~4.7 nF ≥ 50 V). Adds big start-up inrush (P6) and a weak bus-fault rating. | 4.7 nF, ≥ 50 V. |
| C2 | 🟡 | Termination always fitted on every port (62 + 62 Ω), so you can't run a mid-bus node. | Termination jumper/solder bridge per port. |
| C3 | 🟡 | **Silkscreen CANn = firmware can(n−1)**, plus designators P1–P6 in a different order: three naming schemes. | One naming scheme across silk, schematic and firmware (CAN0–CAN5). |

## 6. Test points / labeling

| # | Sev | What happened | V2 fix |
|---|---|---|---|
| T1 | 🟠 | **No GND test point.** Used P8 pin 2 / J2 pins / CAN pin 2. | 2+ GND test loops near power and PHY. |
| T2 | 🟠 | **Misleading silkscreen:** TP3 says "1V8" but is PG_1.8V/reset; TP4 says "3V3" but is PG_3.3V. D1's "1V8" is really reset released. | Label test points by net (`PG_3V3`, `nRESET`, `+3V3`…). |
| T3 | 🟡 | 5 V rail has no LED label (D5); P7/P8 double as rail access. | Labeled test point per rail: VIN, 5V, 3V3, 1V8, ETH_1V2. |
| T4 | 🟠 | **Header pins have no function labels.** On J4 (64-pin) and J2 we had to hunt through the schematic to find UART TX/RX (41/47), GND, and which pins are SERCOM/SQI signals. Two solder bridges (56↔58 SQI1_D1/D2, 62↔64 SQI1_CLK/GND) were first mistaken for unused pins. | **Silkscreen every header pin with its function** (e.g. `TX0`, `RX0`, `GND`, `S6_CLK`, `SQI_D1`, `SWDIO`, `SWCLK`, `nRST`), clear pin-1 and odd/even row markers, and a pin-function table on the back silk or in the README. |

## 7. Process lessons (not board fixes)

| # | Lesson |
|---|---|
| X1 | **Never first-power on a supply without a current readout and limit.** The 10/22 attempt on an unregulated supply is the main suspect for U7. |
| X2 | **Continuity beeper lies on capacitor-heavy rails** (beeps while caps charge). Use Ω mode and hold 3–5 s before calling a short. |
| X3 | **Use CC current limit, not OCP, for first power-up.** OCP trips on normal inrush. |
| X4 | **Don't park the board between 2 and 3.5 V.** Chips are half-on there and current is erratic. Step through it, or switch straight to the target voltage. |
| X5 | **Minimize contacts in the bench-power path.** Breadboard + Duponts added ~4 Ω and caused UVLO oscillation. Measure voltage at the board, not the supply display. |
| X6 | **Read the assembler's BOM substitutions before ordering.** Three of the substitutions above (R1, U5, U7) could each have killed or degraded the board. |
| X7 | Check the devicetree against **this** board's schematic, not the dev board it was copied from (D4). |
| X8 | A bring-up kit belongs in the plan from day one: current-limited supply, SWD probe + correct cable, USB-UART, grabbers, ESD mat, fine-tip probes. |

---

### Open items (V1, still to verify)
- [ ] phyprobe UART output (is the app running? PHY address / straps / link)
- [ ] J3 path at 12 V on a good supply: is U7 healthy, or replace it
- [ ] Confirm in the PCB file that `EXT_STAT_LED` (D6) = PB31 (R4 sheets disagree; built PCB has PCB-only changes)
- [ ] Lift L1 (or swap U7) before 5 V / CAN testing
