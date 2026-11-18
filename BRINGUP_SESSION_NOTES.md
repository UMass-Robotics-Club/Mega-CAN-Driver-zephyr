# MEGA-CAN Bring-up: Session Notes and Command Reference

What was set up, what was run, what it printed, and what it *should* print, so the
bring-up can be repeated without help. Companion to `BRINGUP_RUNSHEET.md` and
`ON_BOARD_TESTING.md`.

Sessions: 2026-11-10 (setup + first board), 2026-11-12/13 (second power-up, flash, Ethernet).

---

## 1. One-time software setup (done 2026-11-10 on this laptop)

The laptop had no Zephyr setup. This is what was installed and where.

| Item | Where / version |
|---|---|
| Host tools (winget) | CMake 4.4, Ninja 1.13, gperf 3.1, dtc 1.6.1, 7-Zip, PuTTY 0.85 |
| Zephyr workspace | `C:\zephyr` |
| Zephyr version | commit `63fe68c` (v4.4.0 + ~14.5k commits), branch **`mega-can`** |
| Team CAN patch | `zephyr-can-patch.diff`, applied and committed on `mega-can` |
| Modules fetched | cmsis, cmsis_6, hal_microchip, mbedtls only (project filter) |
| Zephyr SDK | 1.0.1, ARM toolchain only, `C:\Users\jonny\zephyr-sdk-1.0.1` |
| Python venv | `C:\zephyr\.venv` (west 1.5.0, pyocd 0.45.1, libusb-package) |

**Why that Zephyr commit:** nothing pins a version. The patch's `index` lines name
the exact file versions it was made against; `63fe68c` is a commit where all four
match, and `git apply --check` is clean there. It does **not** apply to current Zephyr main.

How it was done (for reference / another laptop):

```powershell
winget install Kitware.CMake Ninja-build.Ninja oss-winget.gperf oss-winget.dtc 7zip.7zip PuTTY.PuTTY
mkdir C:\zephyr; cd C:\zephyr
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install west
.\.venv\Scripts\west.exe init C:\zephyr
cd C:\zephyr\zephyr
git checkout -b mega-can 63fe68c1bd3b7614207410421c2d618884e73e5d
git apply C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr\zephyr-can-patch.diff
git add -A; git commit -m "Apply Mega-CAN zephyr-can-patch.diff"
cd C:\zephyr
.\.venv\Scripts\west.exe config manifest.project-filter -- "-.*,+cmsis,+cmsis_6,+hal_microchip,+mbedtls"
.\.venv\Scripts\west.exe update
.\.venv\Scripts\python.exe -m pip install -r zephyr\scripts\requirements-base.txt
.\.venv\Scripts\python.exe -m pip install pyocd==0.45.1 libusb-package
# SDK: 7-Zip must be on PATH for setup.cmd
.\.venv\Scripts\west.exe sdk install -t arm-zephyr-eabi
#   if it fails with "requires '7z'": add C:\Program Files\7-Zip to PATH, then
#   C:\Users\jonny\zephyr-sdk-1.0.1\setup.cmd /t arm-zephyr-eabi /c
```

---

## 2. Every new PowerShell window: do this first

```powershell
$env:Path = "C:\zephyr\.venv\Scripts;$env:Path"
cd C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr
```

Without it, `python` / `west` / `pyocd` resolve to the Windows Store Python, which has none of them.

---

## 3. Building (already done; only needed after code changes)

```powershell
cd C:\zephyr
west build -p always -b mega_can C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr\phyprobe -d C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr\phyprobe\build
west build -p always -b mega_can C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr\ethtest  -d C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr\ethtest\build
```

**Expect:** ends with a memory table. phyprobe FLASH ≈ **26 KB**, ethtest ≈ **166 KB**.
ethtest prints one warning about `CONFIG_TIMER_RANDOM_GENERATOR` / `TEST_CSPRNG`: known, harmless (test RNG).

---

## 4. Step 3: probe present and MCU answering (SWD)

```powershell
pyocd list
pyocd commander -t pic32cz8110ca80208 --pack Microchip.PIC32CZ-CA80_DFP.1.7.219.pack -c "status" -c "read32 0xE000ED00"
```

**Got (2026-11-12):**
```
  0   Raspberry Pi Debug Probe (CMSIS-DAP)   E665D0C59B9E5425   n/a
Transfer error while reading AHB-AP#1 ROM table ... (FAULT ACK)     <- harmless
Core 0 (Cortex-M7):  Sleeping
e000ed00:  411fc272
```

