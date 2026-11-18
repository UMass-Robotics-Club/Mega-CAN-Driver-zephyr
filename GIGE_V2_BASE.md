# MEGA-CAN (GIGE) Board: V1 Reference + V2 Starting Base

One-stop reference for the V2 redesign: what V1 is, how it's wired, what we measured, what broke, and what V2 must change.
Companion files: `V2_LESSONS_LEARNED.md` (full issue list), `ON_BOARD_TESTING.md` (bring-up procedure), `BRINGUP_RUNSHEET.md` (flash + Ethernet commands), *Mega-CAN Board Review 10-20-26*, *Mega-CAN BOM Check 10-20-26*.

> Status at time of writing (2026-11-12): power rails verified; SWD works; phyprobe flashed; **Ethernet link not yet up**, waiting on the UART output (J4-41). Items marked *(unverified)* still need checking on hardware.

---

## 1. What the board is

**Job:** Ethernet ↔ CAN gateway for UMR robots (Rover / Wobble / ShoeMass). A Jetson sends UDP commands over gigabit Ethernet; the board translates them to CAN for Robstride motors and returns motor state.

```
Jetson ──GigE (UDP 5000)──► J9 RJ45 ─► KSZ9031 PHY (U23) ─GMII─► PIC32CZ MCU (U9) ─► 6× TCAN1044 (U17–U22) ─► P1–P6 ─► Robstride motors
                                                                   │
                                                          SWD (J2), UART (J4)
```

| Item | V1 |
|---|---|
| Board / project | `MEGA-CAN-FRFR` (Altium), rigid board |
| MCU | Microchip **PIC32CZ8110CA80208** (Cortex-M7, BGA, 240 MHz from a 24 MHz osc U1 via DPLL0) *(BOM listed 4 spellings; confirm marking)* |
| PHY | Microchip **KSZ9031MNX** (U23), **GMII** to the MCU's GMAC |
| CAN | 6× TI **TCAN1044AV** (CAN FD), connectors P1–P6 |
| Motors | Robstride 02 (classic CAN 2.0B, 1 Mbit/s, 29-bit IDs, factory ID 0x7F), max 3 per bus |
| Network | Board 192.168.10.2/24, Jetson 192.168.10.1, UDP port 5000 |
| Firmware | Zephyr RTOS, custom board `mega_can`, team repo `Mega-CAN-Driver-zephyr` |

---

## 2. Power tree (V1)

```
J3 barrel (center +) ─► D2 (Schottky, reverse protection) ─► C11/C12 ─► U7 buck ─► L1 ─► VCC_P5V0 (5 V rail)
                                                                                    │      (P8 pin 1 = 5 V, pin 2 = GND)
                                                                                    ├─► U3 TPS62A02 ─► VCC_P3V3 (3.3 V) ─┬─ RJ1 ─► VCC_MCU_P3V3 (TP5)
                                                                                    │                                     ├─ RJ2 ─► VCC_ETH_P3V3 (TP6) ─► Q3 ─► VCC_ETH_P1V2 (TP8)
                                                                                    │                                     └─ P7 pin 1
                                                                                    ├─► U2 TPS62A02 ─► VCC_P1V8 ─ RJ3 ─► VCC_MCU_VDDREG_P1V8 (TP7)
                                                                                    └─► 6× TCAN1044 VCC
```

| Rail | Regulator | Set by | Design value | Notes |
|---|---|---|---|---|
| Input | J3 → D2 | — | 6.5–36 V design (**≤ 28 V with the TPS54302 substitute**) | D2 only protects J3, not P8 |
| 5 V | **U7** TPP363080 (BOM substituted **TPS54302**) | R5 22k / R6 3k, VFB 0.6 V | **5.00 V** (4.81–5.19) | **EN (pin 5) floating**, relies on internal pull-up; UVLO 4.2 V rising / 3.8 V falling; OVP 108 % |
| 3.3 V | **U3** TPS62A02 | R1 / R8 100k, VFB 0.6 V | 3.32 V designed (R1 = 453k) / **3.42 V as built (R1 = 470k, "474")** | EN tied to 5 V; PG → `PG_3.3V` (R4 499k to 5 V, TP4) |
| 1.8 V | **U2** TPS62A02 | R2 200k / R7 100k | 1.80 V | EN = `PG_3.3V` (sequenced after 3.3 V); PG → `PG_1.8V` (R3 499k to 5 V, TP3) |
| ETH 1.2 V | **Q3** P-FET, driven by the PHY's LDO controller | PHY internal | ~1.2 V | Only up when the PHY is powered and out of reset |
| MCU AVDD | via FB1 | — | 3.3 V | |

