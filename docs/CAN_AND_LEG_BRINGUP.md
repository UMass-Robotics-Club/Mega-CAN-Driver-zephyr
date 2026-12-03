# CAN and leg bring-up (Robstride 02 on the MEGA-CAN V1)

First working CAN link and first leg motion: **2026-12-02**. Dated evidence for every step is in
`BRINGUP_SESSION_NOTES.md` section 10 (rows 12-01 and 12-02). Flashing rules are in
`FLASHING_AND_DEBUG_GUIDE.md` section 0.

## 1. What works (2026-12-02)

| Item | Result |
|---|---|
| CAN link to one Robstride 02 on can2 | Motor answers at the factory ID **0x7F** (unique ID `65383b8f2450b00e`); 0 of 300 commands without a reply; bus error counters 0 |
| Enable, damping, stop | Clean; the motor returns to reset (disabled) mode |
| Commanded moves | Sine moves up to **+-0.5 rad at 0.4 Hz, kp 15, kd 1.5** with the leg attached; torque under 0.35 Nm; no faults; 17 C |
| Joint range | Recorded by hand; soft limits in `motortest` and in the gateway `app/` |
| Board power from a Raspberry Pi 4 | Works (header 5 V into P8) |

Not yet done: the motor-side CAN watchdog (fixed in code, not yet re-tested on hardware), the other
11 motors and buses, the gateway `app/` on hardware (needs the Ethernet receive fix), stiffer gains
and leg loading.

## 2. Wiring

### 2.1 Board power: Raspberry Pi 4 header -> P8

| Pi 4 header | Board |
|---|---|
| **pin 2 or pin 4** (+5 V) | **P8 +** |
| **pin 6** (or any GND: 6, 9, 14, 20, 25, 30, 34, **39**) | **P8 -** |

- **Pin 40 is GPIO 21, NOT ground.** On 12-02 the ground went to pin 40 by mistake: a meter read 5.1 V
  between pins 2 and 40 (GPIO 21 idles near 0 V and a meter draws no current), but the board got no
  power. Count pins from pin 1 (the corner pin nearest the SD card end); 39 is the ground next to 40.
- **P8 has no reverse-polarity protection.** Meter the loose wires first (Pi on, board off): +5.0 to
  5.1 V, red on the 5 V wire. Then Pi off, connect, Pi on.
- The board drew at most about 0.48 A (Ethernet link up at 4.4 V); a Pi 4 on its official 5.1 V / 3 A
  supply has about 1 A to spare. The board has no power LED: the UART `bench:` lines (or the STAT LED in
  apps that blink it) are the only sign it runs.
- The bench supply's current readout is lost this way. An inline USB-C power meter on the Pi gets it
  back. On the Pi, `vcgencmd get_throttled` should read `0x0` (no under-voltage).
- The Pi: hostname `model4`, user `oa-tech`, Raspberry Pi OS (Debian 13), SSH key from the bench laptop;
  Wi-Fi 10.0.0.216 (Ethernet 10.0.0.215 when cabled to the router). Open item: after it was connected to
  the board the Pi's green LED stayed dark and it did not appear on Wi-Fi (board unaffected).

### 2.2 CAN: board header -> Robstride 02

Board CAN headers: silkscreen **CAN1..CAN6 = P1..P6 = firmware can0..can5**, each **pin 1 = CANH,
pin 2 = GND, pin 3 = CANL**. The leg motor is on **CAN3 (P3) = can2** (transceiver U21, STB on PB6).

| Robstride 02 XT30 (2+2) | Board P3 |
|---|---|
| pin 4 **CAN_H** | pin 1 CANH |
| pin 3 **CAN_L** | pin 3 CANL |
| pin 2 power **-** (also the CAN reference) | pin 2 GND (single signal-ground wire) |
| pin 1 power **+** | **never to the board**: motor supply only |