| Result | Meaning |
|---|---|
| `e000ed00: 411fc272` | **PASS.** Cortex-M7 r1p2 CPUID |
| `No ACK` | nothing answering: board unpowered, no common GND, or wiring |
| `Unexpected ACK '0'` | SWDIO held low: SD/SC swapped, or SWDIO shorted to GND |
| `FAULT ACK @ 0x44000100` (after the app has booted) | the pack's startup sequence is refused once the app runs; not a wiring fault |

SWD wiring (Pi Debug Probe **D** socket): **yellow SD → J2-2 (SWDIO)**, **orange SC → J2-4 (SWCLK)**, **black → J2-19 (GND)**.

---

## 5. Step 4: flash phyprobe

```powershell
python flash.py phyprobe\build\zephyr\zephyr.hex
```

**Got:**
```
[flash] programming phyprobe\build\zephyr\zephyr.hex
[========================================]
[flash] done.
>>> Now POWER-CYCLE the board to run the app <<<
```

**PASS** = `[flash] done.` Then **power-cycle** (supply OFF → 2 s → ON). The boot ROM halts while the
debugger holds the core, so the app only runs after a clean power-on.

---

## 6. Step 5: Ethernet link

```powershell
Get-NetAdapter -Name "Ethernet 3" | Format-Table Name, Status, LinkSpeed -AutoSize
```

The USB-C hub's Ethernet is **"Ethernet 3"** (Realtek USB GbE). List all adapters with
`Get-NetAdapter | Format-Table Name, InterfaceDescription, Status, LinkSpeed`.

| Status / LinkSpeed | Meaning |
|---|---|
| `Up` / `1 Gbps` | **PASS** → step 7 |
| `Up` / `100 Mbps` | PHY alive, gigabit didn't negotiate (cable / hub / clock path) |
| `Disconnected` / `0 bps` | no link → step 6 (UART) |

**Got (2026-11-12/13):** `Disconnected  0 bps` every time so far.

---

## 7. Step 6: UART output

Probe **U** socket → J4 (1.27 mm): **probe RX → J4-41** (board TX, PC0), probe TX → J4-47 (board RX, PC3),
GND → J4-39. 115200 8N1. Probe shows up as **COM5** ("USB Serial Device").

phyprobe prints its full report **once at boot**, then only when the link changes. **Start
listening before you power-cycle**, or you miss it.

**Easy way: PuTTY.** Serial, COM5, 115200 → Open → power-cycle the board.

**PowerShell way:**
```powershell
$p = New-Object System.IO.Ports.SerialPort 'COM5',115200,'None',8,'One'
$p.DtrEnable = $false
$p.Open()
$p.IsOpen                                   # must print True
$end = (Get-Date).AddSeconds(60); $buf = ""
while ((Get-Date) -lt $end) { $buf += $p.ReadExisting(); Start-Sleep -Milliseconds 200 }   # power-cycle during this
$p.Close(); $buf
```

**Best way: the watcher (UART + Ethernet link together, timestamped, with a summary):**
```powershell
powershell -ExecutionPolicy Bypass -File tools\bringup_watch.ps1 -Seconds 180   # start it, THEN power-cycle
```
Summary ends with `RESULT: GIGABIT link` / `100 Mbps link` / `NO LINK`, the PHY's MDIO address,
and `ETH rx bytes (delta)` (> 0 = the laptop port heard the board). Log: `tools\bringup_watch.log`.

**Should print:**
```
mega_can KSZ9031 PHY probe
PHY straps while in reset: ...                 <- no WARNING lines
MDIO scan (addresses 0-31):
  addr  3: PHYID1=0x0022 PHYID2=0x162x ...
PASS: KSZ9031 answers at MDIO address 3
PHY registers (addr 3): ...
Watching link (plug/unplug the cable):
link UP: 1000BASE-T full duplex ...
```

| Output | Meaning / next |
|---|---|
| `WARNING: <strap> reads ...` | RXD0-3 / RX_DV / RX_CLK line loaded or shorted |
| `PASS ... address 3` | PHY alive, straps took |
| `PASS` at another address | PHY alive; set `reg = <N>` on `ethernet-phy@3` in `boards/microchip/mega_can/mega_can-gmac.dtsi`, rebuild |
| all `0xFFFF` | nobody answered: TP6 3.3 V, **TP8 1.2 V (Q3)**, **25 MHz at U5 / PHY XI pin 61**, RESET_N (U23-56), MDIO pull-up R58 |
| all `0x0000` | MDIO stuck low: short on MDIO / R58 |
| nothing at all | see "If UART is silent" below |

