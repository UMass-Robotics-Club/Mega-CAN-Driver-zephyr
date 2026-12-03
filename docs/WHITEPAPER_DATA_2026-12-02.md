# White-paper data: MEGA-CAN V1, 2026-12-01 / 12-02

All measured numbers from the two sessions in which the board went from "Ethernet dead, CAN unproven"
to "a Raspberry Pi drives a robot leg over gigabit Ethernet and CAN". Row-by-row evidence with
timestamps: `BRINGUP_SESSION_NOTES.md` section 10. Method and wiring: `CAN_AND_LEG_BRINGUP.md`.
Raw per-packet logs: `bench/logs/seqtest_*.csv`. Nothing is committed to git yet.

## 1. Result in one paragraph

The MEGA-CAN V1 gateway (PIC32CZ8110CA80208 Cortex-M7 at 240 MHz, KSZ9031MNX gigabit PHY, TCAN1044AV
CAN transceivers, Zephyr RTOS) now runs its full data path on hardware. A Raspberry Pi 4 standing in
for the Jetson sends protocol-v3 command packets over 1000BASE-T Ethernet; the gateway converts them to
Robstride CAN frames at 1 Mbit/s and returns motor state. At the 500 Hz control rate the link lost
0 of 2500 packets with a 0.86 ms median and 1.00 ms p99 round trip, and the Pi drove a Robstride 02
through about 70 degrees of a leg's 106-degree travel with 0 of 2711 packets lost. Getting there took
one hardware rework (U5, a passive crystal fitted where an oscillator was specified) and seven firmware
fixes, each isolated by measurement.

## 2. System under test

| Item | Detail |
|---|---|
| Board | MEGA-CAN V1 (assembled by JLCPCB), U5 reworked to a 25 MHz CMOS oscillator on 12-01 |
| MCU | PIC32CZ8110CA80208, 240 MHz (DPLL0 from a 24 MHz TCXO), firmware in the 128 KiB boot flash |
| PHY / link | KSZ9031MNX, GMII, 1000BASE-T full duplex, MDIO address 3 |
| CAN | TCAN1044AV, classic CAN 2.0B, 1 Mbit/s, 80 % sample point, 29-bit IDs |
| Motor | Robstride 02, factory ID 0x7F, on CAN3 header (firmware can2), driving a four-bar leg linkage |
| Firmware | Zephyr v4.4.0-14515 + mega_can board + local PIC32CZ Ethernet driver; gateway `app/` (lite build, 88 KB) |
| Robot computer | Raspberry Pi 4 Model B 4 GB, Raspberry Pi OS (Debian 13), Python 3.13 |
| Bench host | Windows laptop, Realtek RTL8153 USB gigabit adapter |
| Debug | Raspberry Pi Debug Probe (CMSIS-DAP v2, SWD + UART), pyOCD 0.45.1 |

## 3. Power configuration (2026-12-02)

| Rail | Source | Setting |
|---|---|---|
| Board 5 V (P8) | **Raspberry Pi 4 GPIO header**: pin 2 or 4 (+5 V) -> P8 +, pin 6 or 39 (GND) -> P8 - | about 5.1 V (metered at the header) |
| Pi | official 5.1 V / 3 A supply | `vcgencmd get_throttled` = 0x0 (no under-voltage) throughout, including while powering the board |
| Motor | bench supply on the motor's own XT30 (never to the board) | **31.0 V, 2 A current limit** (24 V used earlier; motor range 24-60 V, rated 48 V) |
| CAN reference | motor power negative to the CAN header GND (P3 pin 2) | single signal-ground wire |

Board supply current (bench supply readings):

| State | Supply | Current |
|---|---|---|
| `motortest` idle | 5.0 V | 0.069 A |
| `phyprobe` (PHY clocked, no link) | 4.4 V | 0.146 A |
| Ethernet link up (1000BASE-T) | 4.4 V | about 0.29-0.30 A |
| Ethernet + everything plugged in, peak | 4.4 V | 0.479 A |
| Gateway, link up, 3 empty CAN buses retrying | about 5 V | 0.363 A (from 0.287 A before the gateway ran) |

