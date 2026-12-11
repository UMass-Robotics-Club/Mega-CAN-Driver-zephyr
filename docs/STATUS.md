# Mega-CAN firmware status

## 2026-12-10: MIT protocol works on hardware (bench, slot 2 / can2, Robstride 02 at 0x7F)

Branch `mcan-v4-mit` at `419ede1` (Sid's Jetson MIT client) + the uncommitted files below.
Logs: `bench/logs/mit_console.log`, `bench/logs/leg_sweep_mit_*_20261210*.log`.

**Done, in order**
1. Offline: C tests, `protocol.py` self-test, crosscheck, `client_mit_selftest.py` 22/22: all pass.
2. Board was still on the Dec 2 **v3** gateway (answered v3, ignored v4). Flashed the v4 gateway
   (`app/build_mit_lite`, 89,692 B, verify PASS). Old `build*` dirs point at the pre-move repo path;
   new build dirs: `app/build_mit_lite`, `motortest/build_v4`, `mittest/build`.
3. Data check, all slots OFF: Ethernet 599/600 at 200 Hz; motor answered **private** (pos 3.163, 27 C).
4. New bench firmware **`mittest/`** (key menu over UART; driven with `bench/mit_console.py`).
   Board UART **RX works** (first time verified).
   - CAN_TIMEOUT read 0 after a motor power cycle; wrote 100 ms + **type 22 save**, power-cycled:
     **still 100 ms (save works for 0x7028)**. Save and type 25 are both answered with a type-0
     style frame `EXT 0x00007ffe` (MCU UID), not feedback.
   - **Type 25 F_CMD 2 + motor power cycle -> motor speaks MIT**, no longer private.
5. Gateway reflashed; `move_all_test_mit.py --motors 2`: MIT commands obeyed, feedback received,
   but FAIL on its pass mark (0.035 of 0.100 rad) because kp 5 is too weak for the leg.
   Fixed: the script now passes `check_slots=slots` (it checked all 4 slots before).
6. **`jetson_mit_client/leg_sweep_mit.py`** (port of `udp_protocol/leg_sweep.py` to
   `MegaCanClient`, MIT): 2.75 <-> 4.02 rad, 0.3 Hz x 3, kp 15 kd 1.5, 200 Hz `step(sync=False)`:
   **PASS, swept 2.773..4.002 rad (70 deg), peak 0.34 Nm, 2594 packets, 1 lost, 27 C.**
   Dec 2 private run: 2.771..4.001, 0.39 Nm. Same motion.
7. Jetson-policy mode (`--policy-hz 50 --sync`, plain `step()` at 50 Hz): PASS on the fake board;
   the real run stopped at start-up (ProtocolMismatch, nothing moved) because the motor had been
   powered off. **Not yet run on the real leg.**

**Verified on hardware (were "VERIFY" in MCAN_V4_MIT_CHANGES.md section 8)**
- MIT replies come with 11-bit ID **0x0FD** (= host ID). Filter can be tightened to 0x0FD.
- ID bits 10-8 = 0 for Stop / Enable / control / fault read: the motor answers all of them.
- MIT temperature is **big-endian** x10 (`01 0e` = 27.0 C).
- MIT position zero = private position zero (3.163 rad both): leg limits apply unchanged.
- Command 5 fault read: 5-byte reply `7f 00 00 00 00` (no faults; byte order still unproven).
- The motor holds its setpoint across the gateway's fault-read tick (sweep tracked fine).
- CAN_TIMEOUT 0x7028 survives a power cycle after a type 22 save.

**Still open**
- Recovery: MIT Command 8 F_CMD 0 + power cycle back to private (`mittest` key `b`). Not tried.
- Does the saved 100 ms CAN_TIMEOUT fire in MIT mode? (stop the gateway mid-hold).
- Jetson-mode sweep on the real leg: `python leg_sweep_mit.py --policy-hz 50 --sync`.
- Fault-word byte order (needs a real fault); 12-bit full scale 4095 vs "4096".
- **The motor is LEFT IN MIT MODE.** The private-protocol tools (motortest, udp_protocol/*) will
  not reach it until it is switched back with `mittest` key `b` + motor power cycle.

**NEXT SESSION (user, 2026-12-10): all 12 motors to MIT, then 3 motors daisy-chained per CAN channel**
- Switch the remaining **11 motors** (12 total, 1 done today) to MIT. Per motor with `mittest`:
  `p` probe, `t` write+save CAN_TIMEOUT, motor power cycle, `r` check, `m`+`Y`, power cycle, `p`.
  Do this **one motor alone on the bus**: they all ship at ID 0x7F.
- **Unique CAN IDs first.** 3 motors on one bus cannot all be 0x7F. Set IDs (private type 7,
  `RS_TYPE_SET_CAN_ID`; no builder/tool for it yet) **before** switching to MIT: MIT has no
  set-ID command in our code. Decide the ID map (e.g. bus n: 0x01..0x03) and label the motors.
  `mittest` is hard-wired to motor 0x7F on can2; it needs a bus/ID choice (and a set-ID key).
- **The firmware and protocol assume one motor per bus** and need changing for 3 per bus:
  - UDP protocol v4 has **4 motor slots** (command 112 B / state 268 B); 12 motors need 12 slots
    (a v5 layout, `protocol.py` first, then `proto.h`, asserts, tests, fake board, Jetson client).
  - `motors.c`: one `struct motor` per bus; the MIT RX filter takes every 11-bit ID and matches
    on byte 0 = motor ID, which still works with 3 IDs per bus but needs per-motor routing.
  - "One protocol per bus" is no longer guaranteed by wiring: add a check, or require all 3
    motors on a bus to share a protocol.
  - Bus load: 3 motors x 200 Hz x (command + reply) per bus at 1 Mbit/s is ~1,200 frames/s,
    roughly 15 % load; fine, but the fault-read stagger should cover all 3.
- Also still open from today: recovery to private (`b`), CAN_TIMEOUT in MIT, Jetson-mode sweep
  (`leg_sweep_mit.py --policy-hz 50 --sync`) on the real leg.

**Committed** with this note: `mittest/`, `bench/mit_console.py`, `jetson_mit_client/leg_sweep_mit.py`,
`move_all_test_mit.py` (check_slots fix), this file, `bench/logs/*20261210*`.

---

## 2026-12-09: protocol v4, MIT motor protocol (branch `mcan-v4-mit`, uncommitted)

Plan and every decision: `docs/MCAN_V4_MIT_CHANGES.md`. **Not run on hardware.**

**What changed**
- UDP protocol **v4**. Command slot bytes 1-2 (the old pad) are now `proto` (0 Robstride
  private, 1 MIT) and `can_id` (0 = board default 0x7F). Sizes unchanged: command 112 B,
  state 268 B. v3 packets are rejected (`FLAG_BAD_PACKET`).
- New state flag `FLAG_PROTO_REJECTED` (bit 2): a slot's proto/can_id only change while it
  is OFF on the board and OFF in the packet; otherwise old values kept, slot held OFF.
- Per-protocol limits (board and `protocol.clamp_command`):

  | | Private | MIT |
  |---|---|---|
  | position | ±4π rad | ±12.57 rad |
  | velocity | ±44 rad/s | ±33 rad/s |
  | Kp / Kd | 0-500 / 0-5 | 0-500 / 0-5 |
  | torque | ±17 N·m | ±17 N·m |

- Firmware: `app/src/mit.{c,h}` (MIT frames, pure C), `rs_build_set_protocol` (type 25) and
  `rs_build_save` (type 22) in `robstride.c` (bench use only, never sent by the gateway),
  `motors.c` dispatches per slot, adds a standard-ID RX filter, sends MIT stop on watchdog,
  and polls MIT faults with Command 5 every 20th tick per motor.
- Tests: `test_mit.c` (new), type 25/22 in `test_robstride.c`, proto/can_id + v3 rejection
  in `test_proto.c`/`crosscheck_proto.py`, `python udp_protocol/protocol.py` self-test.
  Windows: `mingw32-make -C app/tests CC=gcc PYTHON=python`. **All pass.**
- `west build -b mega_can app`: builds, no warnings, 190,696 B flash (main: 189,016 B).
  Lite (`-DEXTRA_CONF_FILE=lite.conf`) also builds.
- Fake board and `example_client.py --proto mit` speak v4; UDP loop tested on localhost.

**MIT ID-bit constants** (`mit.h`, `/* VERIFY ON BENCH */`): bits 10-8 = 0 for Commands 1-9,
1 for Command 10 (position), 2 for Command 11 (velocity).

**Unverified on hardware (bench, in this order)**
1. Recovery: MIT Command 8 `FF FF FF FF FF FF 00 FD` + power cycle returns a motor to
   private. Test first.
2. CAN_TIMEOUT in MIT mode: write 0x7028 in private mode, save with type 22, power-cycle,
   read back, then switch. Does it still fire in MIT?
3. ID bits 10-8 values above; the host ID MIT replies use (the filter takes all 11-bit IDs
   for now).
4. MIT temperature byte order (big-endian assumed), Cmd 5 fault word byte order
   (little-endian assumed), 12-bit full scale 4095 vs the manual's "4096".
5. An MIT motor holds its last Command 3 setpoint across the tick spent on a fault read.

**Not done here:** the bench tool that sends type 25 / type 22 / Command 8 (builders exist
and are tested); `mega_can.hpp` / `shoemass_hardware_bridge` live outside this repo and
need `proto`, `can_id` at slot bytes 1-2 and version 4.

---

Last updated 2026-09-28, evening (Claude session "GIGE WHOLE"). **Nothing here has run on
the real board yet.** Everything below builds; none of it is bench-tested.

## Where things stand

| Item | State | Where |
| --- | --- | --- |
| `main` (Om's CAN patch) merged into `joa/gige` | done, `84abb51` | git |
| Bring-up test moved `app/` -> `bringup/` | done, byte-identical, builds (38 KB) | `bringup/` |
| UDP protocol v3 for the software team | done, fake board + client tested on PC | `udp_protocol/` |
| PHY probe: straps, reset, MDIO scan, link report | builds (26 KB), **not run on hardware** | `phyprobe/` |
| **Ethernet driver port (GMII + MII)** | **builds, not run on hardware** | `module/` |
| Ethernet test app: ping, UDP echo, net shell | builds (166 KB) | `ethtest/` |
| Board fixes (pinctrl, RAM layout, Ethernet DT) | done, all 3 apps rebuild clean | `boards/microchip/mega_can/` |
| Docs | README, `module/README.md`, `CLAUDE.md` x2, `PHYSICAL_CONCERNS.md` | — |
| Robstride frame code + PC unit tests | done, tests pass (manual's example frames) | `app/src/robstride.*`, `app/tests/` |
| CAN1-CAN4 in the board (pins, transceivers, clocks, message RAM) | done, disabled by default | `mega_can.dts`, `-pinctrl.dtsi` |
| Motor bench test: ID, CAN_TIMEOUT, enable, damping, stop | builds (45 KB), **not run on hardware** | `motortest/` |
| **Gateway firmware: UDP v3 <-> 4 motors, watchdog, arming** | **builds (189 KB), not run on hardware** | `app/` |
| C wire structs proven equal to `protocol.py` (both directions) | done | `app/src/proto.h`, `make -C app/tests` |

Uncommitted, for you to review, commit and push: `.gitignore`, `README.md`, `CLAUDE.md`,
`STATUS.md`, `boards/` (3 files), `app/` (new gateway + tests; the old files moved to
`bringup/`), `bringup/`, `module/`, `phyprobe/`, `ethtest/`, `motortest/`, `udp_protocol/`,
`GIGE.pdf`, `IMPORTED_CONTEXT.md`. (`app/ethernet_message.hpp` is superseded by
`app/src/proto.h`; still there for you to delete or keep.)

## Changed in your board files today (review these first)

| File | Change | Why |
| --- | --- | --- |
| `mega_can-pinctrl.dtsi` | comment: PA22 is the switch select, PA23 is ETH_INT_N | old comment was a transcription error |
| | PD12 `K` -> `L` | K = RMII ref clock; GMII/MII RX clock is L (GRXCK), datasheet Table 6-11 |
| | PD5 out of the default group; new `gmac_txck_mii` / `gmac_txck_gmii` | driver switches it per link speed |
| | PA3/PA4 out of the group | MDIO is bit-banged on them |
| `mega_can-gmac.dtsi` | rewritten: new driver, `reg` 0x2000, PLL1 125 MHz, PHY at 3, straps, switch GPIO, MAC address, bit-bang MDIO | the old draft predated the schematic work |
| `mega_can.dts` | `sram0` = 0x20020000, 872 KiB (was 0x20000000, 1016 KiB) | first 128 KiB is DTCM, which DMA can't reach; room for 6 CAN message RAMs |
| | can1-can4 + transceivers (STB) + clocks, all disabled | motor buses; can0/can5 untouched |

The Ethernet DT file is **not** included by the board, only by `ethtest/`, so
`bringup/` gets no PLL1 and no Ethernet pins.

## Bench plan for tomorrow (in this order)

**1. `bringup/`**: still does its CAN job after the RAM move.
```
.venv/bin/python flash.py bringup/build/zephyr/zephyr.hex    # then power-cycle
```

**2. `phyprobe/`**: is the Ethernet section alive?
```
.venv/bin/python flash.py phyprobe/build/zephyr/zephyr.hex   # power-cycle, UART 115200, plug cable in
```

| You see | Means |
| --- | --- |
| `PASS ... address 3` (exactly one hit) | PHY alive, straps worked |
| PASS at another address | PHY alive; probe says which strap bit didn't take -> change `reg` in `mega_can-gmac.dtsi` |
| all `0xFFFF` | nobody answered: PHY power, 25 MHz osc, RESET_N, MDC/MDIO wiring |
| all `0x0000` | MDIO stuck low |
| `WARNING: MODEx reads ...` | a strap line is shorted or loaded |
| `link UP: 1000BASE-T` | cable + PHY + far end all do gigabit |

**3. `ethtest/`**: only if phyprobe passes. Laptop/Jetson port = 192.168.10.1/24.
```
.venv/bin/python flash.py ethtest/build/zephyr/zephyr.hex    # power-cycle
# on the laptop:
ping 192.168.10.2
echo hello | nc -u -w1 192.168.10.2 7
# on the board's UART shell:
net iface      # link + speed
net stats      # CRC / alignment errors should stay 0
```
**4. `motortest/`**: one Robstride per bus on can0-can3, factory ID 0x7F.
Shaft free, 120 ohm at both ends of each bus, **remove the can0<->can5 loopback
wire** if a motor is on can0.
```
.venv/bin/python flash.py motortest/build/zephyr/zephyr.hex  # power-cycle
```
Per bus it prints: who answered (or "no motor"), CAN_TIMEOUT read-back (should say
100 ms), feedback while enabled, 3 s of damping (turn the shaft: it should resist),
then stop. Faults are decoded by name.

**5. `app/`**: the real gateway. Needs 2-4 passing. Then from the laptop/Jetson:
```
.venv/bin/python flash.py app/build/zephyr/zephyr.hex        # power-cycle
cd udp_protocol && python3 example_client.py --seconds 10    # defaults to 192.168.10.2
```
The example client arms (all-off), then swings every joint in a slow sine with
kp 20 / kd 0.5. **Motors will move**: shafts free, or lower the gains first. The LED
blinks slowly while disarmed, fast while armed. Kill the client and within 50 ms
the watchdog stops every motor (and each motor's own 100 ms CAN_TIMEOUT backs it up).

If 1000 misbehaves (link up but no ping, or CRC errors), force 100 on the laptop
(`ethtool -s <if> speed 100 duplex full autoneg off`) to split "gigabit clock path"
problems from "driver" problems.

Rebuild any app: `PATH=$PWD/.venv/bin:$PATH python -m west build -p always -b mega_can <app> -d <app>/build`

## What the driver port is

`module/drivers/ethernet/eth_mchp_pic32cz.c`, a copy of Zephyr's Microchip GMAC driver
(for the PIC32CX SG) with every change marked `PIC32CZ:`. See `module/README.md`.
In short: a generated name-mapping header (all 71 hardware names), the wrapper enable,
GMII (gigabit mode + 125 MHz clock + safe transmit-clock switching), the strap/reset hook,
and a build error if the D-cache is on (packet buffers aren't cache-maintained yet).

Known gaps, deliberately left for after first light:
- D-cache off for Ethernet builds (costs CPU speed, removes a class of bugs).
- Hardware MDIO not ported (bit-bang instead).
- One queue / one interrupt, like upstream.
- Test RNG instead of a hardware TRNG.

## Waiting on you

1. **Motors**: which bus is each motor on? `motortest` tries can0-can3 and reports.
   **Sensors**: foot sensor and ToF details (list in chat, 2026-09-29).
2. **Bench results** from the three steps above (UART output is enough).

## Plan after the bench

1. Fix whatever the bench shows (straps, address, clock path).
3. `app/`: foot sensors (frame format TBD with the Feather), ToF SPI, power.
4. Driver hardening: D-cache maintenance, hardware MDIO, TRNG; then consider an upstream PR.
5. Watchdog/safety: MCU hardware WDT (the CAN patch removed the `wdt` node), Robstride
   `CAN_TIMEOUT`.