**Got (2026-11-12/13):** 0 bytes on every capture (port confirmed open: `port open: True (COM5 @ 115200)`).
Some captures may have missed the power-cycle, and one run was at 4.0 V instead of 4.4 V.

### If UART is silent
1. Confirm the power-cycle happened **while** listening.
2. Check probe RX really lands on **J4-41** (easy to be one pin off at 1.27 mm), and the cable is in the **U** socket.
3. Logic analyzer / scope on **J4-41 vs GND** at power-on (PulseView, UART decoder 115200).
   Bursts = firmware runs, problem is probe side. Flat = app not reaching `printk`.
4. Flat → check rails under load (P7-1 3.3 V, TP7 1.8 V), 24 MHz oscillator (U1), TP3 ≈ 3.3 V (`TARGET_RESETn`).

**LED (corrected 2026-11-13):** **D6 (EXT_STAT_LED) is the MCU status LED on PB31** per the built PCB,
so `led0` = PB31 in `mega_can.dts` is right. The earlier "no LED / PB31 = USB1_VBUS_EN" claim
(also in `V2_LESSONS_LEARNED.md` D4 and `GIGE_V2_BASE.md`) was **wrong** and should be removed there.
phyprobe toggles D6 at 1 Hz once it is running, so a blinking D6 means the app is alive.

---

## 8. Step 7: ethtest (only after step 5/6 pass)

Laptop, admin PowerShell, once:
```powershell
New-NetIPAddress -InterfaceAlias "Ethernet 3" -IPAddress 192.168.10.1 -PrefixLength 24
```
Then:
```powershell
python flash.py ethtest\build\zephyr\zephyr.hex      # then power-cycle
ping -n 20 192.168.10.2                             # expect 20/20 replies
ping -n 1000 -l 1472 192.168.10.2                   # expect 0% loss
```
On the board's UART shell: `net iface` (link 1000, IP 192.168.10.2), `net stats` (CRC / alignment errors **0**).

---

## 9. Power notes and what happened to board 1

- **Board 1 (2026-11-10):** 5 V into **P8** drew ~70 mA at first, then tripped OCP on every power-up; rails read
  ~0 Ω to GND unpowered. **Board shorted; bring-up halted.** Powering at P8 bypasses D2 (reverse-polarity) and U7.
  `ON_BOARD_TESTING.md` §2 says to power via **J3 at 12 V** (through D2).
- **Rail resistance check (unpowered, black on P8-2):** every rail should read **> ~100 Ω and climbing** as caps charge.
  Stuck at a few Ω both polarities = real short. Known references: U7 FB → GND ≈ 3 kΩ (R6), U7 FB → 5 V ≈ 22 kΩ (R5).
- **Finding a short:** supply ~1 V / 1 A limit across the shorted rail, feel for the part that warms up.
- **Current session:** supply into P8 at **4.4 V** (briefly 4.0 V by mistake). C11 sits ≈ 3.9 V (backfed through U7).
  The 5 V rail at 4.4 V is below the CAN transceivers' usual 4.5 V minimum (check the TCAN1044 datasheet), so
  **CAN / motors are out of scope** at this voltage. Ethernet runs from 3.3 V / 1.2 V and should be unaffected.
  Supply current should be tens of mA and steady.

---

## 10. Results log