Motor idle: about 0.6 W at 24 V (about 25 mA; manual: standby <= 18 mA).

Lesson: Pi header **pin 40 is GPIO 21, not ground**; a meter read 5.1 V between pins 2 and 40 but the
board got no power. P8 has no reverse-polarity protection and the board has no power LED.

## 4. Ethernet

### 4.1 Faults found and fixed (in the order found)

| # | Symptom | Root cause | Fix | Evidence |
|---|---|---|---|---|
| H1 | MDIO all 0xFFFF, no CLK125, no link (11-18) | U5 fitted as a passive crystal (assembler substitution), PHY had no 25 MHz clock | **Rework: real 25 MHz oscillator** | `PASS: KSZ9031 answers at MDIO address 3`, `link UP: 1000BASE-T full duplex` |
| F1 | Ethernet / gateway images did not fit | MCU boots from a 128 KiB boot flash; images were 166 / 189 KB | `lite.conf` builds (shell and verbose logs off): 74 KB / 88 KB | `flash.py` window check |
| F2 | `ETH SWRST did not complete` | GCLK channel 55 (GMAC_TSU) not enabled; the ETH wrapper reset needs it | enable it in `mega_can-gmac.dtsi` | enabling it by hand freed the stuck reset |
| F3 | Bus fault, BFAR 0x44052100 | upstream Zephyr `clock_mchp_get_rate()` indexes `MCLK_CLKDIV[61]` | driver uses the CPU clock from devicetree | addr2line |
| F4 | RX HRESP bus errors | descriptor rings only 4-byte aligned | 64-byte alignment | RSR.HNO gone |
| F5 | CPU stuck in the ETH ISR | PIC32CZ ETH ISR is write-to-clear (driver ported from a clear-on-read MAC) | write the flags back | IRQ 202 pending/active -> idle |
| F6 | every frame rejected (`rx_frame_errors` = frames received) | **NCFGR.DBW = 32-bit; datasheet: "should always be written to 1" (64-bit)** | DBW = 1 | RX descriptor status word was 0, ARP bytes out of order in the buffer; after: ping 6/6 |
| F7 | receive deadlock after ~1000 packets | 128-byte net buffers, 36 total, 12 held by the RX ring; one 1472-byte frame needed 12 | 1536-byte buffers (32 RX, 32 TX, 24 pkt each) + RX ring poll on timeout | `rx_buf_alloc_failed` 37/130 -> 0 |
| F8 | every 17th echo sent 3 times; TX "frame corruption" errors | finished TX descriptors were recycled with USED **cleared**; after a ring lap the MAC re-sent stale frames | recycle as `WRAP | USED` | duplicates at exact spacing 17 (33-slot ring, 2 descriptors per reply) -> 0 |
| F9 | gateway answered at only ~160 Hz with motors absent | `can_send(..., K_MSEC(1))` blocked on buses whose TX slots filled (no ACK) | `K_NO_WAIT` | 666 -> 2500 of 2500 packets at 500 Hz |

Experiments that were NOT the cause (recorded so they are not repeated): SRAM ECC (MCRAMC enabled,
0 errors logged); data cache (SCB_CCR DC = 0); DMA burst length (single transfers vs INCR4: both pass
once F6-F8 were fixed; the default INCR4 is kept); the laptop's Realtek driver (frames arrived at the
board throughout); interference from other programs (only Windows SSDP on the adapter).

### 4.2 Echo tests, laptop -> board (`ethtest`, UDP port 7, `udp_protocol/seq_test.py`)

Every packet carries a sequence number and a seeded payload; replies are matched by number and every
byte is compared. Raw logs in `bench/logs/`.

