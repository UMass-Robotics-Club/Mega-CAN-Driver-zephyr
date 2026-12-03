# MEGA-CAN bring-up and research: timeline by date

Index of everything done on the V1 board, in date order, with where each piece lives. Detail and evidence are in
`BRINGUP_SESSION_NOTES.md` section 10 (dated rows) and `FLASHING_AND_DEBUG_GUIDE.md`. **Nothing here is committed to git** beyond
commit `61c9271`; the newer files are uncommitted on branch `docs/bringup-notes` (by request).

## Where things live

| What | Where |
|---|---|
| Dated results log (every experiment, worked or not) | `BRINGUP_SESSION_NOTES.md` section 10; current state in section 13 |
| Rules, root causes, PHY analysis, error table | `FLASHING_AND_DEBUG_GUIDE.md` (section 0 golden rules, 3.x root causes, 4 test log) |
| Design lessons for V2 | `V2_LESSONS_LEARNED.md` |
| CAN, Robstride, leg, Pi power | `CAN_AND_LEG_BRINGUP.md` |
| All measured numbers (white paper) | `WHITEPAPER_DATA_2026-12-02.md` |
| Pre-bring-up review and test plan | `ON_BOARD_TESTING.md` (+ stale Obsidian copy `ON BOARD TESTING.md`), `BRINGUP_RUNSHEET.md` |
| Board power/probe history | `GIGE_V2_BASE.md`, `SESSION_RUNDOWN.md`, `STATUS.md` |
| Bench scripts | `bench\` (park, DSU reads, UART inject, scope, offline tests), `flash.py` |
| Test apps | `phyprobe\` (reference), `phyprobe_sweep\`, `clockdiag\` (never flashed), `ethtest\` (+ `lite.conf`, `diag.conf`, `exp_*.conf`), `motortest\`, `bringup\`, `app\` (+ `lite.conf`) |
| BOM check vs JLCPCB | Obsidian GIGE Board folder: `Mega-CAN BOM Check 10-20-26.md`; BOM `C:\Users\Public\Documents\Altium\MEGA-CAN-FRFR\BOMM.csv` |
| Raw logs and scope shots | `bench\bringup_watch.log` (gitignored), `bench\scope_shots\` |

## Timeline

### 2026-09-03 to 09-29: firmware origin (before the board)
- Om Patel's original bring-up, commit `43b9538` (09-07); PHY work 09-12; "known-good" bringup `601ee9f` (09-24); gateway firmware, Ethernet driver ports, CAN1-4, protocol v3 merged 09-29.
- Research: the Zephyr base is `63fe68c` + Om's `zephyr-can-patch.diff`; upstream later merged the same GCLK fix (09-21).

### 2026-10-20: pre-bring-up review
- Whole-repo, Altium and Obsidian review; floating-pin check before the Jetson connection; BOM check against the JLCPCB build (`Mega-CAN BOM Check 10-20-26.md`).
- `STATUS.md` written (10-20); `ON_BOARD_TESTING.md` (10-27).

### 2026-11-10: setup and board 1
- Software installed (Zephyr, SDK, venv); `phyprobe` and `ethtest` built.
- Board 1 shorted (OCP on every power-up, rails near 0 ohm) and halted. SWD never connected.

### 2026-11-12: board 2 first contact
- SWD works (CPUID `411fc272`); `phyprobe` flashed ("done", never read back).
- Ethernet disconnected; UART 0 bytes (later shown to be the DTR problem).

### 2026-11-13: debug and clock research
- Retests at 4.4 V: UART 0 bytes, no link; power and reset rails fine.
- Every SWD connect after flashing gives `FAULT ACK`. Pack's `ResetToPark` needs nRESET, which the Pi Debug Probe lacks.
- Scope: U1 reads 24.000 MHz, good. UART TX flat 0 V. Four SW1 + SWCLK park attempts failed.
- Clock-driver theory written up (sections 11 and 12 of the session notes). Later refuted.
- `clockdiag\` written.

### 2026-11-17: tooling and the two big root causes
- Boot and attach experiments (about 20 logged rows): power-cycles with D attached give 0.029 A and `FAULT ACK`.
- DP status read: debug port alive, memory refused. Manual cold-plug park, then SW1-based park (`bench\coldplug.py`) works.
- Park + flash works; read-back shows 27611 of 38548 bytes wrong: **flash-erase bug** (4 KiB chip erase vs pyOCD 128 KiB sector). Fixed in `flash.py` (erase, verify).
- Known-good bringup `601ee9f` built in a separate worktree; verified flash runs: PLL at 240 MHz, tick alive. **Clock-stall theory refuted.**
- `flash.py` and `bench\` tooling hardened with error handling (`test_mcdbg.py` 4/4).
- Research logged: Om's setup, the Microchip DFP, PCB audit of the MCU, JLCPCB substitutions.

### 2026-11-18: UART, PHY and U5
- **UART root cause:** the Pi probe drops data without DTR. Proven with `bench\uart_inject.py` (2550 bytes). All earlier "UART 0 bytes" rows are void.
- Fast flash path confirmed (power on, boot, attach D, `flash.py`). Golden rules written.
- `phyprobe` boots (410 bytes): MDIO all 0xFFFF. PHY power measured good (TP6 3.4 V, TP8 1.2 V, reset high).
- `phyprobe_sweep` written, flashed and run: 0 of 19 strap sets answer; TP1 125 MHz test fails.
- **U5 found to be a passive crystal** (`YXC 25.000 619MEI`) not the DSC1001 oscillator, because JLC auto-matched the BOM. High confidence; no waveform or rework yet.
- Docs updated: guide, session notes section 13, V2 lessons, memory file.

### 2026-11-19: CAN plan
- Answered what to buy (U5 oscillator, 453 k resistor, J2/J4 headers, CAN connectors, spares).
- `motortest\` built (45 KB, can0..can3, Robstride damping test). Not yet flashed or run.
- FreeRTOS port question answered: stay on Zephyr.

### 2026-11-24: this index written
- No new board testing recorded since 11-18.

### 2026-12-01: CAN attempt, U5 swap, Ethernet MAC bring-up
- **CAN:** `motortest` flashed (SW1 tap works with D attached); `can_send()` hang fixed; Robstride 02 (24 V, CAN3 header = can2, ground tied, 122.5 ohm bus) sends frames but **nothing ACKs** (`tx_err 128, rx_err 0`). Bench mode keeps the transceiver awake for metering. PCB checked: CAN2 STB = ball V7/PB6, header CAN3 = net CAN2 = U21.
- **Offline tools:** `udp_protocol/leg_test.py` (safe mock leg move) and `link_test.py` (Ethernet link test), tested against the fake board.
- **U5 replaced (user rework): `phyprobe` passes (KSZ9031 at address 3) and the link comes up at 1000BASE-T.** The 11-18 diagnosis is confirmed.
- **Flash window found:** 128 KiB boot flash; `ethtest` (166 KB) and the gateway (189 KB) did not fit; lite configs fit (74.5 KB and 88.2 KB).
- **Ethernet MAC fixes:** TSU clock (GCLK ch 55) for the wrapper reset; upstream clock-driver `get_rate` bug worked around; 64-byte aligned descriptor rings (DMA bus error gone); ETH ISR is write-to-clear (interrupt storm fixed).
- **Open:** every received frame is rejected by `gmac_find_valid_frame` (`rx_frame_errors` = frames received), so ping fails. Datasheet (DS60001749L) added to `docs\`.
- No commits made (by request).

### 2026-12-02: CAN works, the leg moves, Pi power
- Windows drivers checked (no faults); laptop Realtek USB Ethernet driver fine (the board received the laptop's frames). sigrok-cli 0.7.2 and PulseView 0.4.2 installed for the FX2 logic analyzer (needs WinUSB via Zadig).
- **CAN:** board at 5.0 V, motor rewired on P3: the Robstride 02 answers at 0x7F, 0/300 misses. New `bench\can_status.py` reads the CAN error state without probing.
- **First commanded moves**, then the joint range recorded by hand (closed 2.457, open 4.309 rad), soft limits 2.56..4.21, and a faster move (+-0.5 rad at 0.4 Hz, kp 15) with a fade-out and hold before release.
- **Board powered from a Raspberry Pi 4** (`model4`); pin 40 (GPIO 21) mistaken for ground at first.
- CAN timeout index bug found in the manual (0x7028, not 0x200C) and fixed; gateway gets per-slot joint limits.
- Write-up: `docs/CAN_AND_LEG_BRINGUP.md`.

### 2026-12-02 night: Ethernet works, the Pi drives the leg
- Ethernet receive fixed (NCFGR.DBW must be 64-bit), buffer exhaustion fixed (1536-byte buffers), duplicate transmissions fixed (TX descriptors recycled with USED set). 25,600 byte-checked packets up to 1000 pkt/s x 1472 B: 0 errors.
- Gateway `app/` runs on the board: 500 Hz command/state 2500/2500; CAN sends no longer block.
- Raspberry Pi 4 as the robot computer (`~/megacan/udp_protocol`, eth0 profile `megacan` 192.168.10.1): 500 Hz link p99 1.00 ms; `leg_test.py` and a 70-degree `leg_sweep.py` (filmed), 0 packets lost.
- All numbers for the white paper: `WHITEPAPER_DATA_2026-12-02.md`.

## Still open (from section 13, updated 2026-12-01)
- Ethernet: WORKS (12-02 night). Next: Ethernet/Pi write-up into the guide, commit.
- CAN: works (12-02). Re-test the CAN timeout fix on the motor; other joints' limits; regen protection before fast moves.
- Unconfirmed: the lost cold-boot capture; Om's probe and Zephyr commit; current-state mapping; the dead RJ45 LED.