**Reset:** `PG_1.8V` → R25 (0 Ω) → `TARGET_RESETn` → R29 1k → node with R28 10k to VCC_MCU_P3V3, C31 100 nF, SW1 (reset button); also J2 pin 10 via R17. The reset line sits at ~3.3 V when good (R28 overpowers the 499k-to-5 V pull-up).

**LEDs:** power: D4 = EXT input (R66 3k) · D5 = 5 V · D3 = PG_3.3V (via Q2) · D1 = PG_1.8V / reset released (via Q1). MCU status: **D6** (net `EXT_STAT_LED`, R17 1 kΩ to GND, active high; MCU pin TBC). PHY: two green RJ45 LEDs in J9 (anode = VCC_ETH_P3V3, cathode via R53/R54 330 Ω to PHY LED pins; active low; those pins double as PHYAD straps).

---

## 3. Connectors & test points

| Ref | What | Pinout / notes |
|---|---|---|
| **J3** | Main power input, barrel jack (substituted Switchcraft RAPC712X for Kycon KLDX-0202-B) | Center = VCC_EXT (+), sleeve = GND |
| **P8** | 2-pin 2.54 mm | **1 = 5 V rail, 2 = GND**. Used as the bench-power input during bring-up (**no reverse protection; back-feeds U7**, see §7) |
| **P7** | 2-pin 2.54 mm | 1 = 3.3 V rail, 2 = GND |
| **J2** | SWD/JTAG, Samtec **FTSH-110-01-x-DV-007-K** (20-pin Cortex Debug+ETM, 1.27 mm, pin 7 removed), **not populated in V1** | 1 VTREF(3.3 V) · 2 SWDIO · 3 GND · 4 SWCLK · 5 GND · 6 SWO · 8 TDI · 9 GND · 10 nRESET · 11/13 NC · 15/17/19 GND · 12–20 even = trace. Pins 1–10 = standard 10-pin SWD |
| **J4** | 64-pin 1.27 mm header (FTS-132), **not populated in V1** | **41 = UART TX (PC0, SERCOM0)**, **47 = UART RX (PC3)**, 39/40 = GND (also 29/30, 49/50) |
| **J9** | Gigabit magjack **Bel 0826-1G1T-23-F** | LEDs double as PHYAD0/1 straps (330 Ω) |
| **P1–P6** | CAN ports, 3-pin | **1 = CANH, 2 = GND, 3 = CANL**. Termination always fitted (62 + 62 Ω split, 10 µF to GND) |
| **J1** | USB-C | **Do not use**: D+/D− swapped at MCU, R30 shorts VBUS switch |
| TP3 | silk "1V8", actually **PG_1.8V / reset** | ~3.3 V when good |
| TP4 | silk "3V3", actually **PG_3.3V** | ~4.5–5 V when good |
| TP5 / TP6 / TP7 / TP8 | MCU 3.3 V / ETH 3.3 V / MCU 1.8 V / ETH 1.2 V | |
| TP1 | PHY CLK125 output (unused) | |

### CAN naming (three schemes on V1)

| Firmware | MCU TX / RX / STB | Transceiver | Designator | Silkscreen |
|---|---|---|---|---|
| can0 | PC5 / PC4 / PB11 | U17 | P1 | CAN1 |
| can1 | PC7 / PC6 / PB10 | U19 | P3 | CAN2 |
| can2 | PC26 / PC25 / PB6 | U21 | P5 | CAN3 |
| can3 | PD13 / PC29 / PB21 | U18 | P2 | CAN4 |
| can4 | PA31 / PA30 / PA28 | U20 | P4 | CAN5 (spare) |
| can5 | PA21 / PD23 / PA24 | U22 | P6 | CAN6 |

STB: TCAN1044 internal pull-up = standby until firmware drives it low (`can_start()`).

---

## 4. Ethernet details (V1)

| Item | V1 |
|---|---|
| PHY clock | **U5** 25 MHz oscillator → PHY XI (pin 61), XO open *(BOM may have substituted a passive crystal; verify)* |
| PHY reset | RESET_N (U23 pin 56) ← **PE7** via R60 270 Ω; R56 10 k pull-up, C106 100 nF (~1 ms RC; datasheet wants ≥ 10 ms) |
| MDIO / MDC | **PA4 / PA3** → PHY pins 51 / 50; R58 4.7 k MDIO pull-up |
| Straps | **No strap resistors.** MODE[3:0] on RXD3–0, CLK125_EN on RX_DV, PHYAD2 on RX_CLK: firmware sets them with MCU pulls while RESET_N is low (target MODE = 0001 GMII, CLK125_EN = 0, PHYAD2 = 0). PHYAD1/0 via J9 LEDs + 330 Ω only, so undefined. LED_MODE (pin 55) floating |
| Expected PHY address | 3 (PHYAD = 011), **may differ per board**; `phyprobe` scans 0–31 |
| GMII clocks | GTX_CLK 125 MHz from MCU PLL1 on **PD5** via R26 (0 Ω); RX_CLK via R52 (0 Ω); TX_CLK via R67 + **U4** analog switch (SEL = **PA22**, low = gigabit / open) |
| Termination | None (0 Ω on clocks only) |