| Time | Mode | Rate (pkt/s) | Payload (B) | Sent | OK | Missing | Corrupt | Duplicated | RTT min | median | p99 | max (ms) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 22:25:51 | stop-and-wait | - | 512 | 300 | 300 | 0 | 0 | **17** (before F8) | 1.544 | 1.670 | 1.861 | 2.757 |
| 22:27:17 | stop-and-wait | - | 512 | 300 | 300 | 0 | 0 | 0 | 1.620 | 1.853 | 2.200 | 3.689 |
| 22:27:19 | paced | 100 | 512 | 2000 | 2000 | 0 | 0 | 0 | 1.636 | 1.897 | 2.714 | 3.064 |
| 22:27:40 | paced | 500 | 512 | 2000 | 2000 | 0 | 0 | 0 | 0.717 | 1.714 | 1.923 | 2.941 |
| 22:27:51 | paced | 500 | 1472 | 3000 | 3000 | 0 | 0 | 0 | 1.138 | 2.014 | 2.329 | 3.678 |
| 22:27:59 | paced | 1000 | 1472 | 5000 | 5000 | 0 | 0 | 0 | 0.975 | 1.937 | 2.357 | 3.492 |
| 22:28:05 | paced | 2000 | 64 | 5000 | 5000 | 0 | 0 | 0 | 0.480 | 1.097 | 1.779 | 3.048 |
| 22:29:04 | stop-and-wait (INCR4 DMA) | - | 512 | 300 | 300 | 0 | 0 | 0 | 1.608 | 1.746 | 2.612 | 3.336 |
| 22:29:06 | paced (INCR4 DMA) | 500 | 1472 | 3000 | 3000 | 0 | 0 | 0 | 1.173 | 2.006 | 2.661 | 7.858 |
| 22:29:13 | paced (INCR4 DMA) | 1000 | 1472 | 5000 | 5000 | 0 | 0 | 0 | 0.992 | 1.928 | 3.046 | 5.257 |

Totals after the fixes: **25,600 packets (about 26 MB), 0 missing, 0 corrupt bytes, 0 duplicates.**
Board driver counters after 8,301 TX / 8,470 RX packets (12.3 MB each way): every error counter 0, no
RX or TX ring flushes, TSR 0x21 (normal), RSR 0x02. 1000 pkt/s x 1472 B is about 11.8 Mbit/s each way.
The laptop numbers include its USB adapter's latency; ping from the Pi's native port is 0.33 ms.

### 4.3 Control link (gateway `app/`, protocol v3: 112-byte command, 268-byte state, UDP 5000)

| Client | Rate | Packets | Lost | Corrupt | RTT median | p99 | max |
|---|---|---|---|---|---|---|---|
| Laptop, before F9 | 500 Hz target | 666 | 35 | 0 | 6.14 ms | 7.34 ms | 26.8 ms |
| Laptop, after F9 | 500 Hz | 2500 | 0 | 0 | 1.69 ms | 1.97 ms | 6.30 ms |
| **Raspberry Pi 4** | **500 Hz** | **2500** | **0** | **0** | **0.86 ms** | **1.00 ms** | 6.22 ms |

The round trip includes the gateway's CAN exchange with the motor (a CAN command + reply is about
0.3 ms at 1 Mbit/s). The 500 Hz budget is 2 ms.

**Link speed vs throughput (state this precisely in the paper):** every run above, including the Pi's
leg sweep, ran over a link negotiated at **1000BASE-T full duplex** (gateway log at 22:59:51 with the
Pi: `link up: 1000 Mbit/s full duplex`). The traffic itself was far below gigabit: the control link
uses about 0.5 Mbit/s (200-500 packets/s of 112 B out / 268 B back) and the heaviest test was about
12 Mbit/s each way (1000 pkt/s x 1472 B). Sustained throughput near line rate has NOT been measured
(would need e.g. `iperf` from the Pi). Correct claim: "over a 1000BASE-T link, 0 errors at up to about
12 Mbit/s of byte-checked traffic"; the robot needs under 1 Mbit/s.

### 4.4 Ping

