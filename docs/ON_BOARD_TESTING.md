# ON BOARD TESTING

# BOARD BRING-UP + ON-BOARD TEST PLAN: MEGA-CAN (PIC32CZ CA80)

Goal: take the freshly assembled board from "nothing powered" to "Jetson talks UDP to 4 Robstride motors".
Do the steps **in order**. Each step only starts when the one before it passes. Write the numbers down as you go (results log at the bottom).

> Status (updated 2026-10-27): pre-power multimeter checks passed on 2026-10-22 (see results log). First power-up was attempted on an unregulated supply that showed no current and was stopped (input never above about 6 V). **Nothing has run firmware on the real board yet.**
> Companion docs: `STATUS.md` (firmware status), `udp_protocol/README.md` (packet format), `module/README.md` (Ethernet driver).
> Merged in on 2026-10-27 from the UMR vault: *Mega-CAN Board Review 10-20-26*, *Mega-CAN BOM Check 10-20-26*, the firmware sources (`phyprobe/`, `ethtest/`, `bringup/`, `motortest/`, `mega_can-gmac.dtsi`, `mega_can.dts`), the KSZ9031MNX datasheet (DS00002096E) and the Robstride 02 manual.

---

## 0. Before you power anything

### 0.0 BOM substitutions to check FIRST (from the 2026-10-20 BOM check)

JLC auto-matched some parts. Three of them affect the rails, the PHY or programming. **Check these before any power:**