| Date | Step | Result |
|---|---|---|
| 11-10 | Setup | Done: Zephyr + SDK + venv, phyprobe 26 KB, ethtest 166 KB built |
| 11-10 | Board 1 power | 70 mA, then OCP on every power-up; rails ~0 Ω. **Shorted, halted.** |
| 11-10 | Board 1 SWD | `No ACK` unpowered; `Unexpected ACK '0'` powered (SWDIO low); never connected |
| 11-12 | SWD (step 3) | **PASS**: CPUID `411fc272` |
| 11-12 | Flash phyprobe (step 4) | **PASS**: `[flash] done.` |
| 11-12/13 | Link (step 5) | `Ethernet 3: Disconnected, 0 bps` |
| 11-12/13 | UART (step 6) | 0 bytes on COM5 (port open); some runs may have missed the power-cycle; one at 4.0 V |
| 11-13 | Retest at 4.4 V | 120 s capture (port open, DTR off): **0 bytes**; Ethernet 3 `Disconnected`. Whether a power-cycle landed in the window is unconfirmed. |
| 11-13 | Retest at 4.4 V, power-up **confirmed** during capture | **0 bytes** on COM5; Ethernet 3 `Disconnected`. PC side ruled out → board not transmitting on J4-41, or not reaching probe RX. |
| 11-13 | `tools\bringup_watch.ps1` 180 s, 4.4 V, **SWD (D cable) unplugged**, power-cycled during window | UART **0 bytes**; ETH **NO LINK**, 0 rx bytes. SWD-halt ruled out. Laptop port: RTL8153 gigabit, autoneg, EEE/Green off, never received a byte (unproven without a known partner). Next: 24 MHz at U1, TP3 ≈ 3.3 V, TP7 1.8 V, logic analyzer on J4-41, probe UART loopback. |
| 11-13 | Measured: nRESET (J2-10) 3.4 V, TP7 1.80 V, P7 3.42 V | Power + reset OK. |
| 11-13 | SWD debug diagnosis | Every connect after the app was flashed: `FAULT ACK` (DP alive, all memory refused). Pack `DebugPortStart` → `ResetToPark` needs **nRESET** to park the CPU in reset extension (DSU STATUSA.CRSTEXT @ 0x44000100); **Pi Debug Probe has no nRESET**, so it can't. Generic target: both AP ROM tables FAULT, "No cores". Retry loop across a power-cycle (`tools\catch_boot.ps1`, ~120 tries): never caught a window. SWCLK held low through power-on (`tools\hold_swclk_low.py`) then connect: `No ACK` (board likely off then); re-check with board on: back to `FAULT ACK`. **Could not halt the core, read PC/fault regs, or read clock regs.** |
| 11-13 | Scope (Siglent SDS1202X-E) CH1 on U1 OUT (schematic pin 3, net A11_PD1_XIN) | **24.000 MHz, 49.5 % duty, centred 1.65 V** (x1 probe, so the edges look rounded). 24 MHz reference **good**. |
| 11-13 | Scope CH2 on J4-41 (UART TX) | **0 V flat**, no activity. SERCOM0 TX is never configured (it would idle high at ~3.3 V). |
| 11-13 | Reset-park via SW1 + SWCLK held low (attempt 1) | Still `FAULT ACK @ 0x44000100`. Unclear whether SW1 was pressed inside the hold window; retrying. |
| 11-13 | Reset-park via SW1 + SWCLK held low (attempt 2, SW1 pressed during the 40 s hold) | Still `FAULT ACK @ 0x44000100` (14 tries). Not yet verified on the scope: (a) SWCLK (J2-4) really driven low during the hold, (b) SW1 really pulls nRESET (J2-10) low. |
| 11-13 | Reset-park attempt 3, timing confirmed: SW1 held → SWCLK low → SW1 released ~5 s into a 30 s hold → connect | Still `FAULT ACK @ 0x44000100` (15 tries). Timing ruled out. Next: scope CH1 = J2-10 (nRESET), CH2 = J2-4 (SWCLK) during the sequence. |
| 11-13 03:12 | Park attempt 4 with scope (CH1 = J2-10 nRESET, CH2 = J2-4 SWCLK, x1, 5 s/div single, trigger CH1 falling 1.5 V) | Scope **triggered on the SW1 press**, so nRESET did fall below 1.5 V. SWCLK hold 03:12:38.9 → 03:13:23.8 (45 s); hold script exit → connect start **71 ms**, plus pyOCD start-up (~1 s, SWCLK released high/idle in that gap). Connect: `FAULT ACK @ 0x44000100` (13 tries). **Capture lost:** AUTOSET was pressed on the scope front panel before the waveform was read (screen shows 5 µs/div, CH1 5 mV/div), so SWCLK-low through the release is **not verified** on the scope. `tools\scope_shots\02_park_nreset_swclk.png` is the post-AUTOSET screen, not the park capture. |

