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
$p.DtrEnable = $true   # MUST be true: the Pi Debug Probe drops UART data unless DTR is asserted (found 2026-11-18)
$p.Open()
$p.IsOpen                                   # must print True
$end = (Get-Date).AddSeconds(60); $buf = ""
while ((Get-Date) -lt $end) { $buf += $p.ReadExisting(); Start-Sleep -Milliseconds 200 }   # power-cycle during this
$p.Close(); $buf
```

**Best way: the watcher (UART + Ethernet link together, timestamped, with a summary):**
```powershell
powershell -ExecutionPolicy Bypass -File bench\bringup_watch.ps1 -Seconds 180   # start it, THEN power-cycle
```
Summary ends with `RESULT: GIGABIT link` / `100 Mbps link` / `NO LINK`, the PHY's MDIO address,
and `ETH rx bytes (delta)` (> 0 = the laptop port heard the board). Log: `bench\bringup_watch.log`.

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
| 11-13 | `bench\bringup_watch.ps1` 180 s, 4.4 V, **SWD (D cable) unplugged**, power-cycled during window | UART **0 bytes**; ETH **NO LINK**, 0 rx bytes. SWD-halt ruled out. Laptop port: RTL8153 gigabit, autoneg, EEE/Green off, never received a byte (unproven without a known partner). Next: 24 MHz at U1, TP3 ≈ 3.3 V, TP7 1.8 V, logic analyzer on J4-41, probe UART loopback. |
| 11-13 | Measured: nRESET (J2-10) 3.4 V, TP7 1.80 V, P7 3.42 V | Power + reset OK. |
| 11-13 | SWD debug diagnosis | Every connect after the app was flashed: `FAULT ACK` (DP alive, all memory refused). Pack `DebugPortStart` → `ResetToPark` needs **nRESET** to park the CPU in reset extension (DSU STATUSA.CRSTEXT @ 0x44000100); **Pi Debug Probe has no nRESET**, so it can't. Generic target: both AP ROM tables FAULT, "No cores". Retry loop across a power-cycle (`bench\catch_boot.ps1`, ~120 tries): never caught a window. SWCLK held low through power-on (`bench\hold_swclk_low.py`) then connect: `No ACK` (board likely off then); re-check with board on: back to `FAULT ACK`. **Could not halt the core, read PC/fault regs, or read clock regs.** |
| 11-13 | Scope (Siglent SDS1202X-E) CH1 on U1 OUT (schematic pin 3, net A11_PD1_XIN) | **24.000 MHz, 49.5 % duty, centred 1.65 V** (x1 probe, so the edges look rounded). 24 MHz reference **good**. |
| 11-13 | Scope CH2 on J4-41 (UART TX) | **0 V flat**, no activity. SERCOM0 TX is never configured (it would idle high at ~3.3 V). |
| 11-13 | Reset-park via SW1 + SWCLK held low (attempt 1) | Still `FAULT ACK @ 0x44000100`. Unclear whether SW1 was pressed inside the hold window; retrying. |
| 11-13 | Reset-park via SW1 + SWCLK held low (attempt 2, SW1 pressed during the 40 s hold) | Still `FAULT ACK @ 0x44000100` (14 tries). Not yet verified on the scope: (a) SWCLK (J2-4) really driven low during the hold, (b) SW1 really pulls nRESET (J2-10) low. |
| 11-13 | Reset-park attempt 3, timing confirmed: SW1 held → SWCLK low → SW1 released ~5 s into a 30 s hold → connect | Still `FAULT ACK @ 0x44000100` (15 tries). Timing ruled out. Next: scope CH1 = J2-10 (nRESET), CH2 = J2-4 (SWCLK) during the sequence. |
| 11-13 03:12 | Park attempt 4 with scope (CH1 = J2-10 nRESET, CH2 = J2-4 SWCLK, x1, 5 s/div single, trigger CH1 falling 1.5 V) | Scope **triggered on the SW1 press**, so nRESET did fall below 1.5 V. SWCLK hold 03:12:38.9 → 03:13:23.8 (45 s); hold script exit → connect start **71 ms**, plus pyOCD start-up (~1 s, SWCLK released high/idle in that gap). Connect: `FAULT ACK @ 0x44000100` (13 tries). **Capture lost:** AUTOSET was pressed on the scope front panel before the waveform was read (screen shows 5 µs/div, CH1 5 mV/div), so SWCLK-low through the release is **not verified** on the scope. `bench\scope_shots\02_park_nreset_swclk.png` is the post-AUTOSET screen, not the park capture. |

| 11-17 | Boot test, **no debugger at power-on** (D cable unplugged at probe, 4.4 V / 0.50 A CC, OCP off). `bench\bringup_watch.ps1 -Seconds 120`, 18:44:49-18:46:49 | UART **0 bytes**; Ethernet 3 `Disconnected 0 bps`, never linked; rx **0** bytes. Supply current and D6 (PB31) state **not reported** this run. Same silence as 11-13. |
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
| 11-17 23:06 | **Debug-port status read** (`bench\dpstat.py`, read-only, no memory access), D + UART attached, board powered, plus `bringup_watch.ps1 -Seconds 75` running | **DP fully alive:** DPIDR `0x6ba02477`; after PWRUPREQ both `CDBGPWRUPACK` and `CSYSPWRUPACK` = 1; no sticky errors; AP#0 and AP#1 IDR both `0x84770001` (AHB MEM-APs, readable); TARGETID `0x09200053` (designer 0x29 = Microchip, part 0x9200; not found in the DFP pdsc, so not mapped to CA80 vs CA90). So only actual bus transactions fail (`FAULT ACK`), not the debug link: the system bus returns an error response, which fits access being blocked (boot-ROM debug gating / protected state) better than a hung clock (inference). Watcher: UART **0 bytes** in 75 s with D attached at power-up, ETH NO LINK. Supply current this run not reported. |
| 11-17 23:16 | **SW1 held from power-on** (D attached), `bench\dsu_read.py`: raw AHB-AP reads of DSU/BCC/FCW/CPUID/DHCSR on AP0 and AP1 | All `FAULT`. CTRL/STAT `0xd0000000/40`: **DBGACK = 0** (debug domain not acknowledged) while held. Holding reset during the connect cannot work; the DFP connects *after* releasing reset. |
| 11-17 23:19 | **DFP ResetExtension emulated with SW1** (`bench\coldplug.py`): hold SW1, 4 x SWCLK pulses, SWCLK left low, release SW1 on the beeps, then connect | The script's own reads still faulted (50 ms wait). A follow-up read with the DFP's CTRL/STAT value `0x50000F00` and DBGACK=1 succeeded: **DSU_STATUSA = `0x000F0F00` (CRSTEXT bits 0x300 set, BREXT set): CPU parked in reset extension.** The chip stays parked until the next reset or power-cycle. |
| 11-17 23:21 | **`bench\park_flash.py` (one session, halt connect):** read registers, then program the known-good bringup hex (`601ee9f`) | **CONNECTED, core HALTED.** PC `0x040070b6`, LR `0x04007099`, xPSR `0x21000000`, SP `0x200001f8` (boot-ROM region). CFSR/HFSR `0`. OSCCTRL_STATUS `0x00000100` (DFLLRDY only: XOSCRDY=0, PLL0LOCK=0), XOSCCTRLA `0x00000d00`, PLL0CTRL `0`, GCLK_GENCTRL0 `0x00000105` (SRC=DFLL48M, enabled), GENCTRL1/2 `0`, SUPC_STATUS `0x00000060`, DSU_STATUSA `0x000f0e00`, DSU_DAL `0xfe` (DAL = 2). These are the **boot-ROM/park state, not the hang state.** `[flash] done.` for `..\megacan-known-good\app\build\zephyr\zephyr.hex`. First successful flash since 11-12. |
| 11-17 23:23 | **Boot test of the freshly flashed known-good bringup** (`601ee9f`, Om's pre-09-28 code): supply OFF, D unplugged at probe, UART on J4 (41/47, GND on 49), `bringup_watch.ps1 -Seconds 120`, power on at 4.4 V | **Does not run.** STAT LED (D6) not blinking (LED itself checked: polarity OK). UART **0 bytes**, ETH NO LINK. So the 09-28 changes (CAN1-4 clock nodes, RAM move) are **not the (only) cause**: old and new code both fail. Supply current not reported. Open: flash contents not read back / verified. |
| 11-17 23:30 | `bench\park_flash.py` gained a **read-back verify** | **[verify] FAIL: 27611 of 38548 bytes differ, first at 0x08001000** (rows 0-3, the first 4 KiB, match). Reads stable (two reads identical). Every differing byte is the wanted byte with **extra bits cleared** (33792/33792 bytes are 1->0-only changes; half are 0x00): new data was programmed over old data **without a working erase**. |
| 11-17 23:35 | `bench\flash_map.py`, `flash_who.py`, `erase_test.py` (read-only / one test erase) | Flash does not match phyprobe, known-good or clockdiag. **ROOT CAUSE: pyOCD's flash region for the boot flash is `sector 0x20000` (one 128 KiB sector), but the chip erases 4 KiB per command** (a test erase of 0x08001000 cleared exactly 0x1000-0x1FFF; 0x2000 untouched). So `flash.py`'s sector erase only ever clears the first 4 KiB and the rest is programmed over old data. The first flash on a blank chip (11-12) was fine; **every flash after that was corrupt**. The DFP's `FlashEraseChip` also fails on Windows: it writes `\key.bin` (drive root) -> `PermissionError`. |
| 11-17 23:40 | `park_flash.py` now erases every 4 KiB block itself, checks 0xFF, then programs and verifies the known-good hex | **[erase] all 0xFF; [verify] PASS: 38548 bytes checked, 0 differ.** Reset vector 0x08001839, initial SP 0x20001360. |
| 11-17 | **CORRECTION** | The 23:23 conclusion "known-good bringup also fails, so the 09-28 changes are not the cause" is **INVALID**: that image was corrupt in flash. The §11/§12 clock-driver theory is **not refuted** by this: the 11-12/13 silence came from the first `phyprobe` flash (onto a blank chip, probably correct but never verified), so it remains plausible and unproven. The old `flash.py` must not be used on this chip. |
| 11-17 | **Tooling hardened + moved** (no board): `flash.py` rewritten (preflight on the hex, 4 KiB block erase, read-back verify, vector-table sanity, classified errors, exit codes 2-9); `bench\coldplug.py` rewritten (waits for DBGACK like the DFP, prints PARKED / NOT PARKED); shared `bench\mcdbg.py`; `bench\test_mcdbg.py`; scripts moved `tools\` -> **`bench\`** because `/tools` is gitignored (west workspace) so they were never tracked | Offline: `python bench\test_mcdbg.py` **4/4 PASS** (every captured error string maps to the right exit code; bad/empty/out-of-range/missing hex refused). Hardware: `flash.py nope.hex` -> exit 5 with fix text (OK); `flash.py` with the board not answering -> `No ACK`, exit 3, correct diagnosis (OK). **Not yet re-run on hardware: the success path and the `FAULT ACK` path of the rewritten `flash.py`/`coldplug.py`** (same logic as the earlier passing `park_flash.py` + `coldplug.py`). New docs: `FLASHING_AND_DEBUG_GUIDE.md`. |
| 11-17 23:47 | **Debug attach to the RUNNING verified known-good app (Om's flow: boot, then connect), read-only** (J2 + UART on J4 connected, board on at about 0.06 A, nothing power-cycled) | **Memory access WORKS** (no FAULT): CPUID `0x411fc272`, DHCSR sleeping (idle WFI), DSU_BCC1 `0x4` (BOOTOK), DAL `0xfe`. **Clocks fully up:** OSCCTRL_STATUS `0x01000001` (XOSCRDY=1, **PLL0LOCK=1**), XOSCCTRLA `0x2`, PLL0CTRL `0x102`, GCLK_GENCTRL0/1/2 `0x00010106 / 0x00050106 / 0x00030106` (all from DPLL0, dividers 1/5/3 as in the .dts), CFSR/HFSR `0`, SysTick enabled and counting. **SERCOM0 configured and has transmitted:** CTRLA `0x60300086` (ENABLE, USART internal clock, RXPO=3), CTRLB `0x00030000`, BAUD `0xf62b` (about 115219 baud at 48 MHz), INTFLAG `0x03` (TXC set), PC0 = peripheral function D, reads HIGH. PB31 (D6) DIR=output, OUT=0 on 6 samples over 3 s. UART watcher (started after boot): 0 bytes in 25-30 s. Supply about 0.058-0.066 A (a third current state). |
| 11-17 | **Interpretation of the 23:47 reads** | The verified known-good app **runs**: PLL locked at 240 MHz, kernel tick alive, no faults, UART configured and transmitting. **The clock-driver stall theory (§11.3/§12) is REFUTED for this image on this board.** The earlier "silent UART / dark LED" is explained by the app: it prints the banner and test results at boot and every ~64 loop iterations, and toggles D6 **only when the can0<->can5 loopback passes** (needs the bridge wire); the watchers started after boot. **Still open:** (a) a boot capture with the watcher started BEFORE power-on, D unplugged, on the verified image; (b) the 11-12/13 `phyprobe` silence (that image was never read back). |
| 11-18 00:02 | **`bench\uart_inject.py`**: attached debug to the running chip (Om's flow) and wrote 8 lines (192 bytes) into SERCOM0 DATA while `bringup_watch.ps1` listened on COM5; supply 4.4 V, UART cable on J4 (probe RX = J4-41, TX = J4-47, GND = J4-49) | **The chip transmits: DRE was ready for every byte (0 stuck), INTFLAG normal (`0x03`) before and after. COM5 received 0 bytes.** So the TX path from PC0/J4-41 to the PC is broken **outside the chip**: probe RX not actually on J4-41, wrong probe socket/cable, missing GND, or a probe-side fault. Two earlier boot captures with an SW1 tap (00:00, beeps) also read 0 bytes. The app's own output is therefore still unseen. |
| 11-18 00:08 | **Same UART injection, watcher now asserts DTR** (`$p.DtrEnable = $true`), D attached, board running the verified known-good bringup at 4.4 V, UART cable unchanged | **2550 bytes received.** The 5 injected lines `MEGA-CAN UART TEST n/5` arrived, interleaved with the app's own output: `CAN: can0->can5 FAILED (-116)` / `can5->can0 FAILED (-116)` (-116 = timeout) about every 0.5 s, and the periodic report `CAN: pass=0 fail=65 ... can0: error-passive (tx_err=128) can5: error-passive`. **ROOT CAUSE OF THE "SILENT UART": the Pi Debug Probe's UART bridge drops received data unless the host asserts DTR, and every watcher forced DTR off** (PuTTY asserts it by default). The wiring, the probe and the chip were fine all along. The CAN failures are expected at 4.4 V (TCAN1044 below its minimum supply) and without the can0<->can5 bridge wire. |
| 11-18 | **CORRECTION to every earlier "UART 0 bytes" row** (11-12, 11-13 x5, 11-17 x7) | All of those used `DtrEnable = $false` and are **not evidence** that the app was silent or the chip stalled. The `phyprobe` flashed on 11-12 may have been running and printing the whole time; its output was being dropped by the probe. Re-test `phyprobe` with DTR on (and a verified flash) before concluding anything about it. |
| 11-18 00:13 | Park attempt for the `phyprobe` flash (`bench\coldplug.py 12 10`, SW1 held in the lead-in) | **Exit 3: no answer from the chip after the park sequence (No ACK).** The app was still running (UART showed `CAN ... FAILED -116` lines with DTR on) and `bench\dpstat.py` also read `No ACK`, so the SWD link itself had dropped: the D plug at the probe had worked loose. The park never took effect (the chip never reset). The new error message pointed at "D cable off / SD-SC loose", which was right. |
| 11-18 00:24 | Unplugged and replugged **D at the probe end only** (board ON, no board-side changes), then `bench\dpstat.py` + `bench\dsu_read.py` | **Link restored:** DPIDR `0x6ba02477`, DBGACK+SYSACK, AP0 IDR `0x84770001`, memory readable (CPUID `0x411fc272`, DSU_STATUSA `0x000e0e00`, DHCSR `0x02050000` = sleeping). Lesson: on SWD `No ACK` with the board on, replug D at the probe first. |
| 11-18 00:27 | **`flash.py phyprobe\build\zephyr\zephyr.hex --regs` DIRECTLY on the running chip: no park, no SW1.** Board running the known-good app, D attached after boot, UART connected (DTR on elsewhere), 4.4 V | **PASS, exit 0.** Connected and halted the core on the first try (PC `0x0800619e` inside the app, SP `0x20000f40`); registers as in the 23:47 read (OSCCTRL_STATUS `0x01000001`, GENCTRL0/1/2 `0x00010106/0x00050106/0x00030106`, CFSR/HFSR 0). `[erase] 0x08000000-0x08007000 in 4 KiB blocks: all 0xFF`; programmed; **`[verify] PASS: 26372 bytes`**; vectors plausible (SP `0x20021050`, reset `0x08001249`). **So: with a healthy running app, normal flashing works with D attached after boot; the SW1 park (`bench\coldplug.py`) is only needed when the chip answers FAULT ACK (no app, crashed, or corrupt).** |
| 11-18 00:28 | **`phyprobe` flashed + verified (00:27), first run.** Supply OFF, D unplugged, power on at 4.4 V, `bringup_watch.ps1` (DTR on) started before power-on, Ethernet cable J9 <-> "Ethernet 3". User saw the **STAT LED blinking**. | Watcher got **0 bytes and ETH Disconnected** (the cold-boot text was NOT captured; unexplained, see guide section 5). |
| 11-18 00:30 | **Same image, boot capture via a quick SW1 tap** (watcher DTR on, started first, D unplugged) | **410 bytes received:** `*** Booting Zephyr OS build v4.4.0-14515-g7995e8b50b61 ***`, `mega_can KSZ9031 PHY probe`, `PHY straps while in reset: MODE0=1 MODE1=0 MODE2=0 MODE3=0 CLK125_EN=0 PHYAD2=0`, `MDIO scan (addresses 0-31):`, **`FAIL: every read was 0xFFFF = nobody drove MDIO.`** (its hint: check PHY power VCC_ETH_P3V3 + core rails, 25 MHz osc on PHY XI pin 61, RESET_N high pin 56, MDC/MDIO continuity PA3/PA4). The slow LED blink is `phyprobe`'s "no PHY found" loop. Laptop "Ethernet 3": Disconnected, 0 rx bytes. **Software path is good (flash, boot, UART, GPIO, bit-banged MDIO runs); the KSZ9031 does not answer.** At 4.4 V the PHY rails are regulated (3.42 V / 1.2 V LDO), so input voltage is not the explanation. Next: meter on TP6, TP8, RESET_N, U5 OUT. |
| 11-18 00:35 | **PHY power meter check** (board running `phyprobe`, 4.4 V, D unplugged) | TP6 (ETH 3.3 V) **3.4 V** (OK). **TP8 (ETH 1.2 V) read "1.8 V"**: NOT the expected ~1.2 V, and on 11-12 TP8 read 1.2 V (GIGE_V2_BASE.md), so either TP7 (MCU 1.8 V) was probed by mistake or the rail changed; **unconfirmed, re-measure TP7 and TP8 one after the other**. RESET_N (R56/C106, PHY pin 56) **3.4 V** (released, OK). U5 OUT: not measurable (pad under the part); the side of the part read 3.4 V (probably a VCC pad; inconclusive). Board then powered OFF. |
| 11-18 00:40 | **PHY power re-check + datasheet research** (KSZ9031MNX DS00002096E, `GIGE-PHY.pdf`, text extracted with pypdf) | User confirmed **TP8 = 1.2 V** (the "1.8 V" was a slip). So TP6 3.4 V, TP8 1.2 V, RESET_N 3.4 V: **PHY power and reset are fine.** Datasheet facts that matter: (1) **straps are latched at power-up/reset** (p12); MODE[3:0] = pins 39/41/43/44 (RXD3..RXD0) and **only `0001` = GMII/MII is valid; `0100` = NAND-tree test mode and `0111` = chip power-down (MDIO off); the rest are "reserved - not used"**; the datasheet says to add external pull-up/pull-down resistors when the MAC pins may be driven during reset (this board has none); (2) PHY address is 0-7 (frame `00AAA`), so the 0-31 scan cannot miss it; (3) XI needs a **>= 2.5 V p-p** 25 MHz swing (p64), XO left NC for an oscillator; (4) reset timing (p60): supplies stable >= 10 ms before reset release, strap setup/hold 5 ns, wait >= 100 us after release before MDIO, >= 150 ms off-to-on with supplies below 0.4 V; the datasheet's power-on RC is 10 k / 10 uF, the board has 10 k / 100 nF (about 1 ms). **Remaining suspects for "all 0xFFFF": (a) straps latching a bad MODE (firmware only applies weak MCU pulls, one fixed value, never verified what the PHY latched), (b) the 25 MHz clock from U5 (never measured), (c) MDC/MDIO path.** |
| 11-18 00:55 | **`phyprobe_sweep/` written and built** (new app; `phyprobe/` left untouched as the reference). Re-read the original `phyprobe`: it already reads every strap pin back before releasing reset and printed **no mismatch warning** in the 00:30 run, so the pads really were at MODE `0001` at the latch edge: the "straps latch wrong" theory is **weaker than first stated**. The sweep still tests it systematically (19 strap sets, MDIO scan after each, all 16 MODE values) and adds a **TP1 125 MHz test** (CLK125_EN=1, multimeter DC on TP1: about 1.6 V = PHY clocked and running, steady = not) to split "PHY dead / no clock" from "MDIO path bad". | Build OK: 27416 B FLASH, `flash.py` preflight OK (0x08000000-0x08006b18). **Not yet flashed or run.** |
| 11-18 01:05 | **`phyprobe_sweep` flashed (fast path, D attached after boot): `[verify] PASS`, 27416 B.** Then a **reset tap on SW1 with D STILL ATTACHED**, UART watcher (DTR on), multimeter on TP1 | **The new image booted normally after the SW1 tap** (banner at 01:07:51, 10 s after the capture started, sweep output followed). **CORRECTION (01:15): the user is NOT sure D was still attached for that tap, so "a tap works with D attached" is UNCONFIRMED**; what is confirmed is that a tap starts a freshly flashed image. **Sweep result: 0 of 19 trials answered** (T01-T04 = MODE 0001 with every CLK125_EN/PHYAD2 combination, T05-T19 = every other MODE value incl. NAND-tree 0100 and power-down 0111; trial 1 scanned MDIO addresses 0-31, the rest 0-7; no strap readback mismatch flagged). **Phase 2 (45 s with CLK125_EN=1): MDIO scan every 5 s: no answer.** `RESULT: NO strap combination made the PHY answer on MDIO`. **Straps are ruled out as the cause.** Remaining: 25 MHz clock (U5, XI pin 61), the PHY itself, or the MDC/MDIO path (PA3/PA4 to pins 50/51). **TP1 multimeter reading during phase 2: pending (user to report).** |
| 11-18 01:12 | **TP1 / LDO_O readings during sweep phase 2** (CLK125_EN=1, MODE=0001) and PCB pad identification (`altium_monkey`, pads near U5 centre 2510,2338 mils) | Two pads sit just above U5: **TP1** = component `CLK_125`, net `CLK125_NDO` (PHY pin 55), at (+12,+113) mils from U5's centre, read **about 0.4-0.6 V DC**; and an exposed **via on net `LDO_O`** (Q3's gate, PHY pin 58 via R51) at (+52,+100), read **about 1.9 V**. **Interpretation:** (1) LDO_O at 1.9 V = Vgs of about -1.5 V on Q3, inside the datasheet's LDO drive range (p53: 0.85-2.8 V with a 3.3 V source) and the MOSFET requirement (p64): **the PHY's own LDO controller is alive and regulating the 1.2 V rail** (TP8 1.2 V), so the PHY chip is powered and its analog bias works. (2) TP1 at about 0.5 V instead of about 1.6 V: **no 125 MHz output**, though CLK125_EN=1 was strapped (readback OK) and the straps were then swept. (3) MDIO silent for all 19 strap sets. Together: the PHY is powered, out of reset and strapped, but its **digital side is not running**: the one thing it still needs is the **25 MHz clock on XI (pin 61) from U5**, never verified and flagged in the V1 review (B2: U5 may have been matched to a passive crystal). **Leading suspect: U5 (missing/wrong clock). Others: the PHY itself, U23 solder joints (pins 55-62, 50/51).** |
| 11-18 01:20 | **U5 identified: marking `YXC 25.000 619MEI`** (read by the user; the pads are under the part so no probing). Cross-check against the JLCPCB BOM (`C:\Users\Public\Documents\Altium\MEGA-CAN-FRFR\BOMM.csv`, line 52: designed `DSC1001DI5-025.0000`, **footprint column `X322525MMB4SI`**) and `Mega-CAN BOM Check 10-20-26.md` item 2, which already predicted it | **U5 is almost certainly a PASSIVE CRYSTAL (YXC `X322525MMB4SI`, 3.2 x 2.5 mm), not the Microchip DSC1001 oscillator the schematic needs (2.5 x 2.0 mm, has an output driver).** YXC numbering: `X...` = passive crystal, `O...` = oscillator (e.g. `O322525MHEA4SI`). JLCPCB auto-matched it because the BOM's JLCPCB-part column held Digi-Key numbers, not LCSC `C...` numbers. A crystal wired as on this board (one terminal on 3.3 V, the other on XI pin 61, XO pin 60 not connected) **cannot oscillate: the PHY gets no 25 MHz clock.** That explains every symptom: MDIO silent for all 19 strap sets, no 125 MHz on TP1, no link, while the 1.2 V LDO (analog) works. **Confidence: high; not yet proven by a scope or a rework.** Confirmations: (1) body size: 3.2 x 2.5 (crystal) vs 2.5 x 2.0 (U1's TCXO size); (2) scope on XI: no 25 MHz; (3) the fix: fit a real 25 MHz 3.3 V CMOS oscillator (2520 size, pin 1 enable) and rerun the ORIGINAL `phyprobe` (expect `PASS ... address 3`). |
| 11-17/18 | **Research: Om's setup and the Zephyr base** (user relayed: Om booted with UART connected, then attached debug while it ran, and it worked; git history; upstream) | Om Patel wrote the original bring-up on 2026-09-03/07 (commit `43b9538`); the repo does not record his probe, whether it had nRESET, or his Zephyr commit. **Our workspace** `C:\zephyr` branch `mega-can` = Zephyr `63fe68c` (2026-05-25, v4.4.0-14514) + Om's `zephyr-can-patch.diff` (build banner `v4.4.0-14515-g7995e8b50b61`); pinned only because four blob hashes in the patch match there. Om's patch also changes the clock driver (`GCLK_PH_MAX` 47 -> 63) and removes the `wdt` node; **upstream merged the same GCLK fix on 2026-09-21 (`044b5f0b`)**, so Om's tree predates that. Upstream's two later changes to `clock_control_mchp_pic32cz_ca.c` (2026-10-13) only propagate error codes. The patch's Kconfig hunk deletes `Kconfig.bflb` / `Kconfig.realtek_bee` lines that exist in our base, i.e. Om's tree was older than ours in places. The driver's init-order issue (section 11.3: "on" flag set before PLL lock) is real in the source but **did not bite**: PLL0 locked and GCLK0 runs from DPLL0 (section 10, 23:47). Om's flow (debug attached after boot) was **confirmed** on this board (23:47). |
| 11-17/18 | **Research: the DFP (`Microchip.PIC32CZ-CA80_DFP.1.7.219.pack`, read with `zipfile`)** | **Memory map:** boot flash `FCR_BFM` at 0x08000000, **0x20000 (128 KiB)**; config regions at 0x0A000000.. (read-only); ITCM 0, DTCM 0x20000000 (128 KiB). **Connect = `ResetToPark`:** `ResetExtension` (nRESET low 1 ms, SWCLK low then 4 pulses, nRESET high with SWCLK low, then DebugPortSetup + DebugPortConnect), then `ExitResetExtension` (read DSU_STATUSA 0x44000100 expecting CRSTEXT 0x300, write CRSTEXT, send `DEBUGGER_CMD_EXIT` 0x444247AA to the boot ROM via DSU_BCC0 0x44000110, wait for BOOTOK = 4 in DSU_BCC1 0x44000114, print DAL, halt via DHCSR). **Debug access level:** `DSU_DAL` 0x44000124 reads 0xFE here (DAL & 3 = 2, full access). **`DebugPortConnect`** waits up to 1 s for DBGACK+SYSACK then writes CTRL/STAT `0x50000F00`. **Flash programming goes through the boot ROM's interactive mode** (`DEBUGGER_CMD_IMODE` 0x44424755) and the FCW flash controller at 0x44002000 (erase = `FCW_CTRLA` 0x4 after unlocking with key 0x91C32C00 | CFGKEY/WRKEY and clearing LBWP/UBWP; program = `FCW_CTRLA` 0x3 per 1024-byte row from a RAM buffer at **0x20020000**); the erase sequence does **not** check the controller's error bits. **Whole-chip erase** uses ROM command 0xE3 and writes keywords to `\key.bin` (fails on Windows). **TARGETID** reads `0x09200053` (Microchip, part 0x9200); AP#0 and AP#1 IDR both `0x84770001` (AHB MEM-APs). pyOCD 0.45.1 models the boot flash as **one 0x20000 sector** while the chip erases 4 KiB: the flash-erase bug. |
| 11-17/18 | **Research: PCB audit of the MCU (Altium netlist vs PCB, `altium_monkey`)** | All 208 U9 pads present; the 39 pads without a net are spare I/O (plus USBID0/1). Power pins on their rails: VDDIO x15 on `VCC_MCU_P3V3`, VDDREG x3 on `VCC_MCU_VDDREG_P1V8`, Vss x18, AVdd/AVss. Every net with 2+ pads is connected by copper (script check; Altium's own Un-Routed Net check still to run). The Ethernet and CAN nets match the schematic one-to-one. USB: 27 duplicate reference designators on the PCB (the repeated USB sheets) and the schematic compile does not join the MCU sheet to the USB sheets. |
| 11-17/18 | **UART wiring checks** | **Test A (meter, board on):** the probe-RX clip (yellow) on J4-41 reads **3.4 V** to J4-49 (GND) = it touches the chip's TX line (idle high); orange (probe TX) on J4-47. Colors: yellow = probe RX = board TX = J4-41; orange = probe TX = board RX = J4-47; black = GND = J4-49 (J4 49/50 are GND). Earlier the user also read 3.3 V between J4-41 and J4-47 with the UART cable off (one line high, one low). After the DTR fix the same wiring delivered 2550 bytes, so the wiring was right all along. |
| 11-17/18 | **Context: the board was assembled by JLCPCB** | The BOM's `JLCPCB Part #` column held Digi-Key numbers, not LCSC `C...` numbers, so JLC **auto-matched on Comment/Footprint** and substituted parts (R1 470 k instead of 453 k, U5 crystal instead of oscillator, U7 28 V instead of 36 V, U1 an ECS TCXO, ...). Full list: `Mega-CAN BOM Check 10-20-26.md` and `V2_LESSONS_LEARNED.md` section 2. BOM file: `C:\Users\Public\Documents\Altium\MEGA-CAN-FRFR\BOMM.csv`. |
| 11-17/18 | **Supply-current states seen at 4.4 V** | about **0.029 A**: seen after power-cycles with D attached and before the app ran normally (consistent with PE7 driving PHY reset low, an inference); about **0.16-0.167 A**: earlier boots and one reading while the known-good app ran; about **0.058-0.066 A**: known-good app running, D attached after boot. The mapping from current to state is **not proven**; do not use current as a diagnostic by itself. The PHY adds only a few tens of mA at 4.4 V while it has no clock (datasheet 1.2 V core current: 60.6 mA at a 100BASE-TX link, 211 mA at 1000BASE-T, 0.8 mA in chip power-down). |
| 11-18 | **Equipment note** | The Siglent scope (`bench\scope.py`) was **not available** for the 11-17/18 sessions, so no 25 MHz measurement on XI/U5 exists. The U5 diagnosis rests on the marking + BOM + the PHY's behaviour, not on a waveform. |
| 12-01 | **`motortest` flashed + run, fast path, D attached.** Board 5.0 V / 0.50 A on P8, idle about 0.069 A (the running-app state, no U7 back-feed jump); motor (Robstride 02) on its own 24 V, about 0.6 W idle (about 25 mA; manual says standby <= 18 mA), ground tied to P3 pin 2. | `flash.py`: `[verify] PASS` (45 KB). **SW1 tap with D STILL ATTACHED starts the new image** (banner on UART): this settles the open question; the "unplug D to run" step is not needed once the app is flashed over a booted chip. |
| 12-01 | **`motortest` hung after `=== can0 ===` / `=== can2 ===`.** | **My test bug:** `can_send()` with a NULL callback blocks until the frame is ACKed on the bus (the 10 ms timeout only covers getting a TX slot), so with no ACK it waited forever. Fixed: a completion callback, plus a scan of IDs 1..126 when 0x7F is silent, progress lines, and `ONLY_BUS` (can2 = P3 = silkscreen CAN3). |
| 12-01 | **can2 (P3, motor connected): no motor answers.** Non-blocking run: `started: bus state 0, tx_err 0, rx_err 0`, scan 1..126 with 95+ send failures, then `bus state 2 (error-passive), tx_err 128, rx_err 0`. | **Frames go out and nobody ACKs; the board hears nothing (rx_err 0).** ID is not the cause (an ACK does not depend on the ID). Suspects, most likely first: CANH/CANL swapped at the motor (XT30 pin 4 = CAN_H, pin 3 = CAN_L; straight through, not crossed), no shared ground contact, board TCAN not driving, motor not in a state to talk or on another bit rate. Meter on P3 read CANH "rather low": **taken after the app ended, and the test called `can_stop()`, which puts the TCAN1044 in standby (bus near 0 V)**, so that reading is not yet meaningful. Bench mode now keeps the bus awake and sends a get-ID every 100 ms; re-measure CANH/CANL to GND on P3 (expect about 2.5 V each). Result pending. |
| 12-01 | **Bus resistance P3 CANH-CANL = 122.5 ohm** (both supplies off). | Matches the board's own termination (2 x 62 ohm split, `GIGE_V2_BASE.md`); the motor end appears unterminated (the manual's 120 ohm DIP switch is on its USB-CAN module, not the motor). Fine for a short bench cable; add a 120 ohm at the motor end for a cleaner bus. Wiring is continuous, not shorted, not open. It cannot show a CANH/CANL swap. |
| 12-01 | **PCB check (altium_monkey, `MEGA_CAN.PcbDoc`): CAN2 path.** | Header marked **CAN3 = net CAN2 = U21 (TCAN1044AV) = firmware can2**; silkscreen CAN1..CAN6 = can0..can5. U21 STB pin 8 net `CAN2_STB` goes to MCU ball **V7 (PB6)**, matching the devicetree. Pin 3 on `VCC_P5V0`, pin 5 (VIO) on `VCC_P3V3`. CAN_P (CANH) = header pin 1, CAN_N (CANL) = header pin 3. Each CANx_P/N net also has a 62 ohm termination resistor. So the STB mapping is not the problem. |
| 12-01 | **Robstride 02 manual facts** (`ROBSTRIDE_02_User_Manual.pdf`): operating 24-60 V, rated 48 V; CAN 2.0, 1 Mbit/s, 29-bit IDs; XT30(2+2): pin 1 +, 2 -, **3 CAN_L, 4 CAN_H** (no separate CAN ground: the CAN reference is the power negative); parameter table lists CAN_ID default 1 (firmware assumed 0x7F, so the scan was added); CAN_TIMEOUT default 0 (disabled); undervoltage fault below 12 V. | 24 V is the bottom of the range: fine for damping and the first small move; use 36-48 V later for real leg motion. |
| 12-01 | **Tools added (offline, no board):** `udp_protocol/leg_test.py` (gentle, safe mock leg-move over the real UDP protocol: arms, centres on the current position, ramps a small sine at low gains, stops on fault/silent motor/watchdog/loss) and `udp_protocol/link_test.py` (ping + UDP echo at 64/512/1472 B + burst for `ethtest`, or `--protocol` for the gateway app at 500 Hz). | Tested against `fake_board.py` and a local echo: PASS; clean exit 2 when nothing answers. Not yet run against the real board (Ethernet needs the U5 oscillator fix). |
| 12-01 20:08 | **U5 replaced with a real oscillator (user rework). Original `phyprobe` reflashed (`[verify] PASS`, 26372 B) at 4.4 V / 0.50 A, D attached after boot, board idle 0.146 A.** | **`PASS: KSZ9031 answers at MDIO address 3`** (PHYID1 0x0022, PHYID2 0x1622, silicon rev 2; straps MODE0=1 MODE1..3=0 CLK125_EN=0 PHYAD2=0; BMSR 0x7949 link down before the cable). **The U5 root cause is CONFIRMED by the fix:** MDIO was silent at every address for every strap set while U5 was a passive crystal. |
| 12-01 20:09 | **Ethernet cable J9 <-> laptop "Ethernet 3" plugged in while `phyprobe` ran.** | **`link UP: 1000BASE-T full duplex, master (partner 1000FD=1)`**; GMII PD5 = GTXCK 125 MHz out; Windows adapter `Disconnected 0 bps -> Up 1 Gbps`. So the PHY, the magnetics (J9), the RJ45 wiring, the cable and the laptop port all work. Supply current rose to **about 0.3 A at 4.4 V** (datasheet: 1.2 V core about 211 mA at 1000BASE-T vs about 60 mA at 100BASE-TX): expected PHY load, not the U7 back-feed. RJ45 LEDs not trusted (user says the LED is dead/odd); use adapter status, `phyprobe` output and `link_test.py` instead. |
| 12-01 | **FINDING: `ethtest` (166 KB) and the gateway `app/` (189 KB; an earlier note said 532 KB, which was the .hex text size) do NOT fit the flash window the chip boots from.** `flash.py` refused `ethtest`: image spans 0x08000000-0x080287b4, outside the boot flash 0x08000000-0x08020000. | **Memory map (DFP pdsc and Zephyr's `pic32cz_8110_ca.dtsi`): BFM 128 KiB at 0x08000000, then an unused region (65408 KB), then PFM 8 MB at 0x0C000000.** Zephyr's board `.dts` makes `flash0` 72 MB starting at 0x08000000, so the linker happily places anything over 128 KiB in the unused gap, where nothing can be programmed. `phyprobe` (26 KB), `motortest` (45 KB) and the known-good bringup (38 KB) fit; `ethtest` and `app/` do not. Options: (1) trim the image under 128 KiB: `ethtest/lite.conf` (shell, net shell, verbose logging off) builds at **74.5 KB and fits**; `app/lite.conf` is the same idea for the gateway (189 KB before trimming); (2) link the large apps into PFM at 0x0C000000 with a small BFM stub that jumps there (how the boot ROM starts the application from PFM is not yet researched or tested); (3) V2: fix the `.dts` flash size and decide the boot flow. The gateway needs option 1 to work (result recorded below once built) or option 2. |
| 12-01 | **Lite images fit the boot flash: `ethtest` (`ethtest/lite.conf`) 74.5 KB, gateway `app/` (`app/lite.conf`) 88.2 KB (limit 128 KiB).** Both lite builds drop the UART shells and verbose logging. | The earlier "gateway 532 KB" was the .hex text size; the image was 189 KB. `flash.py` verified `ethtest` lite (`[verify] PASS`). The unmodified `ethtest` (166 KB) is refused by `flash.py` (outside the boot flash window). |
| 12-01 | **ETH wrapper reset never completes: `E: ETH SWRST did not complete (CTRLA 0x1 SYNCB 0x1)`.** Read-only attach to the running chip (`bench\eth_regs.py`): ETH_CTRLA 0x1, ETH_SYNCB 0x1 (SWRST still pending a minute after boot), GCLK gen 3 enabled, GCLK_PCHCTRL[54] (GMAC_TX) = 0x43, OSCCTRL_STATUS 0x03000001 (XOSCRDY, PLL0LOCK, PLL1LOCK all set). | **ROOT CAUSE: GCLK channel 55 (GMAC_TSU) was not enabled.** Experiment (`bench\eth_tsu_test.py`, one write to GCLK_PCHCTRL[55] = 0x43 on the running chip): CTRLA 0x1 -> 0x0 and SYNCB 0x1 -> 0x0 at once. **Fix: `gmac_tsu` node (GMAC_TSU, gclk3) added to `boards/microchip/mega_can/mega_can-gmac.dtsi`.** My first guess (pins not muxed before the reset) was wrong and was reverted. |
| 12-01 | **New bus fault after the reset fix: `BUS FAULT, Precise data bus error, BFAR 0x44052100`**, in Zephyr's `clock_mchp_get_rate()` (addr2line: clock_control_mchp_pic32cz_ca.c:1217) called from `gmac_init()`. | **Upstream Zephyr bug:** for MCLK peripheral IDs the function indexes `MCLK_CLKDIV[inst]` with the peripheral instance number (61 for GMAC_APB), reading an address that does not exist. The rate only picks the MDC divisor and this board uses bit-banged MDIO. **Workaround in `module/drivers/ethernet/eth_mchp_pic32cz.c`: use the CPU frequency from devicetree instead of `clock_control_get_rate()`.** Result: `mck 240000000 mck_divisor = 0x140000`, `MAC: 02:4d:43:41:4e:01`, `Queue 0 activated`, `link up: 1000 Mbit/s full duplex`. No crash. |
| 12-01 | **`ethtest` lite running, link up 1 Gbps, laptop `192.168.10.1/24` set (static, DHCP off, via the Windows adapter dialog): ping 192.168.10.2 still FAILS** ("Destination host unreachable" from 192.168.10.1: no ARP reply; no ARP entry for .2). | MAC register dump (`bench\eth_mac_dump.py`, `bench\eth_desc_dump.py`, running chip): **RSR 0x8 = HNO ("HRESP not OK") and ISR 0x800 = HRESP: the MAC DMA gets an AHB error response.** NCR 0x18 (TXEN and MPE set, **RXEN clear**). Counters: FR 1 / MFR 1 / ORLO 0x7e (one 126-byte multicast frame seen) and TBFR127 1 (one frame sent). RX ring 0x20021c74 (8 descriptors, buffers 0x20025b60 + 0x80 steps, all still untouched: addr bit0 = 0, status 0), TX ring 0x20021b4c (all USED, addr 0). **The RX DMA cannot write the first received frame; TX reads work.** Not yet explained. Candidates: a restriction on where the GMAC bus master can write (the datasheet's bus matrix, DS60001749L, is not in the repo), the DMA burst setting `FBLDO_INCR4`, buffer/descriptor placement (descriptors are `__nocache`, buffers ordinary), RX buffer alignment. **Next: read the datasheet's bus-matrix / master-access section; then try single-burst DMA and moving the rings and buffers to another RAM block.** |
| 12-01 | **MAC DMA bus-error experiments (board 4.4 V, D attached after boot, UART DTR on).** MCRAMC (SRAM ECC controller, `bench\mcramc_dump.py`): CTRLA 0x2 (ECC decoder ENABLED), INTSTA/ERRCADR/ERRCPAR/ERRCSYN all 0. Datasheet Figure 10-1 (bus matrix): the GMAC initiator reaches the data RAM (MCRAMC port 1) and the TCM. | **ECC is on and logged NO error, so the ECC / boot-ROM-RAM-init theory is rejected.** SRAM is reachable by the Ethernet DMA. |
| 12-01 | **Experiment A: `FBLDO` = single DMA transfers instead of fixed 4-beat bursts** (`ethtest/exp_a.conf`, `CONFIG_ETH_MCHP_PIC32CZ_DMA_BURST_SINGLE`). | **No change:** RSR 0x8 (HNO) and ISR 0x800 (HRESP) still set, receive still dies on the first frame. The burst setting is not the cause. |
| 12-01 | **Experiment B: RX/TX descriptor rings aligned to 64 bytes** (was 4; rings were at 0x20021c74 / 0x20021b4c) (`ethtest/exp_b.conf`, `CONFIG_ETH_MCHP_PIC32CZ_DESC_ALIGN=64`, now the default). | **The HRESP error is GONE:** RSR 0x7 -> later 0x2 (no HNO), NCR 0x1c (RXEN set), 100+ frames received (20 broadcast, 90+ multicast), RX ring recycled. **Root cause of the DMA bus error: descriptor-ring alignment.** 8-byte alignment untested. |
| 12-01 | **Ping still fails (87% loss, "Destination host unreachable" from 192.168.10.1, no ARP entry for .2). CPU samples (`bench\where_is_pc.py`) land inside `eth_mchp_queue0_isr` / `_isr_wrapper`; `bench\nvic_eth.py`: IRQ 202 enabled, pending, ACTIVE; `bench\isr_bits.py`: ISR reads 0x406 (RCOMP, RXUBR, TCOMP) 300 times in a row.** | **INTERRUPT STORM. Datasheet 32.8.14: the ETH ISR is "Write to Clear" ("flags must be cleared and then read back before exiting the ISR"); the driver, ported from the clear-on-read SAM E70 GMAC, only read it.** The flags never cleared, the interrupt re-fired forever, the RX thread starved. **Fix in `eth_mchp_queue0_isr()`: `GMAC_ISR = isr; (void)GMAC_ISR;` and `GMAC_ISR = UINT32_MAX` in `gmac_init`.** After the fix: IRQ 202 not pending/active, ISR reads 0, CPU idle in thread mode. |
| 12-01 | **Ping STILL fails after the storm fix.** MAC counters (clear on read!): 114-125 frames received, `RSR` 0x2, `ISR` 0, RX ring recycled; the TX counter `FT` is 0 and the TX ring has never been used (all USED, addr 0). **Stack statistics read with gdb (`pyocd gdbserver --persist` + `arm-zephyr-eabi-gdb`, `print ((struct net_if *)0x200202c8)->stats`): everything 0 (bytes.received 0, ipv4.recv 0).** Driver counters (`print eth_data.stats.error_details`): **`rx_frame_errors = 116`**, `queue_list[0].err_rx_queue_flushed_count = 116`, `rx_buf_alloc_failed = 0`. Diag build log (`ethtest/diag.conf`): iface 1 `oper state UP admin UP carrier ON`, `IPv4 address: 192.168.10.2` MANUAL. | **Every received frame is rejected inside the driver before it reaches the stack: `gmac_find_valid_frame()` returns -EINVAL (no SOF/EOF found), which bumps `rx_frame_errors` and calls `gmac_rx_error_handler()` (flushes the RX ring).** The stack therefore never sees ARP, never replies, never sends its own ARP probes. NOT yet explained. Next: halt in `gmac_find_valid_frame` (hardware breakpoint) and dump the RX descriptor words; compare the descriptor word-1 layout (SOF bit 14, EOF bit 15, length 12:0, ownership/wrap bits of word 0) with the datasheet GMAC chapter; check the descriptor/packet byte order (`DCFGR.ESMA/ESPA`) and whether the status word is read before the DMA finishes writing it. |
| 12-01 | **Tooling lessons.** The GEM statistics registers (FR, BCFR, MFR, ORLO, ...) **CLEAR ON READ**, so every register dump zeroes them; the `TBFR*` registers are the RECEIVE frame-size bins (the transmit side is `FT`/`OTLO`/`TBFT*`). Windows caches a failed ARP lookup for several seconds, so back-to-back pings are a poor ARP test. The full `ethtest` with the UART shells is 150 KB (too big for the 128 KiB boot flash); the diag build (`ethtest/diag.conf`) is 82.5 KB and fits. | Bench scripts added in `bench\`: `eth_regs.py`, `eth_tsu_test.py`, `eth_mac_dump.py`, `eth_desc_dump.py`, `eth_ping_counters.py`, `nvic_eth.py`, `isr_bits.py`, `where_is_pc.py`, `core_state.py`, `mcramc_dump.py` (all read-only except `eth_tsu_test.py`, which writes one clock-enable bit). See `docs\FLASHING_AND_DEBUG_GUIDE.md` section 3.8. |
| 12-01 | **Supply current at 4.4 V:** idle with the old `motortest` 0.069 A; `phyprobe` 0.146 A (PHY clocked); link up at 1 Gbps about 0.3 A; peak 0.479 A with everything plugged in (user switched off at 0.479 A on a 0.50 A limit). | Consistent with the datasheet PHY load (1.2 V core about 211 mA at 1000BASE-T). Raise the limit to about 0.8 A for Ethernet and CAN tests at 4.4 V. RJ45 LED reported dead by the user (not investigated; do not use it as an indicator). |
| 12-02 20:42 | **CAN WORKS: first motor communication.** Board 5.0 V on P8, Robstride 02 on its own 24 V, CAN on P3 (silkscreen CAN3 = can2), ground tied, no Ethernet cable, analyzer unplugged. `motortest` (bench mode, can2 only) flashed with `[verify] PASS` (first attempt got `No ACK`: loose D link; `bench\dpstat.py` then answered and the retry flashed), SW1 tap with D attached. | UART: `motor 0x7f answered, unique ID 65383b8f2450b00e` (factory ID 0x7F after all), `enabled`, 3 s damping with feedback 5x/s (`id 0x7f RUN pos +2.447 rad ... temp 18.0 C faults 0x00`), **`0/300 commands without feedback`**, `stopped` (mode reset), then bench mode `bus state 0, tx_err 0, rx_err 0`. New read-only tool `bench\can_status.py can2`: PSR LEC 0 (no error), TEC/REC 0, NBTP 80 tq/bit (1 Mbit/s at 80 MHz, 80 % sample point), STB PB6 low (transceiver awake). **The 12-01 "no ACK" was not explained by a hardware change today; what differed: 5.0 V confirmed on P8 and the wiring redone from scratch (polarity checked).** Open: `CAN_TIMEOUT = 0 (0 ms) <- NOT what we wrote` (the type-18 write of the 100 ms watchdog did not stick; check the parameter index/units against the manual before relying on the motor-side timeout). |
| 12-02 20:43 | **FIRST COMMANDED MOVE over CAN.** `motortest` + a new step 5 (MOVE: sine +-0.2 rad at 0.5 Hz around the start position, amplitude ramped over 1 s, kp 5, kd 1, 6 s, abort on fault or 10 misses), `[verify] PASS` 50 KB, SW1 tap with D attached; motor 24 V, board 5.0 V, P3 = can2. | **The shaft moved and followed the target:** 0/300 damping misses, `MOVE done, 0 missed`, stopped cleanly (`reset` mode), no faults, 18 C. Up-swing: target +2.646 rad, reached +2.59 (about 0.06 rad lag, normal for kp 5). **Down-swing: target +2.246 rad, but the position stops at +2.419 rad every cycle with -0.9 Nm, exactly kp x error (5 x 0.173)**: something stops the shaft about 0.03 rad (1.6 deg) below the start position (2.447). Looks mechanical (an end stop, the linkage, a cable, a clamp) rather than electrical; to be checked by the user. |
| 12-02 21:3x | **Board powered from a Raspberry Pi 4** (hostname `model4`, Raspberry Pi OS / Debian 13, user `oa-tech`, SSH key from this laptop; Wi-Fi 10.0.0.216, Ethernet 10.0.0.215 when cabled). Pi header **pin 2 or 4 = 5 V -> P8 +, pin 6 or 39 = GND -> P8 -**. First attempt used **pin 40 (GPIO 21, not ground)** as ground: the meter read 5.1 V between pins 2 and 40 (GPIO 21 idles near 0 V) but the board got no current. Moved to a real ground: board runs (`bench:` lines every 2 s on the UART). Pi `throttled=0x0` before the board was connected; after, the Pi's green LED stayed dark and it did not reappear on Wi-Fi (not investigated; the board runs fine). | Pi ground pins: 6, 9, 14, 20, 25, 30, 34, 39. Do not use GPIO 21 for anything important until checked. Motor supply now on the bench supply at **31 V, 2 A limit**. |
| 12-02 21:37 | **Move test repeated: Pi-powered board, motor at 31 V.** | Same result as 20:43: `0/300` damping misses, `MOVE done, 0 missed`, no faults, 17 C. Up-swing reaches +2.585 rad (target +2.641); **down-swing stops again at +2.418/+2.419 rad with about -0.9 Nm**, i.e. the same physical position at 24 V and 31 V, so it is not a supply effect. Needs a mechanical check by the user. |
| 12-02 21:41 | **LEG MOVES BOTH WAYS over CAN.** The 20:43/21:37 "down-side stop" was the **leg linkage parked fully closed against its end stop** (user). Leg moved to mid-travel by hand, same `motortest` move (+-0.2 rad sine at 0.5 Hz, kp 5, kd 1, 6 s), Pi-powered board, motor 31 V / 2 A. | Centred at +3.047 rad: swings **+2.902 to +3.192 rad** (about +-0.15 rad = +-8.5 deg of the +-0.2 asked; normal lag at kp 5), torque only +-0.1 to 0.2 Nm each way (light linkage friction), `0/300` damping misses, `MOVE done, 0 missed`, stopped cleanly, no faults, 17 C. **Fully closed position = about 2.42 rad on this motor's encoder** (a joint limit to put in firmware before larger moves). |
| 12-02 21:46 | **Leg joint range recorded by hand** with a new READ-ONLY monitor in `motortest` (`READ_POS_ONLY 1`: sends only type-4 STOP every 200 ms, so the motor stays disabled and back-drivable, and prints the position from each reply; 120 replies, no faults, 17 C). Motor 31 V on, leg moved slowly by hand. | **Fully open = +4.308 to +4.310 rad, fully closed = +2.457 to +2.458 rad: range 1.853 rad (about 106 deg).** Under motor push (21:37) the closed end compressed to +2.419 rad. **Proposed soft limits with about 0.1 rad (6 deg) margin: +2.56 to +4.21 rad.** Caveat: re-check the reading after every motor power cycle before trusting these numbers (the encoder is 14-bit absolute single-turn per the manual; a set-zero or a different mounting would shift them). |
| 12-02 21:48 | **First full-range leg move with soft limits** (`motortest`: targets clamped to +2.56..+4.21 rad, abort outside +2.50..+4.27 after the ramp, on a fault or 10 misses; ramp 3 s from the closed stop to the centre +3.385 rad, then +-0.5 rad sine at 0.25 Hz for 8 s, kp 10, kd 1). Motor 31 V / 2 A, board on Pi power. | **Worked:** ramp from +2.457 (target clamped to +2.56 at first) to +3.336 rad tracking about 0.05 rad behind; sine swept **+2.911 to +3.856 rad** (asked +2.885..+3.885, about +-0.47 rad = +-27 deg), torque never above 0.35 Nm, peak speed about 0.84 rad/s, `0 missed`, no faults, 17 C. **Improvement needed:** the 8 s sine ended mid-swing, so the motor was disabled while the leg moved at about 1 rad/s (final `reset pos +3.299 vel +1.059`); end each move with a ramp to standstill at the centre before STOP. |
| 12-02 21:50 | **Faster leg move with a clean ending** (`motortest`: ramp to centre +3.385 rad, +-0.5 rad sine at **0.4 Hz**, kp **15**, kd **1.5**, 3 cycles with 1 s fade-in and the amplitude **faded to zero over the last cycle**, then **1 s hold at the centre** before STOP; same soft limits). User: "looked really good". | Swept **+2.909 to +3.859 rad** (about +-0.475 rad = +-27 deg), torque between -0.29 and +0.32 Nm, `0 missed`, no faults, 17 C. **Released at rest:** final `reset pos +3.376 rad, vel -0.048 rad/s` (was +1.06 rad/s at release in the 21:48 run). Settings now in `motortest/src/main.c`: `LIM_LO/HI 2.56/4.21`, `HARD_LO/HI 2.50/4.27`, `MOVE_HZ 0.4`, `MOVE_KP 15`, `MOVE_KD 1.5`, `READ_POS_ONLY 0`. |
| 12-02 | **CAN finalisation (code only, leg off).** Manual 4.1.14: types 17/18 use the single-parameter list (0x70xx); canTimeout there is **0x7028** (20000 = 1 s). We wrote 0x200C (its index in the upper-computer table), which types 17/18 do not reach, hence the 0 read-back. | Fixed `RS_PARAM_CAN_TIMEOUT` = 0x7028 in `app/src/robstride.h` and the expected bytes in `app/tests/test_robstride.c`. Gateway `app/src/motors.c` now clamps commanded positions per slot (`joint_limits[]`, slot 2 = 2.56..4.21 rad). Not yet re-tested on the motor. Write-up: `docs/CAN_AND_LEG_BRINGUP.md`. |
| 12-02 22:0x | **ETHERNET RECEIVE FIXED: ping works.** Hardware breakpoint on `gmac_find_valid_frame` (gdb + `pyocd gdbserver --persist`) showed RX descriptor word 0 owned but **word 1 (status) = 0**, and the buffer held an ARP request with its bytes out of order. D-cache confirmed OFF (`SCB_CCR` DC=0). Datasheet 32.8.2: **NCFGR.DBW "Should always be written to '1'" (64-bit data bus)**; the driver left it 0 (SAM E70 default). | Fix in `eth_mchp_pic32cz.c` `gmac_init()`: `NCFGR.DBW = 1`. Result (diag build): **ping 6/6, 0% loss**, ARP learned (`02-4d-43-41-4e-01`), the stack logs IPv4 from 192.168.10.1. Quiet lite build: ping **1-2 ms**. |
| 12-02 22:1x | **Link test: worked for ~1000 packets, then receive stalled.** Counters: `pkts tx 1006 rx 1108`, `rx_buf_alloc_failed 37`, `err_tx_queue_flushed_count 52`, `TSR 0x31` (TFC: transmit frame corruption, AHB error mid-frame), `RSR 0x6` (overrun). Board idle, not crashed. Cause: **128-byte net buffers, only 36, 12 held by the RX ring**: one 1472-byte frame needs 12; the pool ran dry and receive deadlocked (full ring, no new RCOMP). | Single-transfer DMA (`exp_a.conf`) cut TX flushes from 52 to 1 but still stalled. **Fixes:** `CONFIG_NET_BUF_DATA_SIZE=1536`, `NET_BUF_RX/TX_COUNT=32`, `NET_PKT_RX/TX_COUNT=24` in `ethtest/prj.conf` and `app/prj.conf` (RAM 121 KB of 872); the RX thread now also polls the ring on its 500 ms timeout (deadlock recovery). |
| 12-02 22:2x | **Link test with big buffers (`build_expA`: single-transfer DMA, 64-byte rings, 1536-byte buffers):** ping 4/4 at 1-2 ms; UDP echo 300 packets per size: lost 0/0/1, but "corrupt" ~95 % with 0.01 ms round trips; burst 2118 echoes for 2000 sent. Numbered-packet check (512 B, 300 sent at 2 ms spacing): **114 unique echoed, 186 missing, 14 duplicates at a fixed stride of 17 (seq 8, 25, 42, 59, 76, 93, 110)**, all lengths correct. | **Open: the board sends some echoes twice (periodic, every 17th packet) and drops many under a 500 packet/s offered load.** The "corrupt" results are the tester's echoes shifted by the duplicates, not proven data corruption (`link_test.py` matches replies in order; it should match by sequence number). The regular stride points at a descriptor-ring index/wrap bug in the TX path (a descriptor re-sent) or the RX path (a frame delivered twice). Ethernet is usable for ping and light traffic; not yet for the 500 Hz control link. |
| 12-02 22:25 | **New tool `udp_protocol/seq_test.py`** (sequence-numbered UDP echo: each reply matched by number, every payload byte checked against a seeded pattern, per-packet CSV + arrival-order event CSV in `bench/logs/`; modes stop-and-wait and paced). No other program was using the board network (only Windows SSDP). Stop-and-wait, 300 x 512 B: **300/300 answered, 0 corrupt bytes**, but **every 17th packet echoed 3 times** (seq 12, 29, 46, ... spacing exactly 17). | Data path proven clean (exact byte compare), so not a hardware/signal problem. Period 17 = one lap of the 33-slot TX ring (2 descriptors per reply). |
| 12-02 22:3x | **ROOT CAUSE of the duplicates: `gmac_tx_completed()` cleared the USED bit of finished TX descriptors.** The MAC stops at the first descriptor with USED set; with USED cleared behind the head, after one lap it ran past each new frame and re-sent stale descriptors. Fix: recycle finished descriptors as `WRAP | USED` (free). | **After the fix (all 0 missing, 0 corrupt, 0 duplicates):** stop-and-wait 300 x 512 B (rtt median 1.85 ms); paced 100/s and 500/s x 2000 x 512 B; 500/s x 3000 x 1472 B (p99 2.3 ms); **1000/s x 5000 x 1472 B** (p99 2.4 ms); 2000/s x 5000 x 64 B (p99 1.8 ms). |
| 12-02 22:4x | **Same tests with the default 4-beat DMA bursts** (`ethtest/build_lite`, no `exp_a.conf`). | All pass (1000/s x 5000 x 1472 B p99 3.0 ms). Driver counters after 8301 tx / 8470 rx packets (12.3 MB each way): **every error counter 0**, no RX/TX flushes, `TSR 0x21` (normal), `RSR 0x2`. The earlier TSR.TFC errors were a side effect of the stale-descriptor re-sends. **Single-transfer DMA is not needed; defaults kept.** **ETHERNET WORKS.** |
| 12-02 22:31 | **GATEWAY `app/` (lite) RUNS ON THE BOARD for the first time** (88 KB; built with the Ethernet fixes and 1536-byte buffers). First flash attempt: `[verify] FAIL` (read-back mismatch; no other program on the probe); immediate retry `[verify] PASS`; the verify step did its job. Boot log: `Mega-CAN gateway, protocol v3, UDP port 5000`, motors 0-3 `no answer` (no motor connected, by design), link up 1000 Mbit/s, `armed (all-off packet received)`. | `link_test.py --protocol` (500 Hz, 5 s, real command/state packets): first **631/666 answered, rtt median 6.1 ms** (only ~160 Hz). Cause: with no motor ACKing, the CAN controllers keep retrying and their TX slots fill, so `can_send(..., K_MSEC(1))` blocked ~1 ms per motor each tick. **Fix in `app/src/motors.c`: `can_send(..., K_NO_WAIT)`** (a dead bus skips that tick instead of stalling the others). After: **2500/2500 at 500 Hz, 0 lost, 0 corrupt, rtt median 1.69 ms, p99 1.97 ms. PASS.** |
| 12-02 22:41 | **LEG MOVED FROM THE LAPTOP OVER ETHERNET (full robot path: UDP protocol v3 -> gateway `app/` -> CAN -> Robstride 02).** Board on Pi power, gateway lite, motor 31 V on P3/can2 with the leg attached. Boot: `motor 2 (can2, id 0x7f): answered, CAN_TIMEOUT 100 ms`; motors 0, 1, 3 `no answer` (none connected). Board current rose 0.287 -> 0.363 A when the gateway started: the three empty CAN buses retransmit forever with no ACK (about 20-25 mA per busy transceiver). | `leg_test.py --motor 2 --seconds 8` (+-0.2 rad at 0.25 Hz around +3.277 rad, kp 5, kd 1, 200 packets/s): swept +3.125..+3.424 rad, torque under 0.35 Nm, **1705 packets, 0 lost**, worst position error 0.096 rad, 15 C, no faults, motors left OFF. Unused CAN buses cost about 20 mA each while retrying: consider disabling buses with no motor. |
| 12-02 23:00 | **RASPBERRY PI 4 AS THE ROBOT COMPUTER (Jetson stand-in) drives the leg over Ethernet.** Pi `model4`: tools copied to `~/megacan/udp_protocol` (protocol v3: 112-byte command, 268-byte state). NetworkManager: saved Wi-Fi `MonteDeLosJuarez` (10.0.0.216, the laptop's access to the Pi) and a new profile **`megacan`** on eth0: static 192.168.10.1/24, never-default, IPv6 off, autoconnect priority 10 (the router profile is -999). Pi eth0 cabled straight to board J9; board on Pi 5 V; motor 31 V / 2 A on P3; D unplugged. Gateway boot: `motor 2 (can2, id 0x7f): answered`. | **Pi -> board ping 0.33 ms** (laptop USB adapter: 1.7 ms). **`link_test.py --protocol` from the Pi: 2500/2500 at 500 Hz, 0 lost, 0 corrupt, rtt median 0.86 ms, p99 1.00 ms. `leg_test.py --motor 2` from the Pi: swept +2.983..+3.278 rad around +3.130, 1705 packets, 0 lost, worst position error 0.094 rad, 16 C, no faults, motors left OFF.** Pi `throttled=0x0` while powering the board. |
| 12-02 23:1x | **Large leg sweep from the Pi** (new `udp_protocol/leg_sweep.py`, copied to the Pi: ramp to the centre 3.385 rad, sine 2.75 <-> 4.02 rad at 0.3 Hz x 3 cycles with fade in/out, 1 s hold, OFF; kp 15, kd 1.5; targets limited to 2.60..4.15, abort outside 2.50..4.27 / fault / watchdog / >25 % loss). Recorded on video by the user. | **Swept +2.771 to +4.001 rad (1.23 rad, about 70 deg, about two thirds of the leg's 106 deg travel), peak torque 0.39 Nm, 2711 packets, 0 lost, 16 C, no faults, released at rest.** Re-run: `ssh oa-tech@model4` (Wi-Fi 10.0.0.216), `cd ~/megacan/udp_protocol && python3 leg_sweep.py [--cycles N]`. |
| 12-02 23:2x | **End of session, bench packed up.** User powered everything off. State left: board flashed with the gateway `app/build_lite` (88 KB, verified; boots and finds motor 2 on can2); Pi `model4` keeps `~/megacan/udp_protocol` (incl. `leg_sweep.py`, `seq_test.py`) and the `megacan` eth0 profile + saved Wi-Fi; laptop "Ethernet 3" still static 192.168.10.1/24. Docs: `WHITEPAPER_DATA_2026-12-02.md` (all numbers), `CAN_AND_LEG_BRINGUP.md`, this file. **Nothing committed or pushed (user: log everything, do not push yet).** | Next session: write-up into the guide, commit when the user says so, then the open items in `WHITEPAPER_DATA` section 7. |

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
| retry loop across a power-cycle (`bench\catch_boot.ps1`, ~120 tries, ~1/s) | went straight from `No ACK` (board off) to `FAULT ACK`; no window caught |
| SWCLK held low through power-on (`bench\hold_swclk_low.py`) | `No ACK` (board was likely off during that run); untested |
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
| `bench\bringup_watch.ps1` | COM5 + Ethernet 3 watcher with GIGABIT / 100 Mbps / NO LINK summary |
| `bench\catch_boot.ps1` | retry SWD connect; on success dump core, fault and clock registers |
| `bench\hold_swclk_low.py` | hold SWCLK low (stands in for the missing nRESET); press/release SW1 or power-cycle during it |
| `bench\scope.py` | Siglent over USB (WinUSB via Zadig, venv `C:\zephyr\.scope-venv`): `idn`, `clock`, `uart` |
| `bench\scope_shots\` | screenshots: `01_pad4_24MHz_x1_20ns.png` (24 MHz at U1 OUT) |

Scope note: the probes were on **x1**. Set the scope channel to match (`C1:ATTN 1`), or switch the probes to x10 for a clean 24 MHz edge.

---

## 12. End of session: 2026-11-13 (bench closed)

### Where it stands

| Area | Status |
|---|---|
| Power | **OK.** 4.0–4.4 V into P8. P7 3.3 V = 3.42 V, TP7 1.8 V = 1.80 V, nRESET (J2-10) = 3.4 V released. |
| Supply current | **~0.15 A steady at 4.0–4.4 V is normal** with the PHY out of reset; **29 mA was the PHY held in reset**. |
| 24 MHz MCU reference (U1 OUT, pin 3, net A11_PD1_XIN) | **OK.** 24.000 MHz, 49.5 % duty, centred 1.65 V (scope, x1 probe). `bench\scope_shots\01_pad4_24MHz_x1_20ns.png` |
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
- Scope control: `C:\zephyr\.scope-venv\Scripts\python.exe bench\scope.py idn|clock|uart` (WinUSB driver via Zadig is installed).

### Paste-ready summary for the other chat

> MEGA-CAN bring-up, 2026-11-13: power is good (3.42 V / 1.80 V, nRESET released, ~0.15 A at 4.4 V, which is normal with the PHY out of reset) and the 24 MHz MCU reference at U1 OUT measures 24.000 MHz / 49.5 % duty. phyprobe was flashed on 11-12, but since then the board never prints on UART (J4-41 sits at 0 V), Ethernet never links, and every SWD access returns FAULT ACK, including the System Control Space. That points to the core and bus clock being stopped, not a normal crash. The likely cause is a Zephyr PIC32CZ clock-driver bug: `clock_on_dpll_out()` flags DPLL0_CLKOUT0 as "on" before (or without) PLL0LOCK, so on the second init pass `GENCTRL[0]` is switched to a dead DPLL0 whenever XOSCRDY, ADDVREGRDY or PLL0LOCK fails. The Raspberry Pi Debug Probe can't recover the chip: it has no nRESET, so the DFP's ResetToPark (reset-extension park) can't run. Four manual parks (SW1 + SWCLK held low) all still gave FAULT ACK. SW1 does pull nRESET low (confirmed on the scope), but SWCLK at the pin wasn't scope-verified because the capture was lost. Next: an nRESET-capable probe (PICkit 5 / J-Link / Atmel-ICE), read OSCCTRL_STATUS/SUPC_STATUS/GENCTRL before erasing, then flash `clockdiag/` (all GCLKs on the DFLL48M; prints the clock registers; blinks D6 = PB31, which is the real status LED). U5 25 MHz is not yet measured. Full details in BRINGUP_SESSION_NOTES.md sections 11 and 12.

---

## 13. Where things stand: 2026-12-02 night (read this first)

**ETHERNET WORKS and a Raspberry Pi 4 drives the leg over it.** Fixed: MAC data bus width (NCFGR.DBW = 64-bit),
net buffers (1536 B), TX descriptor recycling (USED bit), gateway CAN sends (K_NO_WAIT). Pi -> gateway at 500 Hz:
2500/2500, p99 1.00 ms; 25,600 byte-checked echo packets with 0 errors; a 70-degree leg sweep from the Pi with 0 of
2711 packets lost. **All numbers: `docs/WHITEPAPER_DATA_2026-12-02.md`.** CAN/leg/Pi wiring: `docs/CAN_AND_LEG_BRINGUP.md`.
The paragraphs below are the earlier 12-02 and 12-01 status.

### Earlier on 12-02

**Update 2026-12-02: CAN WORKS and the leg moves.** One Robstride 02 on CAN3 (P3 = can2) answers at ID
0x7F with zero missed replies; commanded moves up to +-0.5 rad at 0.4 Hz (kp 15) run cleanly with the leg
attached; the joint range is recorded (closed 2.457, open 4.309 rad) and soft limits (2.56..4.21) are in
`motortest` and the gateway. The board now runs on a Raspberry Pi 4's 5 V (pin 2/4 -> P8 +, pin 6 or 39
-> P8 -; pin 40 is NOT ground). Full write-up: **`docs/CAN_AND_LEG_BRINGUP.md`**. Item 2 below (CAN) is
history; item 1 (Ethernet receive) is now the top open item. The text below is the 2026-12-01 status.

### 2026-12-01 status

**One paragraph.** The V1 board's MCU, flashing, console, clocks and **Ethernet PHY/link now all work**: U5 was replaced with a real oscillator (the 11-18 diagnosis is **confirmed**), the KSZ9031 answers at MDIO address 3 and negotiates **1000BASE-T full duplex** with the laptop. The Ethernet MAC now initialises, its DMA works in both directions, and its interrupts behave, **but the driver rejects every received frame before the network stack sees it, so ping and UDP echo do not work yet.** CAN: the Robstride 02 motor (24 V, CAN3 header = firmware can2) is wired and the bus is terminated, but **no frame has been acknowledged yet**; the cause is still open. Work continues at home, on both.

**Proven working (evidence in section 10):**
1. Everything from section 14 (power, flashing with verify, UART with DTR, debug attach after boot, clocks).
2. **U5 fix:** PHY ID 0x0022/0x1622 at address 3; `link UP: 1000BASE-T full duplex`; Windows "Up 1 Gbps". PHY, magnetics, RJ45 wiring, cable and laptop port all work.
3. **Flash window:** the chip boots from a 128 KiB boot flash (0x08000000-0x0801FFFF); the 8 MB program flash is at 0x0C000000. Lite builds fit: `ethtest/lite.conf` 74.5 KB, `app/lite.conf` (gateway) 88.2 KB.
4. **ETH wrapper reset** needs GCLK channel 55 (GMAC_TSU): enabled in `boards/microchip/mega_can/mega_can-gmac.dtsi`.
5. **Zephyr clock-driver bug** (`clock_mchp_get_rate()` bus-faults for MCLK peripheral IDs): worked around in the Ethernet driver.
6. **MAC DMA bus error** (HRESP): fixed by 64-byte aligned descriptor rings (`CONFIG_ETH_MCHP_PIC32CZ_DESC_ALIGN=64`, default).
7. **Interrupt storm:** fixed (the ETH ISR is write-to-clear).
8. Offline tools: `udp_protocol/leg_test.py` (gentle motor move) and `udp_protocol/link_test.py` (Ethernet link test) pass against `fake_board.py` / a local echo; the gateway `app/` (lite) builds.

**Open, in order of importance:**
1. **Ethernet: every RX frame is rejected in the driver.** `gmac_find_valid_frame()` returns -EINVAL for all frames (`eth_data.stats.error_details.rx_frame_errors` = 116 = frames received); the stack stats are all 0. See the 12-01 row "Ping STILL fails" for the evidence and the plan (hardware breakpoint in `gmac_find_valid_frame`, dump the RX descriptor words, check the word-1 layout against the datasheet GMAC chapter).
2. **CAN: WORKS as of 12-02 (see the 12-02 20:42 row); the text below is the 12-01 history.** CAN: no ACK on can2 (P3, silkscreen CAN3) on 12-01. `motortest` (can2 only, bench mode) reports `bus state 2, tx_err 128, rx_err 0` with the motor on 24 V and CANH/CANL resistance 122.5 ohm (the board's own 2 x 62 ohm termination; the motor end looks unterminated). Still to do, with the supplies off for wiring: (a) verify CANH/CANL are not swapped at the motor (XT30 pin 4 = CAN_H, pin 3 = CAN_L; straight through to P3 pin 1 = CANH, pin 3 = CANL); (b) re-measure P3 pin 1 and pin 3 to pin 2 with `motortest` in bench mode (transceiver awake): about 2.5 V each expected (the earlier "CANH low" reading was taken after `can_stop()` put the TCAN in standby, so it is not valid); (c) confirm the motor ground tie; (d) a second 120 ohm at the motor end; (e) try the loopback pair can0<->can5 with the known-good bringup at 5.0 V to prove the board's CAN side first; (f) motor ID unknown (the manual's parameter table suggests 1; `motortest` scans 1..126 once the bus ACKs).
3. Motor at 24 V is the bottom of its 24-60 V range (rated 48 V). Fine for bring-up; use 36-48 V for real leg motion. Position limits for the four-bar linkage must be added before it is connected (the gateway only clamps at +-4 pi).
4. The RJ45 LED is reported dead (not investigated).
5. Still unconfirmed from before: the lost cold-boot capture; Om's probe and Zephyr commit; current-state mapping. (The SW1 tap with D attached is now CONFIRMED to work.)
6. Gateway `app/` has never run on the real board; `ethtest` full (with shells) does not fit the boot flash.

**Next steps at home (in order):**
1. Ethernet: find why `gmac_find_valid_frame` fails (item 1 above). Recipe in `docs/FLASHING_AND_DEBUG_GUIDE.md` section 3.8. When frames reach the stack: `ping 192.168.10.2` (laptop "Ethernet 3" = 192.168.10.1/24, static, DHCP off), then `python udp_protocol/link_test.py`.
2. Flash the lite gateway (`app/build_lite`) and run `python udp_protocol/link_test.py --protocol`, then `python udp_protocol/leg_test.py --motor 0`.
3. CAN: items (a) to (f) above, then `motortest`, then a gentle move with the linkage detached.
4. Fix the board `.dts` flash size (72 MB -> boot flash 128 KiB) so oversize images fail at build time.

**Build recipes (from `C:\zephyr`, venv active; `-p auto` keeps the build folder, `-p always` wipes it):**
- `ethtest` lite: `west build -b mega_can <repo>\ethtest -d <repo>\ethtest\build_lite -- "-DEXTRA_CONF_FILE=<repo>\ethtest\lite.conf"`
- `ethtest` diag (network logging, 82.5 KB): `... -d ...\build_diag -- "-DEXTRA_CONF_FILE=<repo>\ethtest\lite.conf;<repo>\ethtest\diag.conf"`
- gateway lite: `west build -b mega_can <repo>\app -d <repo>\app\build_lite -- "-DEXTRA_CONF_FILE=<repo>\app\lite.conf"`
- `motortest` (can2 only, bench mode: `ONLY_BUS` in `motortest/src/main.c`): `west build -b mega_can <repo>\motortest -d <repo>\motortest\build`
- Flash any of them: board on, let it boot, plug D, `python flash.py <hex>` (insist on `[verify] PASS`), then **tap SW1 with D still attached**.
- `ethtest/build_expA`, `build_expB`, `build_shell` are experiment builds (see the 12-01 rows); `build_shell` (150 KB) cannot be flashed.

**The rules of the road (power on first, then attach D; DTR on; erase + verify; wiring) are in `docs/FLASHING_AND_DEBUG_GUIDE.md` section 0. Read them before touching the board.**

---

## 14. Archive: where things stood on 2026-11-18 (superseded by section 13)

**One paragraph.** The MCU side of the board is working: flashing (with verify), the UART console, debug attach to a running
app, the PLL at 240 MHz, GPIO, bit-banged MDIO and the whole bench tool chain all work. **Ethernet is dead for one reason found
today: U5 (the PHY's 25 MHz clock source) was fitted as a passive crystal (`YXC X322525MMB4SI`, marking `YXC 25.000 619MEI`)
instead of the DSC1001 oscillator the schematic needs, so the KSZ9031 never gets a clock.** Next action is hardware rework
(replace U5), then rerun the original `phyprobe`.

**Proven working (evidence in section 10, dated rows):**
1. Power: 3.42 V / 1.8 V rails, PHY I/O 3.4 V (TP6), PHY core 1.2 V (TP8), RESET_N 3.4 V, LDO_O (Q3 gate) 1.9 V.
2. Flash tool: `flash.py` erases 4 KiB blocks, programs, reads back: `[verify] PASS` on the known-good bringup (38548 B), `phyprobe` (26372 B) and `phyprobe_sweep` (27416 B).
3. UART console at 115200 8N1 **when the reader asserts DTR**; SERCOM0 baud 115219.
4. Debug attach to a running app (Om's flow); `flash.py` directly on a running chip with D attached after boot.
5. Clocks: XOSC ready, DPLL0 locked, GCLK0/1/2 from DPLL0 (dividers 1/5/3), SysTick counting, no faults.
6. A park procedure (`bench\coldplug.py`) for the case where memory access is refused.
7. Offline tests of the error handling (`python bench\test_mcdbg.py`, 4/4).

**Root causes found (in the order we found them):**
1. **Flash corruption**: pyOCD erases only the first 4 KiB of the "one 128 KiB sector"; data programmed over old data. Fixed in `flash.py`. (guide 3.2)
2. **UART "silent"**: the Pi Debug Probe drops UART data unless DTR is asserted; our watchers forced it off. Fixed. (guide 3.4)
3. **Clock-driver stall theory: refuted** (PLL locked, GCLK0 on DPLL0). The init-order issue is real in the source but did not bite.
4. **PHY has no 25 MHz clock: U5 is a crystal** (guide 3.6). Straps, power, reset and MDIO software were all ruled out first.

**The PHY chain of evidence:** MDIO all `0xFFFF` at every address and for all 19 strap sets (all 16 MODE values; the pins read back correctly);
TP1 (CLK125_NDO) about 0.5 V instead of about 1.6 V with CLK125_EN=1; laptop port stays Disconnected; but the 1.2 V LDO controller works.
Powered, out of reset, strapped, digital side not running: only a missing XI clock is left.

**Next steps, in order:**
1. (Optional confirmations) U5 body size 3.2 x 2.5 mm (crystal) vs U1's 2.5 x 2.0 mm; a scope on XI shows no 25 MHz; or AC-couple a 25 MHz clock into XI from a signal generator and see MDIO answer.
2. **Replace U5** with a 25 MHz, +-50 ppm or better, 3.3 V CMOS oscillator, 2.5 x 2.0 mm (2520), pin 1 = enable (original: Microchip `DSC1001DI5-025.0000`). Pin map and options: guide 3.6.
3. Rerun the **original `phyprobe`** (power on, plug D, `python flash.py phyprobe\build\zephyr\zephyr.hex`, tap SW1, UART with DTR): expect `PASS: KSZ9031 answers at MDIO address 3`, then a `link UP: 1000BASE-T` line with the cable in J9.
4. Flash `ethtest` (laptop "Ethernet 3" = 192.168.10.1/24; `ping 192.168.10.2`, UDP echo, `net stats` over the UART shell: CRC errors stay 0). Prove the laptop port against a known-good partner if the link does not come up.
5. Then the gateway `app/` (needs 5 V for the CAN transceivers: see the 5 V items below) and the items in `STATUS.md`.

**Open or unconfirmed:**
- Does a reset tap on SW1 start a new image with D **still attached**? (The 01:07 run worked; the user is not sure D was plugged in.)
- Why did one cold power-on capture (supply ON with the watcher already listening) get 0 bytes while an SW1-tap capture of the same image got 410?
- Which probe and Zephyr commit did Om use, and did his probe have nRESET?
- Was the 11-12 `phyprobe` flash correct? (Never read back; it was onto a blank chip. Its silence was the DTR problem.)
- 5 V items: running at 4.4 V leaves the CAN transceivers under-powered (CAN tests fail with -116); U7 (5 V buck) EN is unconnected and 5.0 V on P8 may wake it (V2_LESSONS P1/P4); R1 is 470 k (3.42 V rail instead of 3.32 V); USB schematic/PCB inconsistent; J2/J4 headers were not assembled by JLC. See `ON_BOARD_TESTING.md` and `V2_LESSONS_LEARNED.md`.
- Firmware not yet exercised on hardware: the gateway `app/`, `motortest/`, `ethtest/`, protocol v3; foot sensors, ToF, MIT-mode change, MCU watchdog, D-cache and driver hardening (`STATUS.md`, Obsidian notes).

**The rules of the road (power on first, then attach D; DTR on; erase + verify; wiring) are in `FLASHING_AND_DEBUG_GUIDE.md` section 0. Read them before touching the board.**