| # | Part | Problem | Check | Blocks |
| --- | --- | --- | --- | --- |
| A | **R1** (3.3 V buck top feedback, designed 453 k) | BOM shows `0603WAF9533T5E` = **953 k**. That sets U3 to 6.3 V, so the "3.3 V" rail sits near **5 V** and feeds the MCU, PHY, CAN VIO and oscillators. | Read R1's marking with a magnifier: **`66D` = 453 k (good)**, **`95D` = 953 k (bad, replace with 453 k)**. In-circuit: R1 sits from `VCC_P3V3` to U3 FB (pin 6). | **Everything.** Do this before any further power. |
| B | **U5** (PHY 25 MHz clock, designed DSC1001DI5-025 oscillator, 2.5 x 2.0 mm) | BOM shows `X322525MMB4SI` = likely a **passive crystal, 3.2 x 2.5 mm**. A crystal has no output driver, so the PHY gets no clock. | Look at U5's size and marking. 2.5 x 2.0 oscillator = good. 3.2 x 2.5 crystal = replace with any 25 MHz, ±50 ppm, 3.3 V CMOS oscillator, 2520, pin 1 = enable. | PHY / Ethernet |
| C | **U7** (5 V buck, designed TPP363080, 36 V) | BOM shows `TPS54302DDCT` (TI), **28 V max**. Same pinout, about 0.6 V reference, so 5 V output is unchanged. | Read U7's marking. If it's the TPS54302, **J3 input must stay ≤ 28 V**. It can't share the 48 V motor pack. | Power input range |
| D | **Q3** (PHY 1.2 V pass FET) | Three different part numbers in the BOM | Must be **P-channel**, SOT-23, **1 = G, 2 = S, 3 = D**. Check the fitted part's datasheet. Wrong pinout = no 1.2 V (TP8 = 0) or 3.3 V on the PHY core. | PHY |
| E | **J2** (debug header) | Substitute has **pin 7 fitted**. Keyed 20-pin cables block pin 7. | If your SWD cable is keyed, pull pin 7 out with fine pliers (it's unconnected), or use an unkeyed cable / flying leads. | Programming |
| F | **U9** (MCU) | Four different part-number spellings (CA80 / CA90 / CA91, 4010 / 8110) | Read the chip marking. `flash.py` targets `pic32cz8110ca80208` with the **CA80** DFP. If the chip is a CA90/CA91, get the matching DFP and set `TARGET`/`PACK` before flashing. | Programming |
| G | **J3** (power jack) | Substitute: Switchcraft `RAPC712X` instead of Kycon KLDX-0202-B | Check the center-pin size against your barrel pigtail (2.0 / 2.1 / 2.5 mm) and that it sits flat in the footprint. | Power input |

> If R1 turns out to be 953 k: the 2026-10-22 attempt (input ≤ about 6 V) could briefly have put close to 5 V on the 3.3 V rail. After replacing R1, re-run the section 1 resistance checks and compare with the results log before powering again.

### 0.1 Known schematic/PCB items (2026-10-20 netlist audit + board review)

| # | Item | Severity | What to do |
| --- | --- | --- | --- |
| 1 | **`U7` pin 5 (EN) has no connection.** U7 makes the **5 V rail** (`VCC_P5V0`) via L1; the 3.3 V and 1.8 V bucks (U2, U3) and all six CAN transceivers sit behind it. | **Resolved 2026-10-22** | Datasheet: EN = "Enable input. Active high. Internal weak pull-up" (I_EN about 1 uA low / 4.3 uA high, rising threshold 1.35 V). Floating EN enables the buck; it starts at UVLO (4.2 V rising / 3.8 V falling). The TPS54302 substitute also floats enabled. Pin 5 checked: not shorted to GND, pin 4 or pin 6. Still confirm repeatable start over many power cycles, keep the area flux-free, and tie EN to VIN (or a divider) in the next spin. |
| 2 | **USB is not usable.** D+/D- are swapped at the MCU on both ports, and **R30 (0 Ω) shorts across the U6 power switch**, so VBUS is always on and a plugged-in laptop fights the board's 5 V. | High for USB, not on the Jetson path | **Never plug USB-C into this board.** Remove R30 on both channels if anyone might. Next rev: fix the swap, DNP R30. |
| 3 | **PHY straps have no resistors.** MODE[3:0], CLK125_EN, PHYAD2 and LED_MODE float; PHYAD1/0 come only through the RJ45 LEDs + 330 Ω (no 10 k), which leaves them around 1.5-1.8 V, undefined. | Handled in firmware | `phyprobe` and the driver set MODE/CLK125_EN/PHYAD2 with MCU pulls while RESET_N is low, and `phyprobe` scans all 32 addresses. **The PHY address may differ board to board.** LED_MODE (pin 55) is not set, so the RJ45 LEDs may behave oddly: trust the UART output, not the LEDs. |
| 4 | `U4` pin 3 (B0) is open. | OK, by design | U4 isolates the PHY `TX_CLK` from the `GTXCLK` net. Select low = open = gigabit. Select high (`PA22` = `ETH_TX_CLK_EN`) connects PHY `TX_CLK` to `PD5` for 10/100. The select pin has no pull resistor, so it is undefined until firmware drives `PA22`. |
| 5 | GMII has **no series termination** (only 0 Ω on the clocks: R26 GTX_CLK, R52 RX_CLK, R67 TX_CLK). | Watch at 1000 | If you see CRC errors at gigabit, the first cheap experiment is swapping R26/R52 for 22-33 Ω (see 3.3). |
| 6 | PHY power-on reset RC is about 1 ms (R56 10 k x C106 100 nF); datasheet wants ≥ 10 ms. | Handled in firmware | Firmware holds RESET_N low 20 ms before relying on the PHY. The PHY's very first self-reset latches junk straps; the firmware reset is the one that counts. |
| 7 | `U23` pin 60 (XO) open; pins 6 and 62 NC. | OK | XO is left open when an oscillator drives XI (3.3 V CMOS into XI is allowed). Only true if U5 really is an oscillator (0.0 B). |
| 8 | CAN split-termination caps (C58, C59, C64, C65, C70, C71) are **10 µF / 10 V**; termination (62 + 62 Ω) is **always fitted** on every port. | Know it for testing | Each port reads about **124 Ω** CANH-CANL by itself. Next rev: 4.7 nF ≥ 50 V caps and a termination jumper. |
| 9 | CAN STB pins have only the MCU on them. | OK | TCAN1044 powers up in **standby** (internal pull-up) until firmware drives STB low (Zephyr does this on `can_start()`). If no CAN traffic: check STB, not the bus. |
| 10 | 45 `U9` GPIO/ADC/PTC pins unconnected; USB-C SBU1/SBU2 (J1) open; `J2` pins 11 and 13 open. | OK | Unused I/O, USB-C SBU, and debug-header pins that SWD does not use. |

### 0.2 Tools, parts and hookups

- Bench supply with **current limit and current readout** (start 100 mA). A supply without a current readout is not OK for first power.
- Multimeter. Scope (≥ 100 MHz) if you can borrow one. Logic analyzer if you have one.
- **SWD probe on `J2`** (20-pin 1.27 mm Cortex Debug; GND on 3, 5, 9, 15, 17, 19; nRESET on 10). Flash with `flash.py` (pyOCD + the DFP pack in the repo root).
- **USB-UART (3.3 V logic) on SERCOM0, on J4 (1.27 mm, 64-pin):**
  - board TX = **J4-41 (PC0)** -> adapter RX
  - board RX = **J4-47 (PC3)** <- adapter TX (not J4-45, which is PC2)
  - GND = **J4-39 or J4-40**
  - 115200 8N1. A Raspberry Pi Debug Probe does SWD and this UART in one device.
- Ethernet: Cat5e/Cat6 cable straight to the laptop/Jetson. A USB adapter must say **Gigabit / 10/100/1000**.
- CAN: a jumper cable for the loopback (3.1), one Robstride per bus (factory ID `0x7F`, **shafts free**), a separate motor supply (Robstride 02: 48 V rated, 24-60 V), and a **120 Ω terminator for the motor end** of each bus (the board end is already terminated). Optional but very useful: a USB-CAN adapter (candleLight/gs_usb).
- GND for probing: **P8 pin 2** (P8 pin 1 = 5 V), **P7 pin 2** (P7 pin 1 = 3.3 V), or pin 2 of any CAN connector.

### 0.3 CAN naming: three schemes, one table

Connector pins on every port: **1 = CANH, 2 = GND, 3 = CANL** (silk "H | CANn | L"). No power pin. **Silkscreen CANn = firmware can(n-1).**

| Firmware | MCU TX / RX / STB | Transceiver | Designator | **Silkscreen** | Position (top view) |
| --- | --- | --- | --- | --- | --- |
| can0 | PC5 / PC4 / PB11 | U17 | P1 | **CAN1** | right end |
| can1 | PC7 / PC6 / PB10 | U19 | P3 | **CAN2** | |
| can2 | PC26 / PC25 / PB6 | U21 | P5 | **CAN3** | |
| can3 | PD13 / PC29 / PB21 | U18 | P2 | **CAN4** | |
| can4 | PA31 / PA30 / PA28 | U20 | P4 | **CAN5** | (spare, untested by any app) |
| can5 | PA21 / PD23 / PA24 | U22 | P6 | **CAN6** | left end |

---

## 1. Power-off checks (board unplugged)

Multimeter in continuity/resistance mode. Each rail to GND should read **not a short** (more than about 100 ohm and rising as caps charge).

- [ ] `VCC_EXT` (J3 center) to GND
- [ ] `VCC_P5V0` (P8 pin 1) to GND
- [ ] `VCC_P3V3` (P7 pin 1) to GND
- [ ] `VCC_P1V8` to GND
- [ ] `VCC_MCU_P3V3` (TP5) and `VCC_MCU_VDDREG_P1V8` (TP7) to GND
- [ ] `VCC_ETH_P3V3` (TP6) and `VCC_ETH_P1V2` (TP8) to GND
- [ ] No short between neighbouring rails
- [ ] CANH to CANL on each of P1-P6: about **124 Ω** (built-in split termination)
- [ ] RJ45 (J9): chassis/shield pins not shorted to GND where the design expects isolation
- [ ] PHY - CHECK GTX and GCLK (R26 GTX_CLK, R52 RX_CLK, R67 TX_CLK fitted; no bridges on U4)

## 2. First power-up (current limited)

Input at `J3` (center +). Start at 0 V, limit 100 mA, ramp slowly. Use 12 V for first light; **stay ≤ 28 V if U7 is the TPS54302** (0.0 C). Black probe on P8 pin 2.

Ramp: D4 (EXT) lights first; around 4.5 V on the supply the current steps up and D5 (5 V, unlabelled) lights; then D3 (3V3 PG), then D1 ("1V8", really reset released). Stop on a steady current climb or if the supply hits its limit.

Measure at 12 V, in this order. Stop at the first wrong one.

| Rail / signal | Where | Expect |
| --- | --- | --- |
| Input after D2 | C11/C12 + side | VCC_EXT minus about 0.3-0.5 V |
| 5 V | P8 pin 1 | 4.8-5.2 V, **stable** (stop above 5.3 V) |
| 3.3 V | P7 pin 1, TP5 (MCU), TP6 (ETH) | 3.25-3.35 V. **About 5 V here = R1 is wrong (0.0 A): cut power.** |
| 1.8 V | TP7 (MCU VDDREG) | 1.75-1.85 V |
| `PG_3.3V` | TP4 (silk "3V3", but it's PG) | about 4.5-5 V when good (pulled to 5 V through 499 k) |
| `PG_1.8V` / reset | TP3 (silk "1V8", but it's PG + reset) | about 3.3 V when good |
| ETH 1.2 V | TP8 | about 1.2 V **only once the PHY is out of reset and 3.3 V is present**. 0 V before firmware is normal. |
| 24 MHz | U1 output | 24 MHz clean square (scope) |
| 25 MHz | U5 output / PHY XI (pin 61) | 25 MHz clean square (scope). Flat = U5 is a crystal (0.0 B). |
| Current draw | supply display | tens to low hundreds of mA at 12 V, not climbing. Write it down as the baseline. |

- [ ] Nothing gets warm (touch at 30 s and 2 min: U2, U3, U7, Q3, U23, U9).
- [ ] 20 off/on cycles + 5 unplug/replug at J3: all LEDs come back every time.

MCU 3.3 V and 1.8 V come through net ties RJ1 / RJ3 (ETH 3.3 V through RJ2); FB1 feeds only AVDD.

## 3. Software bring-up (the same order as `STATUS.md`)

Build the toolchain once (see `README.md`: venv, west, `git apply ../zephyr-can-patch.diff`). Build any app with:
```
python -m west build -p always -b mega_can <app> -d <app>/build
```

**Boot rule:** flash with the probe attached, then **power-cycle with the probe not halting the core**. The boot ROM halts at a BKPT when a debugger is attached, so "run" means power-cycle (or pulse nRESET from the probe).

**Before the first flash:** 0.0 E (J2 pin 7) and 0.0 F (MCU marking vs `flash.py` TARGET/PACK) are done.

### 3.1 `bringup/`: MCU alive + CAN0 <-> CAN5

**Hookup:** jumper silk **CAN1 (P1) <-> CAN6 (P6)**: pin 1 to pin 1 (CANH), pin 3 to pin 3 (CANL), pin 2 to pin 2 (GND). Keep it short. Unpowered, CANH-CANL across the jumper should read about **62 Ω** (both ports' 124 Ω in parallel).

```
python -m west build -p always -b mega_can bringup -d bringup/build
.venv/bin/python flash.py bringup/build/zephyr/zephyr.hex     # then power-cycle
```

What the UART prints, in order, and what it means:

| Line | Expect | If not |
| --- | --- | --- |
| `*** mega_can CAN FD bridge test ...` | appears; LED (PB31) toggles on passes | Silent: confirm the power-cycle, TX = J4-41, the 24 MHz oscillator, then `TARGET_RESETn` (J2-10, TP3 about 3.3 V) |
| `phy: STB=0 drive=can0: TXD=1 -> rx0=1 rx5=1 \| TXD=0 (pad=0) -> rx0=0 rx5=0` | Normal mode: driving can0 low shows on **both** receivers (own echo + across the jumper). Same for `drive=can5`. | rx0 follows but rx5 doesn't: jumper/connector/CANH-CANL swap. Nothing follows: transceiver power (5 V at TCAN VCC pin 3, 3.3 V at VIO pin 5) or STB stuck high. |
| `phy: STB=1 ...` | In standby the transmitters are off, so the low drive should **not** appear on the bus | Bus still follows: STB isn't reaching the transceiver |
| `phy-rev: ...` | No response (pins don't follow) | Responds = TXD/RXD swapped at a transceiver |
| `phy-stb: drive=0 -> ... pad=0 ... pad=0` / `drive=1 -> pad=1 pad=1` | Pads follow the drive | Something overpowers the STB pin |
| `selftest can0 (internal loopback, FD 1M/8M): PASS` (and can5) | PASS | FAIL here = controller/clock/message RAM, **not** the board's bus. Check the CAN core clock line. |
| `CAN: core clock reported 80000000 Hz` | 80 MHz | Different = clock tree; FD timing will be off |
| `CAN: classic 125k can0->can5: PASS` | PASS | FAIL at 125 k = structural (wiring, transceiver, STB, termination), not timing |
| `CAN: both controllers started (FD mode)` then `CAN: pass=N fail=0 ... burst: x.xxx Mbit/s payload, 0 lost` | `fail` stays 0, `lost` 0, state `error-active` with tx_err/rx_err 0 | 125 k passes but FD fails = timing margin at 8 Mbit/s data phase (long jumper, the 10 µF split caps). Try a shorter jumper first. |

- [ ] LED blinks, UART prints.
- [ ] Both internal self-tests PASS.
- [ ] Classic 125 k PASS.
- [ ] FD 1M/8M: fail = 0 for at least 5 minutes; note the burst Mbit/s.

### 3.2 `phyprobe/`: is the Ethernet PHY alive?

Tests the PHY, its power, its 25 MHz clock and the MDIO wiring **without the MAC driver**. MDIO is bit-banged on PA3 (MDC) / PA4 (MDIO).

**Before flashing:** 0.0 B (U5 is an oscillator) and 0.0 D (Q3 pinout) are done. **Hookup:** UART on J4, Ethernet cable from J9 to the laptop/Jetson (a link partner is needed to see link speed; the laptop's IP config doesn't matter for this step).

```
python -m west build -p always -b mega_can phyprobe -d phyprobe/build
.venv/bin/python flash.py phyprobe/build/zephyr/zephyr.hex    # power-cycle, UART open, cable plugged in
```

What it does: opens U4 (SEL/PA22 low) -> holds RESET_N (PE7) low 20 ms while setting MODE[3:0] = 0001, CLK125_EN = 0, PHYAD2 = 0 with MCU pulls -> releases reset (straps latch) -> scans MDIO addresses 0-31 for PHYID 0x0022 / 0x162x -> dumps registers -> reports link changes once a second.

| You see | Means | If it's not what you want |
| --- | --- | --- |
| `PHY straps while in reset: MODE0=1 MODE1=0 ...` with **no** WARNING lines | strap lines are free to be pulled | |
| `WARNING: MODEx reads ...` | a strap line is loaded or shorted | the RXD0-3 lines (U23 pins 44, 43, 41, 39), RX_DV (45), RX_CLK (48) |
| `PASS: KSZ9031 answers at MDIO address 3` + `= expected` | PHY alive, straps took | go on |
| `PASS` at another address | PHY alive; the probe names the bit that didn't take | Set `reg = <N>` on `ethernet-phy@3` in `mega_can-gmac.dtsi` **for this board**. Address 2 or 1 or 0 = an LED strap (PHYAD1/0) read low, which is expected to vary (0.1 #3). Address ≥ 4 = PHYAD2 didn't take (check R52 / PD12). |
| all `0xFFFF` | nobody answered | `VCC_ETH_P3V3` (TP6), **TP8 1.2 V (Q3)**, **25 MHz at PHY XI pin 61 (U5)**, `RESET_N` high at U23 pin 56 (PE7 -> R60 270 Ω, R56 10 k pull-up, C106), MDC/MDIO continuity PA3/PA4 -> PHY pins 50/51, MDIO pull-up R58 4.7 k |
| all `0x0000` | MDIO stuck low | short on MDIO, R58 missing, or PHY held in reset |
| `answers, but no KSZ9031 ID` | noisy MDIO or wrong part | scope MDC/MDIO, check U23 marking |
| `link UP: 1000BASE-T full duplex` | cable, PHY and far end do gigabit | go to 3.3 |
| `link UP: 100BASE-TX` with a gigabit partner | PHY dropped to 100 | Check the cable is Cat5e+, the laptop adapter is gigabit, and **GBCR** in the register dump advertises 1000 (bits 9/8 set) |
| `link DOWN` forever with cable in | no link | Magnetics/J9 pairs, AVDDH/AVDDL rails, ISET resistor (12.1 k), try another cable/partner |

Also check with the PHY out of reset:
- [ ] TP8 about 1.2 V now (it should appear once the PHY is running).
- [ ] INT_N reported `idle`.
- [ ] Unplug/replug the cable: `link DOWN` / `link UP` lines follow.
- [ ] Note the address, silicon rev, link speed and master/slave.

### 3.3 `ethtest/`: ping, UDP echo and the gigabit check (only if 3.2 passes)

Brings up the real MAC + PIC32CZ driver at **192.168.10.2/24**: ping, UDP echo on port 7, net shell on the UART. GMII at 1000 (125 MHz GTX_CLK from PLL1 on PD5, U4 open); MII at 10/100 (U4 SEL high, PHY TX_CLK into PD5). D-cache is off in this build on purpose.

**Before building:** if phyprobe found an address other than 3, change `reg` in `mega_can-gmac.dtsi` first.

**Host side (laptop/Jetson port = 192.168.10.1/24, no gateway):**
- Linux (EndeavourOS/Jetson):
  ```
  ip link                                   # find the interface, e.g. enp0s20f0u2
  sudo ip addr add 192.168.10.1/24 dev <if>
  sudo ip link set <if> up
  ethtool <if>                              # Speed: 1000Mb/s, Duplex: Full, Link detected: yes
  ```
- Windows: Settings > Network > Ethernet > IP assignment > Manual, IPv4 192.168.10.1, mask 255.255.255.0, no gateway. Allow ICMP through the firewall if ping fails one-way.

```
python -m west build -p always -b mega_can ethtest -d ethtest/build
.venv/bin/python flash.py ethtest/build/zephyr/zephyr.hex     # power-cycle
```

Run in this order:

| # | Command | Expect |
| --- | --- | --- |
| 1 | board UART: watch boot | `link up: 1000 Mbit/s ...` from the driver |
| 2 | board UART: `net iface` | link up, 1000, address 192.168.10.2 |
| 3 | host: `ping -c 20 192.168.10.2` | 20/20 replies, sub-millisecond |
| 4 | host: `echo hello \| nc -u -w1 192.168.10.2 7` | `hello` comes back |
| 5 | host: `ping -c 1000 -s 1472 -i 0.01 192.168.10.2` (Windows: `ping -n 1000 -l 1472 192.168.10.2`) | 0 % loss with **full-size frames**: the real gigabit stress test (small pings can hide timing problems) |
| 6 | board UART: `net stats` | **CRC and alignment errors = 0**, RX/TX counts rising |
| 7 | board UART: `net ping 192.168.10.1` | replies (board -> host path) |

Gigabit troubleshooting (the decision tree):
1. **Link up, no ping / CRC errors at 1000:** force 100 on the host: `sudo ethtool -s <if> speed 100 duplex full autoneg off` (Windows: adapter Properties > Speed & Duplex > 100 Mbps Full).
   - **100 works, 1000 doesn't** -> gigabit clock/data path: 125 MHz GTX_CLK on PD5 (scope at R26), RX_CLK at R52, U4 open (SEL/PA22 low). First cheap fix: **R26 and R52 from 0 Ω to 22-33 Ω** (0.1 #5). Then the PHY's pad-skew registers.
   - **100 also fails** -> driver or TX_CLK mux: PA22/U4 select (should go high at 100), R67, PD5 direction.
2. **Ping one-way only:** host firewall (Windows), or `net stats` shows RX but no TX.
3. Undo the forced speed afterwards: `sudo ethtool -s <if> autoneg on`.

- [ ] Ping 1000/1000 with 1472-byte frames, 0 % loss.
- [ ] UDP echo works.
- [ ] `net stats`: 0 CRC / alignment errors after the stress test.
- [ ] (if 1000 had trouble) result at forced 100.

### 3.4 CAN ports without motors (optional but recommended)

`bringup` only exercises can0 and can5. To check **can1-can3** before motors are involved, run `motortest` with a USB-CAN adapter (candleLight/gs_usb, **1 Mbit/s classic**, its own 120 Ω on) on each port in turn:
```
sudo ip link set can0 type can bitrate 1000000 && sudo ip link set can0 up
candump can0
```
`motortest` sends a type-0 "get ID" frame (29-bit ID) on each bus. Seeing it in `candump` on silk CAN1-CAN4 proves that port's controller, transceiver and connector. The adapter ACKs, so the board reports `no motor answered` with low error counts instead of error-passive. can4 (silk CAN5) isn't used by any app.

### 3.5 `motortest/`: one motor per bus

**Hookup and safety:**
- **Remove the CAN1 <-> CAN6 loopback jumper** if a motor goes on silk CAN1.
- One Robstride per bus on silk **CAN1-CAN4** (can0-can3), factory ID `0x7F`, **shafts free**.
- **Motor power comes from its own supply** (Robstride 02: 48 V rated, 24-60 V). **Never feed the board's J3 from the motor supply** (J3 ≤ 28 V with the TPS54302, ≤ 36 V with the TPP363080).
- Tie **motor supply GND to the board's CAN GND (pin 2)** so CAN has a common reference.
- Fit a **120 Ω at the motor end** of each bus. Unpowered, each bus reads about **60 Ω** CANH-CANL (board 124 Ω || motor-end 120 Ω).
- Classic CAN 2.0B, 1 Mbit/s, 29-bit IDs. Max **3 motors per CAN channel** (ShoeMass rule).
- The SWD probe and UART tie the laptop to board GND. During motor tests run the laptop on battery, or use a USB isolator. Ethernet is already isolated by the magjack.

```
python -m west build -p always -b mega_can motortest -d motortest/build
.venv/bin/python flash.py motortest/build/zephyr/zephyr.hex   # power-cycle
```

Per bus (can0 -> can3) it prints:

| Line | Expect | If not |
| --- | --- | --- |
| `motor 0x7f answered, unique ID ...` | one motor per connected bus | `no motor answered ... (bus state, tx_err, rx_err)`: motor power, CANH/CANL swapped, 120 Ω at the motor end, common GND, motor ID not 0x7F, STB |
| `CAN_TIMEOUT = ... (100 ms)` | 100 ms | `<- NOT what we wrote` / `no reply`: parameter write path |
| `enabled:` + feedback line | mode RUN, faults 0x00, sensible temp | faults decoded by name (undervoltage = motor supply too low) |
| `damping mode 3 s` | turn the shaft by hand: **it resists** | |
| `N/300 commands without feedback` | 0 (a few at most) | many = bus errors/termination/timing |
| `stopped:` | feedback after stop | |

- [ ] Motor answers on each of can0-can3 (note which silk port each motor is on).
- [ ] CAN_TIMEOUT reads back 100 ms.
- [ ] Damping works, faults decoded by name and none present.

### 3.6 `app/`: the real gateway

```
python -m west build -p always -b mega_can app -d app/build
.venv/bin/python flash.py app/build/zephyr/zephyr.hex         # power-cycle
cd udp_protocol && python3 example_client.py --seconds 10     # defaults to 192.168.10.2
```
**The motors will move** (example client: slow sine, kp 20 / kd 0.5). Shafts free, or lower the gains first. The LED blinks slowly while disarmed, fast while armed.
- [ ] Client arms (all-off packet), then swings every joint in a slow sine.
- [ ] State packets come back, matched by `last_cmd_seq`.
- [ ] **Kill the client: every motor stops within about 50 ms** (UDP watchdog), and the motors' own 100 ms CAN_TIMEOUT backs it up.

## 4. Jetson hookup (after 3.6 passes)

| | Value |
| --- | --- |
| Board | `192.168.10.2`, UDP port `5000` |
| Jetson | `192.168.10.1`, netmask `255.255.255.0` |
| Cable | direct Ethernet, Jetson to board (ShoeMass desktop: through the isolator) |

Use `udp_protocol/protocol.py` for packing. Rules: arm with one all-OFF packet; send at least every 50 ms or all motors stop; sequence number +1 each packet; stop on FAULT or NO_REPLY; all-OFF on exit. Full list in `udp_protocol/README.md`.

---

## Results log (fill in)

### Pre-power checks (2026-10-22, board unpowered, multimeter)

| Check | Expect | Measured | Result | Notes |
| --- | --- | --- | --- | --- |
| Capacitor / rail continuity (shorts) | no shorts | OK | PASS | |
| U7 FB to GND (R6, 3k) | about 3k | 2.97k | PASS | In-circuit, parallel paths read slightly low |
| U7 FB to 5 V (R5, 22k) | about 22k | 21.21k | PASS | Not swapped |
| 5 V setpoint (math) | 5.0 V | 0.6 x (1 + 22/3) = 5.00 V | PASS | VFB = 588/600/612 mV (TPP36308 datasheet p.7). Worst case 4.81-5.19 V. OVP at 108% (about 5.4 V). "VFB = 1 V" in the datasheet is only the IQ test condition |
| 3.3 V / 1.8 V setpoints (math) | | 3.32 V (453k/100k) / 1.80 V (200k/100k) | PASS **if R1 = 453 k** | TPS62A02, 0.6 V ref. See 0.0 A |
| TP4 (`PG_3.3V`) to 5 V (R4, 499k) | about 499k | about 0.5 M | PASS | |
| TP3 (`PG_1.8V`) to 5 V (R3, 499k) | about 499k or lower | spikes to about 114k, settles at about 95k | PASS (explained) | `PG_1.8V` = `TARGET_RESETn` via R25 (0 Ω), then R29 1k + R28 10k to `VCC_MCU_P3V3`, C31 100nF, SW1. Meter reads R3 in parallel with that path through the unpowered 3.3 V side. The spike-then-settle is C31 and rail caps charging plus IC junctions starting to conduct as the meter's test voltage builds. Optional confirm: TP3 to TP5 about 11k |
| U7 pin 5 (EN) to GND | not shorted | not shorted | PASS | |
| U7 pin 5 to pin 4 / pin 6 | not shorted | not shorted | PASS | |

The 10k pull-up to 3.3 V overpowers the 499k pull-up to 5 V, so the reset line only reaches about 3.3 V. Expect TP3 at about 3.3 V when powered.

**2026-10-22 power attempt:** unregulated supply with no current readout; voltage jumped, input stayed below about 6 V. Only D4 lit near 2 V; a short audible tick (most likely U7 cycling around its 4.2 V UVLO). Stopped. Re-check section 1 before the next attempt.

### BOM substitution checks (0.0)

| Check | Result | Notes |
| --- | --- | --- |
| R1 marking (`66D` good / `95D` bad) | | |
| U5 size / marking (oscillator 2520?) | | |
| U7 marking (TPP363080 or TPS54302) | | |
| Q3 marking / pinout (P-ch, G-S-D) | | |
| J2 pin 7 (removed if keyed cable) | | |
| U9 marking (CA80/90/91, 4010/8110) | | |

### Power-on, firmware and link

| Date | Step | Result | Numbers / notes |
| --- | --- | --- | --- |
| | 5 V rail stable? (item 1) | | |
| | 3.3 V / 1.8 V / TP8 1.2 V | | |
| | Supply current at idle | | |
| | bringup: self-tests / 125 k / FD fail count / burst Mbit/s | | |
| | PHY address / silicon rev / link speed | | |
| | Ping time, loss (1472-byte, 1000 pings) | | |
| | `net stats` CRC errors | | |
| | Forced-100 result (if needed) | | |
| | can1-can3 seen on USB-CAN (3.4) | | |
| | Motor to bus map (silk port) | | |
| | CAN_TIMEOUT read-back | | |
| | Damping commands without feedback | | |
| | Watchdog stop time | | |

## Quick troubleshooting

| Symptom | First thing to check |
| --- | --- |
| Board draws nothing | D2 / input polarity, U7 EN (item 1) |
| 5 V present but 3.3 V missing | U2/U3 VIN, `PG_3.3V`, R4 |
| **3.3 V rail reads about 5 V** | **R1 = 953 k substitution (0.0 A). Cut power.** |
| UART silent | probe still halting the core (power-cycle), TX = J4-41, RX = J4-47 |
| Can't flash | J2 pin 7 / keyed cable, MCU marking vs `flash.py` TARGET/PACK |
| PHY not found (all 0xFFFF) | 25 MHz at U5 / XI (crystal substitution?), TP8 1.2 V (Q3), `RESET_N`, MDIO R58 |
| PHY at an unexpected address | LED straps (normal to vary); set `reg` in `mega_can-gmac.dtsi` |
| Link up, no ping | `net stats`, force 100 Mbit, check U4 select / R26 |
| CRC errors only at 1000 | R26/R52 -> 22-33 Ω, then PHY pad skew |
| CAN self-test PASS, bus FAIL | STB, transceiver 5 V / 3.3 V VIO, jumper/termination |
| Motor "no reply" | motor power, common GND, 120 Ω at motor end, CAN ID, silk vs firmware port number |