| 11-17 | Boot test, **no debugger at power-on** (D cable unplugged at probe, 4.4 V / 0.50 A CC, OCP off). `tools\bringup_watch.ps1 -Seconds 120`, 18:44:49-18:46:49 | UART **0 bytes**; Ethernet 3 `Disconnected 0 bps`, never linked; rx **0** bytes. Supply current and D6 (PB31) state **not reported** this run. Same silence as 11-13. |
| 11-17 | UART-only check, board already powered (COM5, DTR off, 15 s) | **0 bytes.** Probe side OK: `USB\VID_2E8A&PID_000C`, CMSIS-DAP v2 + `USB Serial Device (COM5)` both Status OK; port opens at 115200 8N1. The PC-to-probe link is fine; nothing arrives from the board. Did not measure J4-41 this run. |
| 11-17 | D cable plugged in after boot, board powered; read-only attach: (A) pack target `connect_mode=attach` | `FAULT ACK` in `DebugPortStart` @ 0x44000100. |
| 11-17 | (B) pack target, attach, `disabled_sequences=DebugPortStart` | AHB-AP#0 ROM table @0x44001fd0 and AP#1 @0xe00fffd0 `FAULT ACK`; "No cores were discovered". |
| 11-17 | (C) generic `-t cortex_m`, attach | Same as B. **Could not read** PC/LR/xPSR, CFSR/HFSR, OSCCTRL_STATUS, XOSCCTRLA, PLL0CTRL, GCLK_GENCTRL[0..2], SUPC_STATUS. Nothing halted, reset, erased or flashed. |
| 11-17 | Software prep (no board): `clockdiag` overlay rewritten to `&gclkgen { gclkgen0/1/2 {...}; }` with `gclkgen-src = "dfll48m"` + `&cpu0 { clock-frequency = <48000000>; }` | **Builds** (22008 B FLASH). Generated `zephyr.dts` shows `dfll48m` on gclkgen0/1/2 and CPU 0x2dc6c00 (48 MHz). Not flashed (needs a debugger that can get in). |
| 11-17 | Known-good bringup: `git worktree add ..\megacan-known-good 601ee9f` (2026-09-24 "Everything so far", last commit before the 09-28 merge). Working tree untouched. | **Builds** (38548 B): `C:\Users\jonny\Projects\GIGE\CODE\megacan-known-good\app\build\zephyr\zephyr.hex`. Not flashed. |
| 11-17 20:00 | **Manual cold-plug park (jumper).** Supply OFF; J2-4 (SWCLK) lead jumpered to GND at the Dupont joint, J2-2 (SWDIO) grabber on but wire unconnected (D unplugged), J2-10 nothing, J2-19 GND, UART on J4. 4.4 V / 0.50 A CC on P8. `bringup_watch.ps1 -Seconds 60` (first start failed: COM5 was re-enumerating; restarted OK), then supply ON | UART **0 bytes**, Ethernet 3 `Disconnected`, rx 0 (what a parked chip would also give). Supply current **not reported**, so parked vs. normally booted is unconfirmed. |
| 11-17 20:0x | Then SC off GND onto the probe's orange wire, D plugged in, board left powered, connect with pack target (normal mode, no attach) reading PC/LR/xPSR, CFSR/HFSR, OSCCTRL_STATUS, XOSCCTRLA, PLL0CTRL, GCLK_GENCTRL[0..2], SUPC_STATUS | `FAULT ACK` in `DebugPortStart`. **No registers read.** |
| 11-17 20:0x | Retry with `-O pack.debug_sequences.disabled_sequences=DebugPortStart` | AHB-AP#0 ROM table @0x44001fd0 and AP#1 @0xe00fffd0 `FAULT ACK`; "No cores were discovered". **Stopped here as planned.** Nothing flashed, so `clockdiag` is still unflashed. Next: an nRESET probe (PICkit 5 / J-Link / Atmel-ICE) on J2-10. |
| 11-17 20:18 | **`flash.py` (normal path, known-good hex `..\megacan-known-good\app\build\zephyr\zephyr.hex`, 108516 B) in a retry loop** (`flash_retry.ps1`, new attempt every ~3 s, ~70 attempts), board powered at 5.0 V then 4.4 V, UART unplugged, D attached | Never connected. `No ACK` while D was unplugged or the board was off; `FAULT ACK @ 0x44000100` (`DebugPortStart`) the moment the board powered up with D attached. Nothing programmed. |
| 11-17 20:19-20:25 | Power-cycles **with D attached** (3 s off, then 30 s off) at 5.0 V and 4.4 V | **0.029 A every time**, STAT LED (D6) off, then `FAULT ACK` from power-up on. Off-time ruled out (30 s off gave the same). Before one cycle the board sat at 0.164 A (4.4 V, UART unplugged, loop polling) and also returned `FAULT ACK`. **Observation:** D attached at power-up -> 0.029 A (README's ROM BKPT hand-off? app never runs, PHY held in reset; inference, unproven). D unplugged (11-13) -> about 0.15-0.17 A and a silent UART. |
| 11-17 20:26 | Read-only attach variants in the 0.029 A state: (A) pack target attach, (B) attach + `DebugPortStart` disabled, (C) generic `cortex_m` attach | A: `FAULT ACK @ 0x44000100`. B and C: AP#0/AP#1 ROM tables `FAULT ACK`, "No cores were discovered". Same as before. Nothing halted, reset, erased or flashed. **Stopped.** Next: nRESET probe on J2-10 (PICkit 5 / J-Link / Atmel-ICE). |
| 11-17 20:31 | Retry after reseating J2-4 (SWCLK) and J2-GND grabbers; board at 0.029 A, D attached; `flash.py` retry loop, 60 s (21 attempts) | All 21: `FAULT ACK @ 0x44000100` (`DebugPortStart`). Not `No ACK`, so SWD wiring was already good (DP answers). No change. |

---

## 11. Debug + clock research (2026-11-13)

### 11.1 Why SWD fails since the app was flashed

From the DFP (`Microchip.PIC32CZ-CA80_DFP.pdsc`), pyOCD's connect runs `DebugPortStart`, which calls `ResetToPark`:

- **`ResetExtension`:** drives **nRESET low**, holds **SWCLK low**, then releases nRESET. Reset released with SWCLK low parks the CPU in **CPU reset extension** (`DSU STATUSA.CRSTEXT`) before the boot ROM launches the app.
- **`ExitResetExtension`:** reads `DSU_STATUSA` @ **0x44000100**, clears CRSTEXT, writes `DEBUGGER_CMD_EXIT` to `DSU_BCC0`, waits for `BOOTOK` in `BCC1`, then halts the core.

**The Raspberry Pi Debug Probe has no nRESET line**, so the park never happens. A running app plus a stalled bus (11.3) gives **FAULT ACK on every access** (DSU, both AP ROM tables, even `0xE000ED00`).

What was tried:

| Attempt | Result |
|---|---|
| pack target, 2 MHz → 10 kHz | FAULT ACK in DebugPortStart @ 0x44000100 |
| `connect_mode=attach` | same |
| `pack.debug_sequences.disabled_sequences=DebugPortStart` | AP#0 ROM table @0x44001fd0 and AP#1 @0xe00fffd0 FAULT, "No cores were discovered" |
| generic `cortex_m` target | same |
| retry loop across a power-cycle (`tools\catch_boot.ps1`, ~120 tries, ~1/s) | went straight from `No ACK` (board off) to `FAULT ACK`; no window caught |
| SWCLK held low through power-on (`tools\hold_swclk_low.py`) | `No ACK` (board was likely off during that run); untested |
| SWCLK held low + SW1 (nRESET) press/release, attempt 1 | FAULT ACK; SW1 timing unconfirmed |

Real fix: a probe **with nRESET wired to J2-10** (PICkit 5 / J-Link / Atmel-ICE), or the SW1 manual park.

### 11.2 Board clock config vs Curiosity Ultra

| | `mega_can` | `pic32cz_ca80_cult` |
|---|---|---|
| XOSC | **24 MHz external clock** (`xosc-xtal-en = 0`) | **12 MHz crystal** (`xosc-xtal-en = 1`) |
| DPLL0 REFDIV | 4 → PFD 6 MHz | 2 → PFD 6 MHz |
| DPLL0 FBDIV | 160 → VCO 960 MHz | 160 → VCO 960 MHz |
| OUTDIV (clkout0) | 4 → 240 MHz | 4 → 240 MHz |
| BWSEL | 4–10 MHz | 4–10 MHz |
| GCLK0 / GCLK1 | pll0-clkout0 /1 / /5 (48 MHz SERCOM) | pll0-clkout0 /1 / /6 |

Same PLL operating point as the known-good vendor board; only the reference differs (24/4 vs 12/2).
The board comment gives PFD 4–48 MHz and VCO 800–1600 MHz; that is **not yet checked against the datasheet**.
No flash wait-state code exists in the SoC layer for either board.

### 11.3 Driver bug: GCLK0 can switch to a dead DPLL0 (`drivers/clock_control/clock_control_mchp_pic32cz_ca.c`)

- `clock_on_dpll_out()`: **line 346** sets `gclkgen_src_on_status |= DPLL0_CLKOUT0` **before** `clock_on_dpll()` (which waits up to 1 s for `PLL0LOCK`, line 319). On timeout it returns `-ETIMEDOUT`, but the flag is already set.
- If **XOSCRDY** never sets (line 1367), `clock_dpll_init()` skips (source off, line 1520), so the DPLL is never requested. `clock_on_dpll_out()` then returns 0 without enabling the PLL, and **line 1635** marks the output on.
- If **SUPC.ADDVREGRDY** times out (line 1572), the DPLL request is never set: same result.
- `clock_mchp_init()` runs GCLKGEN → DFLL → DPLL → DPLL_OUT **three times** (line 1957). On pass 2, `clock_gclkgen_init()` sees the source flagged on (line 1718) and writes **`GENCTRL[0].SRC = DPLL0_CLKOUT0`** (line 1749): **the CPU and bus clock stop.**
- **Any one** of XOSCRDY / ADDVREGRDY / PLL0LOCK failing → total stall, not a fallback to the 48 MHz DFLL. That matches FAULT ACK on all memory plus a silent UART.
- Also: `clock_mclkdomain_init()` has the `MCLK_CLKDIV` write commented out ("system halts if we program MCLK_CLKDIV"); dividers stay at reset (same on both boards).

Since the 24 MHz is present at XIN, the likely failing step is **XOSCRDY in external-clock mode** or **ADDVREGRDY** (the additional regulator may depend on board supply pins that differ from the Curiosity Ultra).

### 11.4 Registers to read once a debugger gets in (read before anything else, don't erase)

| Address | Register | Look at |
|---|---|---|
| PC, LR, xPSR | core | where it's stuck (`clock_mchp_init` 0x080022c4, `clock_on_dpll` 0x08001c28, `z_arm_fault` 0x08001038) |
| 0xE000ED28 / 2C / 34 / 38 | CFSR / HFSR / MMFAR / BFAR | fault? |
| 0x44040010 | OSCCTRL_STATUS | bit0 XOSCRDY, bit1 XOSCFAIL, bit8 DFLLRDY, bit24 PLL0LOCK |
| 0x44040014 | XOSCCTRLA | ENABLE (bit1), XTALEN |
| 0x44040040 | PLL0CTRL | ENABLE, REFSEL, BWSEL |
| 0x44050020 / 24 / 28 | GCLK_GENCTRL[0..2] | SRC = bits 3:0 (is GEN0 on DPLL0?) |
| 0x4405200C / 10 | MCLK_CLKDIV0 / 1 | dividers |
| SUPC (base 0x44020000) | SUPC_STATUS | ADDVREGRDY |

### 11.5 Proposed fixes

1. **Diagnostic build:** in an overlay, set `gclkgen0` and `gclkgen1` `gclkgen-src = "dfll48m"`. The CPU stays on the 48 MHz DFLL, the UART comes up, and the app prints `OSCCTRL_STATUS` / `SUPC_STATUS`.
2. **Driver fix:** set the `DPLL0_CLKOUT0` "on" flag only after `clock_on_dpll()` returns 0, and before writing `GENCTRL[0]` check `OSCCTRL_STATUS.PLL0LOCK` directly.
3. Both need flash access, which needs the debugger park (11.1) to work first.

### 11.6 Tools

| File | Purpose |
|---|---|
| `tools\bringup_watch.ps1` | COM5 + Ethernet 3 watcher with GIGABIT / 100 Mbps / NO LINK summary |
| `tools\catch_boot.ps1` | retry SWD connect; on success dump core, fault and clock registers |
| `tools\hold_swclk_low.py` | hold SWCLK low (stands in for the missing nRESET); press/release SW1 or power-cycle during it |
| `tools\scope.py` | Siglent over USB (WinUSB via Zadig, venv `C:\zephyr\.scope-venv`): `idn`, `clock`, `uart` |
| `tools\scope_shots\` | screenshots: `01_pad4_24MHz_x1_20ns.png` (24 MHz at U1 OUT) |

Scope note: the probes were on **x1**. Set the scope channel to match (`C1:ATTN 1`), or switch the probes to x10 for a clean 24 MHz edge.

---

## 12. End of session: 2026-11-13 (bench closed)

### Where it stands

| Area | Status |
|---|---|
| Power | **OK.** 4.0–4.4 V into P8. P7 3.3 V = 3.42 V, TP7 1.8 V = 1.80 V, nRESET (J2-10) = 3.4 V released. |
| Supply current | **~0.15 A steady at 4.0–4.4 V is normal** with the PHY out of reset; **29 mA was the PHY held in reset**. |
| 24 MHz MCU reference (U1 OUT, pin 3, net A11_PD1_XIN) | **OK.** 24.000 MHz, 49.5 % duty, centred 1.65 V (scope, x1 probe). `tools\scope_shots\01_pad4_24MHz_x1_20ns.png` |
| Firmware | phyprobe flashed 11-12 (`[flash] done.`). **Never seen running.** |
| UART (J4-41) | **0 V, no activity**, every boot. SERCOM0 TX never configured. |
| Ethernet | `Ethernet 3: Disconnected, 0 bps`. Laptop port unproven against a known-good partner. |
| SWD | `FAULT ACK` on every access since the app was flashed. Could not halt or read anything. |
| SW1 → nRESET | **Works:** the scope triggered on nRESET falling < 1.5 V when SW1 was pressed (park attempt 4). |
| Reset-park (SWCLK low + SW1 release) | **Failed 4×**, timing confirmed. SWCLK-low at the pin **not scope-verified** (capture lost to an accidental AUTOSET). |
| U5 (PHY 25 MHz) | **Not measured** (no time). |
| D6 (EXT_STAT_LED, PB31) | The real MCU status LED (see section 7 correction). Not yet observed for activity. |

### Leading theory

The clock driver can switch **GCLK0 (the CPU clock) to DPLL0 without PLL0LOCK** when XOSCRDY, SUPC.ADDVREGRDY or PLL0LOCK
fails (section 11.3). That stops the core and bus, which fits all three symptoms: FAULT ACK on every SWD access, a dead UART, and no PHY bring-up.
The 24 MHz input is present, so the suspect step is **XOSCRDY in external-clock mode** or **ADDVREGRDY**.
The Pi Debug Probe can't recover the chip: it has no nRESET, so the DFP's `ResetToPark` can't run.

### Next session (in order)

1. **Get a debugger with nRESET** (PICkit 5 / J-Link / Atmel-ICE) on J2 incl. **pin 10**. Connect with the normal pack sequence.
2. Once in, **read before erasing:** PC/LR/xPSR, CFSR/HFSR, `OSCCTRL_STATUS` 0x44040010, `XOSCCTRLA` 0x44040014,
   `PLL0CTRL` 0x44040040, `GCLK_GENCTRL[0..2]` 0x44050020/24/28, `SUPC_STATUS` 0x4402000C (table in 11.4).
3. **Flash `clockdiag/`** (all GCLKs on the 48 MHz DFLL, prints the clock/SUPC registers every 2 s, blinks D6 at 2 Hz).
   Source is written but **not built yet**: the one background build attempt **failed** (exit 1), and the error was not looked at. Rebuild and read the error first:
   `west build -p always -b mega_can <repo>\clockdiag -d <repo>\clockdiag\build` (from `C:\zephyr`).
   Check `clockdiag\build\zephyr\zephyr.dts` shows `gclkgen-src = "dfll48m"` for gclkgen0/1/2.
4. From the clockdiag output, fix the failing step, then apply the driver fix (11.5) and go back to phyprobe → ethtest.
5. Optional, if staying with the Pi probe: redo the park capture (CH1 = J2-10, CH2 = J2-4, **don't touch the scope**)
   to confirm SWCLK is really low at the pin.
6. Measure **U5 output** (25 MHz expected) → `03_U5_25MHz.png`.
7. Prove the laptop Ethernet port on a router (expect `Up 1 Gbps`).

### Bench notes

- **Supply output OFF before removing any grabbers.**
- Scope probes were on **x1**; set `Cn:ATTN 1` (or switch the probes to x10 and set 10).
- Scope control: `C:\zephyr\.scope-venv\Scripts\python.exe tools\scope.py idn|clock|uart` (WinUSB driver via Zadig is installed).

### Paste-ready summary for the other chat

> MEGA-CAN bring-up, 2026-11-13: power is good (3.42 V / 1.80 V, nRESET released, ~0.15 A at 4.4 V, which is normal with the PHY out of reset) and the 24 MHz MCU reference at U1 OUT measures 24.000 MHz / 49.5 % duty. phyprobe was flashed on 11-12, but since then the board never prints on UART (J4-41 sits at 0 V), Ethernet never links, and every SWD access returns FAULT ACK, including the System Control Space. That points to the core and bus clock being stopped, not a normal crash. The likely cause is a Zephyr PIC32CZ clock-driver bug: `clock_on_dpll_out()` flags DPLL0_CLKOUT0 as "on" before (or without) PLL0LOCK, so on the second init pass `GENCTRL[0]` is switched to a dead DPLL0 whenever XOSCRDY, ADDVREGRDY or PLL0LOCK fails. The Raspberry Pi Debug Probe can't recover the chip: it has no nRESET, so the DFP's ResetToPark (reset-extension park) can't run. Four manual parks (SW1 + SWCLK held low) all still gave FAULT ACK. SW1 does pull nRESET low (confirmed on the scope), but SWCLK at the pin wasn't scope-verified because the capture was lost. Next: an nRESET-capable probe (PICkit 5 / J-Link / Atmel-ICE), read OSCCTRL_STATUS/SUPC_STATUS/GENCTRL before erasing, then flash `clockdiag/` (all GCLKs on the DFLL48M; prints the clock registers; blinks D6 = PB31, which is the real status LED). U5 25 MHz is not yet measured. Full details in BRINGUP_SESSION_NOTES.md sections 11 and 12.