---

## 5. Firmware & tools

| Item | Where / what |
|---|---|
| App repo | `C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr` (team: Mega-CAN-Driver-zephyr) |
| Zephyr workspace | `C:\zephyr` (SDK 1.0.1), **branch `mega-can`** with `zephyr-can-patch.diff` applied. The repo's own `zephyr/` folder is empty, so build from `C:\zephyr` |
| Board files | `boards/microchip/mega_can/` (`mega_can.dts`, `mega_can-gmac.dtsi`, `mega_can-pinctrl.dtsi`). Based on `pic32cz_ca80_cult` |
| LED | `led0` = PB31 → **D6 (`EXT_STAT_LED`)**, active high. R4 sheets say PB31 = USB1_VBUS_EN, but the built PCB deviates from R4; the teammate saw D6 blink at 1 Hz with this config. Confirm in the PCB file. |
| Ethernet driver | `module/drivers/ethernet/eth_mchp_pic32cz.c` (custom GMAC driver). D-cache off in ethtest |
| Apps | `bringup` (clocks + CAN0↔CAN5 loopback, classic 125k + FD 1M/8M) · `phyprobe` (straps, MDIO scan, link) · `ethtest` (ping, UDP echo port 7, net shell) · `motortest` (one Robstride per bus) · `app` (UDP↔CAN gateway, 50 ms watchdog) |
| Build | `cd C:\zephyr` → `west build -p always -b mega_can <repo>\<app> -d <repo>\<app>\build` |
| Flash | `python flash.py <app>\build\zephyr\zephyr.hex` (pyOCD 0.45.1, target `pic32cz8110ca80208`, `Microchip.PIC32CZ-CA80_DFP.1.7.219.pack`, 2 MHz SWD) |
| Boot quirk | Boot ROM halts if a debugger is attached at power-up → power-cycle with the probe idle/unplugged to run the app |
| Host protocol | `udp_protocol/protocol.py`, `README.md`: arm with an all-OFF packet, send ≥ every 50 ms, seq +1, stop on FAULT/NO_REPLY |

### Bring-up kit (what actually worked)
Bench supply with CC limit (OCP **off** for first power) · Raspberry Pi Debug Probe (CMSIS-DAP; "D" port = SWD, "U" port = UART) · Sumnacon mini SMD grabbers onto J2 / J4 pins · 30 AWG wire · USB-C hub with Realtek gigabit Ethernet ("Ethernet 3") · Cat6 · multimeter · logic analyzer (PulseView + Zadig) · Pinecil + flux + Kapton + wick.

---

## 6. V1 bring-up results (measured)

| Date | Check | Result |
|---|---|---|
| 10-22 | U7 FB: R6 / R5 in-circuit | 2.97 kΩ / 21.21 kΩ ✅ |
| 10-22 | PG pull-ups: TP4 / TP3 to 5 V | ~0.5 MΩ / ~95 kΩ (reset network in parallel) ✅ |
| 10-22 | U7 EN pin bridges | none ✅ |
| 10-22 | First power on unregulated supply (no current readout) | input ≤ ~6 V, audible tick, stopped ⚠️ |
| 10-27 | J3 at 12 V | **5 V rail collapsed, LEDs off, 0.4 A draw** ❌ (root cause open; U7 suspect) |
| 10-27 | R1 marking | **"474" = 470 kΩ** (designed 453 kΩ) → 3.3 V rail ≈ 3.42 V |
| 10-29 | U7 SW→VIN diode test | OL reverse, not shorted ✅ |
| 11-10 | P8 → GND Ω | climbs to ~11 MΩ (no short) ✅; U7 FB → GND now ~2.0 kΩ (was 2.97 kΩ) ⚠️ |
| 11-10 | Ramp via P8, 0.2 A CC | 1 V: 0 A · 2.7 V: 13 mA settled · 3.5 V: 58 mA · 4.0 V: 53 mA · 4.5 V: 58–68 mA ✅ |
| 11-10 | Rails at ~4 V+ | 3.3 V ≈ 3.4 V, 1.8 V ≈ 1.8 V, ETH 1.2 V ≈ 1.2 V ✅ |
| 11-10 | C11 (U7 input) with P8 = 4.49 V | **4.0 V → U7 back-fed** ⚠️ At P8 5 V the board drew ~0.345 A (U7 waking) |
| 11-10 | Bench wiring (breadboard + Dupont) | ~4 Ω, caused UVLO oscillation; fixed with direct jumpers |
| 11-12 | P8 = 4.4 V, idle | 58–65 mA ✅ |
| 11-12 | SWD (`pyocd commander`) | Cortex-M7 answered ✅ |
| 11-12 | Flash phyprobe | OK ✅ |
| 11-12 | After power-cycle | 29 mA, TP8 1.2 V, **Ethernet 3: Disconnected**, RJ45 LEDs dark; UART not yet connected ⏳ |