- CANH to CANH, CANL to CANL (straight through, not crossed like UART TX/RX).
- Termination: each board port has its own split termination (2 x 62 ohm, measures about 122 ohm
  CANH-CANL with nothing else on the bus). The motor has none. One terminated end worked on the bench;
  terminate both ends of each bus on the robot (not every motor).
- 12-01 got no ACK on this same port; 12-02 worked after the board was confirmed at 5.0 V and the wiring
  was redone with the polarity checked. The transceivers need 5 V: at 4.4 V CAN fails.

### 2.3 Motor power

- Bench supply **24-31 V** (motor range 24-60 V, rated 48 V; it faults below 12 V and above 60 V).
  31 V was used for the moves.
- Current limit: **2 A** for unloaded and light moves; 3 A for larger unloaded swings; 4-5 A with the leg
  loaded, raised in steps. Raise it before the load, not after: a supply in current limit sags and the
  motor can drop out.
- **Regeneration:** when the motor brakes it pushes current back into the supply, which a bench supply
  cannot absorb. Gentle moves are fine. Before hard or fast leg motion add a large capacitor (thousands of
  uF, 63 V or more) and preferably a TVS or braking resistor across the motor supply.
- Turning the shaft slowly by hand with the motor disabled is safe (hand speed makes about 1 V, far
  below the 31 V bus).

## 3. Joint range and limits (leg on can2)

Recorded 2026-12-02 by hand with the motor disabled (`READ_POS_ONLY` mode, section 4):

| | Motor angle (rad) |
|---|---|
| Fully closed (end stop) | **2.457** (2.419 when the motor pushes into it) |
| Fully open (end stop) | **4.309** |
| Travel | 1.853 rad, about 106 deg |
| **Soft limits** (commands clamped) | **2.56 to 4.21** |
| Hard bounds in `motortest` (abort) | 2.50 to 4.27 |
| Centre used for moves | 3.385 |

- The motor's encoder is 14-bit single-turn absolute and reports 0..2 pi by default (`zero_sta` = 0);
  the whole range sits inside that window, so it does not wrap. **Re-check the two end readings after a
  motor power cycle, a set-zero or a remount before trusting these numbers.**
- The gateway `app/src/motors.c` now clamps every commanded position per slot (`joint_limits[]`): slot 2
  (can2) = 2.56..4.21, the other slots keep +-4 pi until measured.

## 4. `motortest` (bench firmware for one bus)

Source `motortest/src/main.c`; settings at the top of the file:

| Setting | Value | Meaning |
|---|---|---|
| `ONLY_BUS` | 2 | test only can2 (-1 = can0..can3); also enables bench mode afterwards (transceiver kept awake, a get-ID every 100 ms, `bench:` status every 2 s) |
| `READ_POS_ONLY` | 0 | 1 = never enable the motor; send STOP every 200 ms and print position, min and max (for recording the joint range by hand) |
| `LIM_LO/LIM_HI`, `HARD_LO/HARD_HI`, `LEG_CENTRE` | 2.56/4.21, 2.50/4.27, 3.385 | section 3 |
| `MOVE_HZ`, `MOVE_AMP`, `MOVE_KP`, `MOVE_KD` | 0.4 Hz, 0.5 rad, 15, 1.5 | the move |
| `RAMP_TICKS`, `SINE_TICKS`, `FADE_TICKS`, `HOLD_TICKS` | 3 s, 7.5 s, 2.5 s, 1 s | at 100 Hz |

Sequence: get ID (if 0x7F is silent it scans IDs 1..126); write and read back the motor's CAN timeout;
enable; 3 s damping (kd 1 only); the move (ramp from wherever the leg is to the centre, sine with fade-in
and fade-out, 1 s hold at the centre); STOP; bench mode. Aborts on a motor fault, 10 missed replies, or a
measured position outside the hard bounds (checked after the ramp, because the leg may start at a stop).

Build and run (from `C:\zephyr`, venv active):
```
west build -b mega_can <repo>\motortest -d <repo>\motortest\build
```
Board on and booted, plug D, `python flash.py motortest\build\zephyr\zephyr.hex` (`[verify] PASS`),
start the UART watcher (`bench\bringup_watch.ps1`, DTR on), motor supply on, then **tap SW1 with D still
attached**. The motor must be powered before the tap: the test runs once at start-up.