| From | Result |
|---|---|
| Laptop (diag build, verbose UART logging) | 6/6, about 47 ms (dominated by 115200-baud debug output) |
| Laptop (quiet build) | 4/4, 1-2 ms |
| Raspberry Pi 4 | 3/3, **0.33 ms** average (0.27 min, 0.45 max) |

## 5. CAN and the motor

| Measurement | Value |
|---|---|
| Bus | 1 Mbit/s, prescaler 1, 80 tq/bit, sample point 80 %; LEC 0, TEC 0, REC 0 when working |
| Bus resistance (power off) | 122.5 ohm CANH-CANL (board's split termination; motor end unterminated) |
| First communication | 12-02 20:42: `motor 0x7f answered, unique ID 65383b8f2450b00e`, 0/300 damping commands without reply |
| Joint range (hand, motor disabled) | closed 2.457 rad, open 4.309 rad = 1.853 rad (about 106 deg); closed stop compresses to 2.419 under 0.9 Nm |
| Soft limits (gateway and `motortest`) | 2.56 to 4.21 rad |
| Motor temperature during all moves | 15-18 C, no faults |

Moves (all 0 missed replies, no faults):

| Time | Driver | Move | Gains | Range reached | Peak torque | Packets |
|---|---|---|---|---|---|---|
| 20:43 | `motortest` (board) | +-0.2 rad, 0.5 Hz | kp 5 kd 1 | stopped at the closed end stop (leg parked closed) | 0.92 Nm | 600 CAN commands |
| 21:41 | `motortest` | +-0.2 rad around mid | kp 5 kd 1 | 2.902 - 3.192 rad | 0.2 Nm | 600 |
| 21:48 | `motortest` | ramp from closed + +-0.5 rad, 0.25 Hz | kp 10 kd 1 | 2.911 - 3.856 rad | 0.35 Nm | 1100 |
| 21:50 | `motortest` | +-0.5 rad, 0.4 Hz, fade out + hold | kp 15 kd 1.5 | 2.909 - 3.859 rad, released at 0.05 rad/s | 0.32 Nm | 1100 |
| 22:41 | `leg_test.py`, laptop over Ethernet | +-0.2 rad, 0.25 Hz | kp 5 kd 1 | 3.125 - 3.424 rad | 0.34 Nm | 1705 UDP, 0 lost |
| 23:00 | `leg_test.py`, **Pi** over Ethernet | +-0.2 rad, 0.25 Hz | kp 5 kd 1 | 2.983 - 3.278 rad, worst error 0.094 rad | 0.22 Nm | 1705 UDP, 0 lost |
| 23:1x | `leg_sweep.py`, **Pi** over Ethernet (video) | 2.75 <-> 4.02 rad, 0.3 Hz x 3 | kp 15 kd 1.5 | **2.771 - 4.001 rad (about 70 deg)** | 0.39 Nm | **2711 UDP, 0 lost** |

CAN faults found and fixed: `can_send()` with no callback blocks forever without an ACK (test hang);
`can_stop()` puts the TCAN1044 in standby so meter readings after a test were invalid; the motor's
CAN-timeout parameter is 0x7028 in the CAN single-parameter list, not 0x200C (read back 0).
The 12-01 "no ACK" was not explained by a code change: on 12-02 the board was confirmed at 5.0 V and the
wiring redone with the polarity checked.

## 6. Method (for the paper's approach section)

- One variable at a time; every experiment, worked or not, logged with time and evidence.
- Read-only instrumentation before code changes: register dumps over SWD on the running chip
  (`bench/*.py`), gdb with symbols for driver and stack structures, hardware breakpoints to catch the
  first received frame, M_CAN protocol-status reads instead of probing transceiver pins.
- Datasheet-driven fixes: four of the Ethernet faults (F2, F4, F5, F6) came from differences between the
  PIC32CZ and the SAM E70 MAC the driver was ported from.
- Sequence-numbered, byte-checked traffic with per-packet logs, so missing, corrupt and duplicated
  packets are counted separately; the exact duplicate spacing (17) pointed straight at the TX ring.
- Equipment: no oscilloscope this session; multimeter, Pi Debug Probe, 8-channel 24 MHz logic analyzer
  (installed, not needed in the end).

## 7. For the paper: highlights, figures, claims

**Story beats (in order):**
1. A JLCPCB-assembled V1 board arrived with Ethernet dead. Methodical isolation (power, reset, straps, MDIO,
   19 strap sweeps) pointed at one part: U5, a passive crystal substituted for the specified oscillator.
   One rework brought the PHY up at 1000BASE-T on the first try. Lesson: lock timing and feedback parts in the BOM.
2. A driver ported from a sister MCU (SAM E70 GMAC) to the PIC32CZ "ETH" block had five silent incompatibilities
   (TSU clock, ISR clear semantics, data-bus width, ring alignment, buffer sizing) plus a latent descriptor-recycling bug.
   Each was found by reading registers on the running chip and checking the datasheet, not by guessing.
3. The strongest single diagnostic: sequence-numbered, byte-checked traffic. It proved the data path clean (0 corrupt
   bytes) and exposed duplicates at an exact period of 17 packets = one lap of the 33-slot TX ring, which pointed
   straight at the bug.
4. End to end: a Raspberry Pi (Jetson stand-in) commands a Robstride 02 leg at 500 Hz over gigabit Ethernet and CAN,
   p99 round trip 1.00 ms (half the 2 ms tick), 0 packets lost, through a 70-degree sweep.

**Figures worth making (data already on disk):**
- Round-trip-time CDF per test from `bench/logs/seqtest_*.csv` (column `rtt_ms`), one curve per rate/size.
- Before/after the TX fix: replies per sequence number for `seqtest_stopwait_0_512_20261202_222551.csv` (spikes of 3
  every 17) vs `..._222717.csv` (flat 1).
- Laptop vs Pi control-link latency bars (table 4.3).
- Leg trajectory, commanded vs measured, from the UART/terminal logs of the 21:50 `motortest` and the 23:1x Pi sweep
  (re-run `leg_sweep.py` with a CSV option if a clean plot is wanted).
- Fault-finding timeline (section 4.1) as a table or swim-lane figure.
- Photo/video: the filmed Pi-driven sweep.

**Claims and their exact limits (do not overstate):**
| Claim | Supported | Limit |
|---|---|---|
| Gigabit Ethernet | link negotiated 1000BASE-T full duplex | throughput tested only to about 12 Mbit/s each way |
| Error-free | 25,600 byte-checked echo packets + 5,000 control packets, 0 errors | single board, single cable, one evening |
| 500 Hz control | 2500/2500, p99 1.00 ms from the Pi | one motor attached (3 buses idle); 12-motor load not yet tested |
| Leg control | 70-degree sweep, 0.39 Nm peak, 0 lost | unloaded leg on a bench supply, kp 15, 0.3 Hz |
| U5 root cause | PHY answered immediately after the oscillator rework | no scope capture of XI before or after |
| CAN | 0 missed replies over thousands of commands | one bus, one motor; motor CAN timeout fix not yet re-tested |

**Numbers to quote:** 0.33 ms ping (Pi); 0.86 / 1.00 ms median / p99 at 500 Hz (Pi); 25,600 packets 0 errors;
1000 pkt/s x 1472 B; 17-packet duplicate period; 9 Ethernet faults fixed (1 hardware, 8 firmware/config);
106-degree joint range, 70-degree sweep, 0.39 Nm peak torque; board 0.07-0.48 A at 4.4-5 V from a Pi header.

## 8. Open items

- Re-test the CAN-timeout fix (0x7028) on the motor (the gateway logs "CAN_TIMEOUT 100 ms" but does
  not read it back).
- Empty CAN buses retry forever (about 20-25 mA each): disable buses with no motor.
- Measure the limits of the other joints; 11 more motors.
- Regeneration protection on the motor supply before fast or loaded motion; then batteries.
- Raspberry Pi: green LED dark and missing from Wi-Fi once after powering the board (not reproduced).
- V2 hardware items: `V2_LESSONS_LEARNED.md`.