**Safe bench-power recipe for V1:** P8 at **4.4 V** (≤ 4.5 V to keep U7 asleep), 0.50 A CC limit, OCP off, step 3.0 → 3.5 → 4.0 → 4.4 V with ~10 s holds, measure at the board. Lift L1 (or replace U7) before running at 5 V / CAN tests.

---

## 7. V2 requirements (from V1 lessons)

Full detail and rationale: `V2_LESSONS_LEARNED.md`. Priority order:

### Must fix
1. **Power input architecture.** V1's bench-power-at-the-rail back-feeds U7. V2 direction discussed: **5 V-only input** (drop the onboard high-voltage buck). If a buck stays: isolate its output with a 0 Ω/solder jumper or ideal diode, and **tie EN properly**.
2. **Reverse-polarity protection on every power input**, keyed/locking power connector (screw terminal), not a 2.54 mm header.
3. **Populated, standard debug:** 10-pin 2×5 1.27 mm SWD (or **Tag-Connect TC2030**), with nRESET wired and used by `flash.py`.
4. **Easy console:** dedicated 3-pin UART header (TX/RX/GND, labeled) **or onboard USB-UART** (e.g. CP2102N).
5. **Status at a glance (user requirement).** Labeled LEDs so board state is readable by eye, with probing only to dig deeper: power-good per rail + nRESET released; 2+ MCU LEDs (heartbeat + boot-stage/error code, blinked from the internal oscillator *before* clock init); PHY link/activity on properly strapped LED pins; CAN activity. Silk-label each LED. Devicetree must match.
6. **KSZ9031 strap resistors** on every strap pin (MODE, CLK125_EN, PHYAD0–2, LED_MODE); fixed PHY address; working RJ45 link LEDs.
7. **PHY reset RC ≥ 10 ms**, or MCU-controlled reset with a safe default pull.
8. **BOM lock:** no assembler substitutions on feedback resistors (R1!), oscillators (U5), regulators (U7), Q3, MCU. Review the match report line by line.
9. **USB fixed** (D+/D− swap, DNP R30) if USB stays. Candidate uses: console, DFU, USB-CAN (gs_usb) *(under consideration)*.

### Should fix
10. PG pull-ups to 3.3 V; clean PG → reset path.
11. GMII series termination 22–33 Ω (clocks + data); U4 SEL default pull.
12. CAN split caps → 4.7 nF ≥ 50 V; per-port termination jumper.
13. One naming scheme for CAN ports (silk = schematic = firmware).
14. GND test loops + labeled rail test points (VIN, 5V, 3V3, 1V8, ETH_1V2, nRESET); silkscreen labeled by net.
14a. **Silkscreen a function label on every header pin** (UART TX/RX, SWDIO/SWCLK/nRST, SERCOMx/SQI signals, GND), plus pin-1 and row markers, so nobody has to reverse-look-up the schematic during bring-up.
15. U7/buck input caps tight to the pins; input TVS at the power jack.
16. Reduce 5 V rail bulk / add slew-controlled load switch so start-up current is sane.

### Process
17. Compile + ERC + annotate before release (V1 had 27 duplicate refdes).
18. Check firmware devicetree against **this** schematic, not the dev board.
19. Bring-up kit and current-limited supply ready **before** boards arrive.

---

## 8. Open questions to settle before V2 schematic

- [ ] Root cause of the 10-27 J3 failure (U7 damaged? test J3 path on a good supply, or swap U7)
- [ ] Does the PHY link once phyprobe output is visible? (straps, address, 25 MHz at U5)
- [ ] Gigabit stable without series termination? (ethtest: 1000 × 1472-byte pings, 0 CRC errors)
- [ ] CAN FD 8 Mbit/s data phase OK with V1 split caps? (bringup app)
- [x] J4 solder bridges 56↔58 (SQI1_D1/D2) and 62↔64 (SQI1_CLK/GND) found and cleared 2026-11-12. SERCOM6/SQI1 are not enabled in firmware.
- [ ] V2 input voltage: 5 V only, or keep wide input? (what will the robot's power board provide?)
- [ ] Keep 6 CAN channels? Keep the PIC32CZ, or move to a part with simpler debug/USB?
- [ ] Gigabit needed, or is 100 Mbit enough for the motor traffic? (simpler PHY/routing if 100 Mbit)