## 5. Diagnosing CAN without probing

`python bench\can_status.py can2` (read-only, on the running chip, D attached after boot) prints the
M_CAN protocol status: last error code (`ACK error` = we send fine but nobody acknowledges: wiring,
polarity, motor power, termination, bit rate; `BIT0 error` = what we send does not come back on RX:
transceiver standby, 5 V, TX/RX path), error counters, bus-off / error-passive, the bit timing, and the
transceiver STB pin (standby or awake). A good bus: LEC 0, TEC/REC 0, 80 tq/bit at 1 Mbit/s, STB low.

The logic analyzer (8-channel FX2 "24 MHz" clone, sigrok `fx2lafw`, appears as USB 0925:3881) can decode
CAN (`sigrok-cli -P can`, 24 samples per bit at 1 Mbit/s), but only on the transceiver's logic pins
(U21 pin 1 TXD, pin 4 RXD; pin 3 between them is 5 V), not on CANH/CANL (both sit above its fixed
threshold). Those pins have no test points; tiny clips are not stable there, so `can_status.py` was used
instead. Software installed: PulseView 0.4.2, sigrok-cli 0.7.2 (`%LOCALAPPDATA%\Programs\sigrok-cli`);
the analyzer still needs the WinUSB driver (Zadig) before sigrok can open it.

## 6. Bugs found and fixed

| Bug | Fix |
|---|---|
| `can_send()` with a NULL callback blocks until the frame is ACKed: with no ACK the test hung forever | `motortest` passes a completion callback (the gateway already did) |
| `can_stop()` puts the TCAN1044 in standby (bus near 0 V), so meter readings after a test were meaningless | bench mode keeps the transceiver awake |
| Motor-side CAN timeout written to index **0x200C** read back 0 | types 17/18 use the single-parameter list: canTimeout is **0x7028** (20000 = 1 s); fixed in `app/src/robstride.h` and the unit test. Not yet re-tested on the motor. A type-18 write is lost at power-off unless saved with type 22. |
| The 12-02 "down-side stop" | not a fault: the leg was parked fully closed against its end stop |
| The first move released the motor while the leg was moving at about 1 rad/s | moves now fade out and hold still before STOP |

## 7. Driving the leg from the Raspberry Pi over Ethernet (2026-12-02 night)

The Pi stands in for the Jetson. Tools in `~/megacan/udp_protocol` on the Pi (copies of this repo's
`udp_protocol/`). Its eth0 has a NetworkManager profile `megacan` (static 192.168.10.1/24, never-default,
IPv6 off, autoconnect priority 10) and is cabled straight to the board's J9; Wi-Fi (saved, 10.0.0.216)
stays up for internet and SSH. Order: leg positioned by hand, motor supply on, Pi on (powers the board, the
gateway boots and finds the motor; or tap SW1), then from the laptop:
```
ssh oa-tech@model4.local          (or 10.0.0.216)
cd ~/megacan/udp_protocol
python3 link_test.py --protocol   # 500 Hz command/state check
python3 leg_test.py --motor 2     # gentle +-0.2 rad
python3 leg_sweep.py [--cycles N] # 2.75 <-> 4.02 rad, kp 15 (refuses targets outside 2.60..4.15)
```
Results: `WHITEPAPER_DATA_2026-12-02.md`.

## 8. Next steps

1. Flash `motortest` once more and check `CAN_TIMEOUT = 2000 (100 ms)` reads back (the 0x7028 fix).
2. DONE 12-02: Ethernet fixed, gateway on hardware, leg driven from the laptop and the Pi.
3. Measure and set the joint limits of the other joints; one motor per bus as planned
   (`app/src/motors.c`: slot i = can i, ID 0x7F).
4. Regen protection on the motor supply before fast or loaded motion; then batteries.
