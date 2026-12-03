# FLASHING AND DEBUG GUIDE: MEGA-CAN (PIC32CZ CA80)

How to program this board, what we learned the hard way, and what has and hasn't been tested.
Written 2026-11-17 from the V1 bring-up. Keep it up to date: every time something is tried, add a row to
the test log (section 4) and a row to `BRINGUP_SESSION_NOTES.md` section 10.

All commands are PowerShell from the repo root, after:
```powershell
$env:Path = "C:\zephyr\.venv\Scripts;$env:Path"
cd C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr
```

---

## 0. GOLDEN RULES (everything we learned the hard way, 2026-11-10 to 2026-11-18)

Read this first. Each rule says where the evidence is.

**Order of operations**
1. **Power ON first, let the app boot, THEN attach the debug cable (D).** Never have D attached at power-up:
   the boot ROM treats it as a debugger hot-plug and the app does not run normally (README; Om's flow;
   the ~0.03 A "PHY held in reset" state we saw with D attached at power-up). Debug attach to a *running* app works
   (verified 2026-11-17 23:47: memory reads, PLL locked, SysTick counting).
2. **To RUN and watch an app:** supply ON, **D unplugged at the probe**, UART connected. To **flash or inspect:**
   power on first, then plug D in.
3. **SW1 is a reset button:** a quick **tap** reboots the app (its boot messages reprint). after `flash.py` the core is halted at the old
   program's position, so tap SW1 to start the new image. **The tap works with D still attached
   (CONFIRMED 2026-12-01, many times: flash with `flash.py`, then tap SW1 with D plugged in; no need to unplug D to run).** **Holding** it keeps the
   chip in reset: nothing runs, and the debug domain is off (every read faults). Only hold it for `bench\coldplug.py`.
4. **Only one program may use the probe at a time** (pyOCD, VS Code debugger, a bench script). Close the others,
   or SWD fails or hangs.

**Wiring (V1 board, Raspberry Pi Debug Probe)**
5. **D cable (SWD):** yellow SD to **J2-2**, orange SC to **J2-4**, black GND to **J2-19**. Plugged into the probe's
   **D** socket. SWD `No ACK` while the board is on = a J2 clip or the D plug has slipped: reseat (supply OFF for
   the board end), or just replug D at the probe end.
6. **UART cable:** probe **yellow (probe RX) to J4-41** (board TX, PC0), **orange (probe TX) to J4-47** (board RX,
   PC3), **black to J4-49** (any GND). U socket of the probe. COM5, **115200 8N1**.
7. **The UART reader MUST assert DTR.** The Pi Debug Probe's UART bridge discards received data otherwise. PuTTY
   asserts it by default; `bench\bringup_watch.ps1` now does (`DtrEnable = $true`; pyserial `dtr=True`). This one
   hid a working UART for days (section 3.4).

**Flashing**
8. **Never trust `[flash] done.`** Use this repo's `flash.py`: it erases every 4 KiB block (pyOCD's own erase only
   clears the first 4 KiB: section 3.2), reads the flash back, and fails loudly on a mismatch. Insist on `[verify] PASS`.
9. The DFP's **whole-chip erase cannot run on Windows** (`\key.bin` PermissionError). It is not offered.
10. **A chip that refuses memory access (`FAULT ACK`) must be parked** with `bench\coldplug.py` (SW1 + 4 SWCLK pulses,
    release on the beeps), and `flash.py` run **at once, with no power-cycle in between**. Holding SW1 during the
    connect does not work; releasing it with SWCLK low does.
11. **Normal flashing needs NO park:** with a healthy app running, power on first, plug D in, run `python flash.py <hex>`.
    Verified 2026-11-18 00:27 (phyprobe, `[verify] PASS`). Park (`bench\coldplug.py`) only if you get the `FAULT ACK`
    error (blank-then-crashed, no app, or corrupt image).

**Power and what to expect at 4.4 V**
12. Bench power goes into **P8** (5 V rail) with **no reverse-polarity protection**: supply **OFF before moving any
    clip**, polarity checked, current limit set (CC, OCP off). Stay at **4.4 V** unless there is a reason: above ~4.7 V
    the 5 V buck U7 can wake and fight the supply (V2_LESSONS P1). **For CAN use 5.0 V** (no back-feed seen at 5.0 V
    on 12-01/12-02). **From a Raspberry Pi 4:** header pin 2 or 4 -> P8 +, pin 6 or 39 -> P8 -. **Pin 40 is GPIO 21,
    not ground** (it measures fine on a meter but powers nothing). See `CAN_AND_LEG_BRINGUP.md` section 2.
13. At 4.4 V the **CAN transceivers are below their minimum supply**, so CAN tests fail (`-116` timeouts, error-passive).
    That is expected. The known-good CAN app toggles the LED **only on a CAN pass**, so a dark LED proves nothing.
    `phyprobe` blinks the LED slowly and `ethtest` toggles it each second, so those are good "alive" indicators.
14. Supply current is only a hint: about 0.03 A (seen with D attached at power-up), about 0.06 A (known-good app
    running, D attached later), about 0.16 A (earlier boots). The mapping is not proven.

**Process**
15. **Log every experiment, worked or not**, in `BRINGUP_SESSION_NOTES.md` section 10 and the test log below.
    Results that depended on a broken tool (corrupt flash, DTR off) are void: say so in the log.
16. **Change one variable at a time**, and say which cable is on which pin before interpreting a result.

## 1. TL;DR: flash an image (Pi Debug Probe, no nRESET)

**Fast path (verified 2026-11-18):** board ON and booted, then plug D in, then `python flash.py <image.hex>`. If it
prints `[verify] PASS` you are done. Use the park table below **only** if you get the `FAULT ACK` error.

Board powered ON and booted **first**, then D plugged into the probe (never attach D at power-up; golden rule 1).
J2 clips seated (SD = J2-2, SC = J2-4, GND = J2-19).

| Step | Command | You do |
|---|---|---|
| 1. Park the chip | `python bench\coldplug.py` | hold **SW1** during the 12 s lead-in, **release on the beeps** |
| 2. Flash, immediately | `python flash.py <image.hex> --regs` | nothing. Do **not** power-cycle between 1 and 2 |
| 3. Run it | supply OFF, **unplug D from the probe**, power ON (D stays unplugged until it has booted) | UART on J4 (yellow = probe RX on J4-41, orange = probe TX on J4-47, black on J4-49), reader with **DTR on**; watch the LED |

Success looks like: step 1 prints `PARKED`; step 2 prints `[erase] ... all 0xFF`, `[verify] PASS` and
`[flash] done and verified.`

Why not just `python flash.py`? On a chip that has already run an app, every SWD memory access returns
`FAULT ACK` unless the chip is parked first (section 3.1). On a **blank** chip, step 1 is not needed.

## 2. With an nRESET-capable probe (V2 plan)

PICkit 5 / J-Link / Atmel-ICE on a header that carries nRESET (J2 pin 10 on V1). Then pyOCD's normal connect
runs the DFP's `ResetToPark` itself: skip step 1 and run `python flash.py <image.hex>`.
**Still use this `flash.py`**, not the old one (section 3.2). A stock Pi Debug Probe cannot do this.

## 3. What we learned (root causes)

### 3.1 A programmed chip refuses debug access unless it is "parked"
- Symptom: every memory access returns `FAULT ACK` (DP alive, both APs answer their IDR registers, both
  power domains acknowledge). Measured 2026-11-17: DPIDR `0x6BA02477`, AP IDR `0x84770001`, TARGETID
  `0x09200053` (Microchip, part 0x9200).
- The DFP connects with `ResetToPark`: nRESET low, **4 x SWCLK pulses**, nRESET released with **SWCLK low**,
  then it talks to the boot ROM through the DSU (`DEBUGGER_CMD_EXIT`, `BOOTOK`). Flashing also goes through
  the ROM ("interactive mode"). The Pi probe has no nRESET, so `bench\coldplug.py` uses SW1.
- **Holding SW1 during the connect does not work**: reset low powers the debug domain down (DBGACK = 0).
  Reset must be released (with SWCLK low) *before* connecting.
- Parked state reads `DSU_STATUSA = 0x000F0F00` (CRSTEXT bits 0x300 set). It lasts until the next reset,
  power-cycle, or a connect that resumes the core.

### 3.2 The flash-erase bug (why today's known-good test was invalid)
- pyOCD's flash model (from the DFP) says the boot flash is **one 0x20000-byte sector**. The chip actually
  erases **0x1000 (4 KiB)** per erase command (proved with `bench\erase_test.py`).
- So pyOCD's "sector erase" cleared only the first 4 KiB. Everything after was programmed **over old data**:
  readback = new AND old (33792 of 33792 differing bytes were 1->0-only changes, half were `0x00`).
- `flash.py` still printed `[flash] done.` Nothing verified. A flash onto a **blank** chip is fine (the 11-12
  `phyprobe` flash was probably correct, but it was never read back). **Every flash on top of an existing
  image was corrupt**, so any "does it run?" result from such an image is invalid, including today's
  first known-good boot test.
- **This does NOT explain the 11-12/13 silence** (UART 0 bytes, no link, FAULT ACK): that ran the first,
  probably-correct `phyprobe` image. That problem is still open (section 5).
- Fixed in `flash.py`: erase each 4 KiB block, check `0xFF`, program, read back, compare. A verify failure is
  a hard error (exit 7).
- The DFP's whole-chip erase cannot run on Windows (it writes `\key.bin` to the drive root,
  `PermissionError`), so chip erase is not offered.

### 3.3 Running vs debugging
- README/flash.py: the boot ROM halts when a debugger is attached at power-up. To **run** the app: supply
  OFF, unplug D, power on.
- Two supply-current states have been seen at 4.4 V: about **0.03 A** (PHY held in reset) and about **0.16 A**
  (PHY out of reset). Both were seen with D attached on 2026-11-17, so which condition causes which is NOT
  established (see section 5, item 4).

### 3.4 The UART needs DTR (this hid the app's output for days)
- The Raspberry Pi Debug Probe's UART bridge **discards received data unless the host asserts DTR**. PuTTY, Tera
  Term and most terminals assert it; our PowerShell/Python watchers had it forced **off**, so every board byte was
  dropped and the board *looked* silent (11-12 to 11-18).
- Fixed: `bench\bringup_watch.ps1` sets `DtrEnable = $true`. Any new script that reads COM5 must do the same
  (pyserial: `dtr=True`).
- Proof (2026-11-18): with DTR on, 2550 bytes arrived, including 5 test lines injected by `bench\uart_inject.py`.

### 3.5 Things that are fine (checked)
- All 208 MCU pads are connected on the PCB; power pins land on the right rails (VDDIO x15 on 3.3 V,
  VDDREG x3 on 1.8 V, Vss x18). The 39 no-net pads are spare I/O.
- 24.000 MHz at U1 OUT (scope, 11-13). Rails 3.42 V / 1.80 V / nRESET 3.4 V. Probe, COM5 and the UART wiring
  are healthy on the PC side.

### 3.6 The Ethernet PHY (KSZ9031MNX): what we know, and why it is silent (2026-11-18)

**Symptom.** `phyprobe`: `FAIL: every read was 0xFFFF` at all 32 MDIO addresses; laptop port stays Disconnected; no 125 MHz on TP1.

**Measured (board running, 4.4 V in):**

| Point | Reading | Meaning |
|---|---|---|
| TP6 (VCC_ETH_P3V3) | 3.4 V | PHY I/O and analog 3.3 V present |
| TP8 (VCC_ETH_P1V2) | 1.2 V | PHY core rail good (made by Q3 under the PHY's own LDO controller) |
| RESET_N (R56/C106 side, PHY pin 56) | 3.4 V | released |
| LDO_O (exposed via at +52,+100 mils from U5's centre, Q3 gate, PHY pin 58) | about 1.9 V | inside the datasheet drive range (p53: 0.85 to 2.8 V); the LDO controller is alive |
| TP1 = component `CLK_125` (+12,+113 mils from U5's centre), net CLK125_NDO, PHY pin 55 | about 0.4 to 0.6 V | no 125 MHz output (expected about 1.6 V DC with CLK125_EN = 1) |
| U5 output pad (pad 3) | not measurable | the pads are under the part; the side of the part read 3.4 V (a VCC pad) |

**Ruled out by testing:** power, reset, and the straps (`phyprobe_sweep`: 19 strap sets, all 16 MODE values, the pins read back
correctly every time, MDIO scanned after each reset: 0 answers).

**Datasheet facts (DS00002096E, `GIGE-PHY.pdf`):**
- Straps are latched at reset release (p12). MODE[3:0] (pins 39/41/43/44 = RXD3..RXD0): only `0001` = GMII/MII is valid; `0100` = NAND-tree test, `0111` = chip power-down (MDIO off); everything else is reserved. External resistors are recommended when the MAC may drive the pins during reset (this board has none; `phyprobe` applies the MCU's weak pulls and reads them back).
- PHY address is 0 to 7 (`PHYAD[2:0]`; frame `00AAA`). Preamble suppression is supported.
- Reset timing (p60, Table 7-7): supplies stable >= 10 ms before reset release; strap setup/hold 5 ns; wait >= 100 us after release before MDIO; >= 150 ms off-to-on with all supplies below 0.4 V; supply rise >= 200 us and monotonic. Datasheet power-on RC is 10 k / 10 uF; this board has 10 k / 100 nF (about 1 ms), but the firmware's own 20 ms reset covers it.
- **Reference clock (p64): 25 MHz, +-50 ppm. An external clock (oscillator) goes to XI (pin 61) with at least 2.5 V p-p swing (down to 1.5 V p-p with series capacitive coupling), maximum 3.3 V +5%; XO (pin 60) is left unconnected. A crystal goes between XI and XO with 22 pF to ground on each (Figure 10-1), ESR typ 40 ohm.**
- LDO controller (p64): P-channel MOSFET, 3.3 V source, VGS about -1.2 to -1.5 V at 500 mA.
- Supply current (p50, 1.2 V core): 211 mA at a 1000BASE-T link, 60.6 mA at 100BASE-TX, 7 mA at 10BASE-T, 0.8 mA in chip power-down.

**U5, the clock source (root cause, high confidence, not yet proven by a waveform or a rework):**
- Marking on the part: `YXC 25.000 619MEI`. Schematic part: Microchip `DSC1001DI5-025.0000`, a 25 MHz **oscillator**, 2.5 x 2.0 mm.
- BOM (`BOMM.csv` line 52): footprint column `X322525MMB4SI`. In YXC's numbering `X...` is a **passive crystal** (e.g. series YSX321SL: 3.2 x 2.5 mm, 4 pads) and `O...` is an oscillator (e.g. `O322525MHEA4SI`). JLCPCB substituted it because the BOM's JLCPCB-part column held Digi-Key numbers, not LCSC `C...` numbers. `Mega-CAN BOM Check 10-20-26.md` item 2 predicted exactly this.
- Board wiring (PCB nets, U5 centre 2510,2338 mils): pad 1 = VCC_ETH_P3V3 (the oscillator's enable), pad 2 = GND, **pad 3 = OUT to XI (net `61_ETH_XI`, only U5.3 and U23.61)**, pad 4 = VCC_ETH_P3V3. XO (U23 pin 60) is unconnected (`NetU23_60`).
- With a crystal fitted, one of its terminals sits on 3.3 V and the other on XI with no amplifier connected: it cannot oscillate, so the PHY never gets a clock and its digital core never runs. The analog LDO controller does not need that clock, which is why TP8 and LDO_O look healthy.

**Fix options (in order of preference):**
1. **Replace U5 with a real oscillator:** 25 MHz, +-50 ppm or better, 3.3 V CMOS output, 2.5 x 2.0 mm (2520), pin 1 = enable/standby (tie high), pin 2 GND, pin 3 OUT, pin 4 VDD. Original part: Microchip `DSC1001DI5-025.0000` (Digi-Key `998-1001DI5-025.0000`). One hot-air swap; then run the original `phyprobe`; expect `PASS: KSZ9031 answers at MDIO address 3` and a `link UP` line. Verify the pin 1 marking against the new part's datasheet before soldering.
2. **Use the crystal with the PHY's own amplifier** (no new part): cut U5 pad 1 from 3.3 V, wire it to XO (pin 60), add 22 pF from XI and from XO to ground. Very delicate (QFN pins 60/61), and the right load capacitance for this specific crystal is unconfirmed; fallback only.
3. **Quick proof before buying anything:** AC-couple a 25 MHz source (signal generator, 3 V p-p) through about 100 nF into XI; if MDIO then answers, the diagnosis is confirmed.
**Cheap confirmation:** a crystal here is 3.2 x 2.5 mm and overhangs the 2.5 x 2.0 mm land pattern (compare with U1, the 24 MHz TCXO next to it). A scope on XI would show no 25 MHz.

**What stays unknown until the clock exists:** whether the PHY itself, the magnetics (J9), the RJ45 wiring and the gigabit path all work; and the laptop port has not been proven against a known-good partner.

### 3.7 DFP, pyOCD and Zephyr facts (research notes)

- **DFP memory map:** boot flash `FCR_BFM` 0x08000000, 128 KiB (0x20000); config regions at 0x0A000000.. (read-only); ITCM 0, DTCM 0x20000000 (128 KiB). The board `.dts` says 72 MB of flash: fix for V2.
- **Connect = `ResetToPark`** (ResetExtension then ExitResetExtension); flash goes through the boot ROM's interactive mode and the FCW controller (erase = `FCW_CTRLA` 0x4, program = 0x3 per 1024-byte row from RAM 0x20020000). Details in `BRINGUP_SESSION_NOTES.md` section 10 (DFP research row).
- **Debug domain:** `DSU_DAL` = 0xFE (full access); TARGETID `0x09200053`; AP#0/AP#1 are both AHB MEM-APs (IDR `0x84770001`).
- **pyOCD 0.45.1** models the boot flash as one 0x20000-byte sector: the flash-erase bug (3.2). Its `FlashEraseChip` fails on Windows (writes `\key.bin`).
- **Zephyr base:** `C:\zephyr`, branch `mega-can` = `63fe68c` (2026-05-25, v4.4.0-14514) + Om's `zephyr-can-patch.diff` (banner `v4.4.0-14515-g7995e8b50b61`). Om's tree predates 2026-09-21 (the upstream commit `044b5f0b` that merged the same GCLK_PH_MAX fix). The clock driver's init-order issue (flag set before PLL lock, three init passes) is real in the source but the PLL locked on this board.
- **Known-good worktree:** `C:\Users\jonny\Projects\GIGE\CODE\megacan-known-good` at commit `601ee9f` (2026-09-24, Om's code, before the 2026-09-28 session); `app\build\zephyr\zephyr.hex` is its verified-good bringup image.

### 3.8 Ethernet MAC debug recipes (2026-12-01)

All read-only unless noted. Board powered and booted FIRST, then D plugged in (golden rule 1). Scripts are in `bench\` and use the repo `flash.py` target and pack.

| Question | Tool | What it shows |
|---|---|---|
| Is the ETH wrapper reset stuck? Are the GCLK channels/PLLs up? | `python bench\eth_regs.py` | ETH_CTRLA/SYNCB (SWRST pending = 1), GCLK gen 3, GCLK_PCHCTRL[54], OSCCTRL_STATUS |
| Does enabling GCLK channel 55 (GMAC_TSU) free the reset? | `python bench\eth_tsu_test.py` | **WRITES** PCHCTRL[55] = 0x43 on the running chip (undone by a reset) |
| MAC state and counters | `python bench\eth_mac_dump.py` | every non-zero ETH register with its SVD name. **The statistics registers clear on read.** `TBFR*` are RX size bins; transmit is `FT`, `OTLO`, `TBFT*`. |
| RX/TX descriptor rings | `python bench\eth_desc_dump.py` | ring base and 8 descriptors each (addr/flags and status words) |
| Do frames arrive / leave around a ping? | `python bench\eth_ping_counters.py` | reads (clears) counters, runs 4 pings, reads again. Windows caches a failed ARP lookup for seconds, so back-to-back pings are a weak test. |
| Interrupt storm? | `python bench\nvic_eth.py`, `python bench\isr_bits.py` | IRQ 202 enabled/pending/active; 300 consecutive ISR reads (a value that never changes = the flag is not being cleared) |
| Where is the CPU? | `python bench\where_is_pc.py` | halts and resumes 5 times, printing PC/LR/xPSR; map with `arm-zephyr-eabi-addr2line -f -e <build>\zephyr\zephyr.elf <addr>` |
| Running or halted? | `python bench\core_state.py` | pyOCD state, DHCSR, SysTick |
| SRAM ECC errors? | `python bench\mcramc_dump.py` | MCRAMC CTRLA (ECC on), INTSTA, error capture address/syndrome |

**gdb with symbols (decode driver and stack structures by name).** pyOCD's gdb server plus the SDK's gdb, on the ELF that is flashed:
```
python -m pyocd gdbserver -t pic32cz8110ca80208 --pack Microchip.PIC32CZ-CA80_DFP.1.7.219.pack -O connect_mode=attach -O frequency=1000000 -p 3333 --persist
arm-zephyr-eabi-gdb -batch -x cmds.gdb ethtest\build_diag\zephyr\zephyr.elf     (SDK: zephyr-sdk-1.0.1\gnu\arm-zephyr-eabi\bin)
```
with `cmds.gdb` such as `target remote :3333`, `print eth_data.stats.error_details`, `print ((struct net_if *)0x200202c8)->stats` (the iface address is in the diag log line "iface 1 (0x...)"), `info threads`, `detach`. Without `--persist` the server exits after the first gdb session. Stop the server (and any other pyocd/python) before running `flash.py`; only one program may use the probe. A hardware breakpoint (`hbreak <function>`, `continue`) halts the core: stop the server afterwards and check `core_state.py` that the core is running again.

**Datasheet facts learned (DS60001749L, now in `docs\`):**
- ETH ISR (32.8.14) is **write-to-clear**; clear the bits, then read back before leaving the ISR.
- SRAM has ECC (MCRAMC, 64-bit words); `FUCFG RAM_INIT_ENB` (factory default 1) makes the boot ROM enable ECC and initialise all RAM. The Ethernet DMA reaches the data RAM (MCRAMC port 1) and the TCM (Figure 10-1). Our run logged no ECC errors.
- Memory map: boot flash 2 x 64 KB at 0x08000000-0x0801FFFF, program flash from 0x0C000000. NVIC: ETH queue 0 = IRQ 202.
- The ETH wrapper software reset needs GCLK channel 55 (GMAC_TSU) running (found on the bench; not stated in the text we searched).
- A descriptor ring aligned to only 4 bytes made the MAC DMA return HRESP errors; 64-byte alignment works.

## 4. Test log: what worked, what didn't, what's untested

Detailed rows with times are in `BRINGUP_SESSION_NOTES.md` section 10. Summary as of 2026-11-17:

| Area | Result | Notes |
|---|---|---|
| SWD on a blank chip | WORKS | CPUID `411fc272`, core sleeping (11-12) |
| First flash of a blank chip (11-12 phyprobe) | PROBABLY CORRECT | never read back, so unproven; every later flash is known to be corrupt |
| Flash on a chip with an old image (old `flash.py`) | **BROKEN** | silent corruption, section 3.2 |
| Park with SW1 + 4 SWCLK pulses (`coldplug.py`) | WORKS | 2 of 2 runs; then flash + verify PASS |
| Park with SWCLK held low, no pulses; power-cycle; attach modes; `DebugPortStart` disabled; generic target; `flash.py` retry loops; 3 s / 30 s off times; 4.4 V vs 5.0 V | DID NOT WORK | all `FAULT ACK`; do not retry |
| SW1 held down during connect | DID NOT WORK | DBGACK = 0 |
| Flash + verify of the known-good bringup (`601ee9f`) | WORKS | `[verify] PASS`, 38548 bytes |
| **`flash.py` directly on a running healthy chip (no park), D attached after boot, UART connected** | **WORKS** | 00:27: phyprobe, `[verify] PASS`, 26372 bytes |
| UART console (115200 8N1, J4-41 -> probe RX) | **WORKS with DTR on** | 2550 bytes, incl. injected test lines. With DTR off the probe drops everything |
| Debug attach to a RUNNING verified image (Om's flow) | **WORKS** | 23:47: memory reads OK, PLL0 locked, GCLK0 on DPLL0, SysTick counting, SERCOM0 transmitting, no faults |
| Does a verified image run? | **YES (known-good bringup)** | live register reads + UART text: it prints `CAN: can0->can5 FAILED (-116)` about every 0.5 s and a report every 64 iterations. FAILED is expected at 4.4 V (CAN transceivers under-powered) and without the bridge wire; its LED toggles only on a pass |
| Clock-driver stall theory (BRINGUP_SESSION_NOTES 11.3) | **REFUTED for the known-good image** | PLL0LOCK=1, GCLK0/1/2 on DPLL0, no faults. The driver ordering is still real in the source but did not bite here. The 11-12/13 `phyprobe` silence remains unexplained |
| Offline error-handling tests (`python bench\test_mcdbg.py`) | PASS 4/4 | |
| `flash.py` on hardware | success path WORKS (00:27); `No ACK` classified correctly (00:13); `FAULT ACK` path of `flash.py` not yet exercised | |
| Other probes (PICkit 5 / J-Link / Atmel-ICE) | NOT TESTED | none on hand |
| Flashing an image > 128 KiB | NOT TESTED | the DFP maps only 128 KiB of boot flash |
| `phyprobe` boot output (SW1-tap capture, DTR on) | WORKS | banner, strap lines, MDIO scan all print (00:30) |
| `phyprobe_sweep` (19 strap sets + TP1 test) | **RAN 01:07: 0 of 19 trials answered** | all 16 MODE values, no readback mismatch; straps ruled out. TP1 reading pending |
| Reset tap (SW1) starts a freshly flashed image | **WORKS, also with D still attached** | confirmed on purpose 2026-12-01 (motortest, ethtest, phyprobe) |
| **KSZ9031 PHY answers on MDIO** | **WORKS since U5 was replaced (12-01); the rows below are history** | FAILED before: | TP6 3.4 V, TP8 1.2 V, RESET_N 3.4 V, LDO_O 1.9 V (all OK); straps ruled out (19 trials). **U5 (marking `YXC 25.000 619MEI`, BOM `X322525MMB4SI`) is a passive crystal, not the DSC1001 oscillator: the PHY gets no 25 MHz clock.** Fix: replace U5 with a 25 MHz 3.3 V CMOS oscillator (2520, pin 1 enable), then rerun the original `phyprobe` |
| Ethernet link / gigabit | **1000BASE-T link WORKS (12-01); MAC receive still rejects frames** | before U5: | blocked by the missing PHY clock: U5 is a crystal (3.6). Re-test after U5 is replaced |

## 5. Open questions
1. **ANSWERED 12-01 (yes, address 3, 1000BASE-T link).** After U5 is replaced: does the original `phyprobe` answer at MDIO address 3, and does the link come up at 1000 Mbit with the cable in J9? Then `ethtest` (ping, UDP echo, `net stats` CRC errors stay 0)?
2. **ANSWERED 12-01 (works).** Reset tap with D still attached: the 2026-11-18 01:07 run started a freshly flashed image after an SW1 tap, but the user is not sure D was plugged in. Test it once on purpose.
3. **Cold power-on capture:** one capture (supply ON with the watcher already listening, DTR on) got 0 bytes, while an SW1-tap capture of the same image got 410. Reproduce with a second cold power-on.
4. **Supply-current states:** about 0.03 A, about 0.06 A and about 0.16 A at 4.4 V. What selects each is not established (inference only: 0.03 A = PE7 driving PHY reset low).
5. **Om's setup:** which probe, which Zephyr commit, did the probe have nRESET? (His tree predates 2026-09-21.)
6. **Was the 2026-11-12 `phyprobe` flash correct?** (Onto a blank chip, never read back; its "silence" was the DTR problem.)
7. **CAN works at 5.0 V (12-02, `CAN_AND_LEG_BRINGUP.md`).** 5 V items (not Ethernet): CAN transceivers are under-powered at 4.4 V; U7's EN pin is unconnected and 5.0 V on P8 may wake the buck (V2_LESSONS P1/P4); R1 = 470 k gives a 3.42 V rail; USB is inconsistent between schematic and PCB; run Altium's own Un-Routed Net check.
8. **Laptop Ethernet port** (RTL8153) has never been proven against a known-good partner.

## 6. Error messages (what `flash.py` and `bench\coldplug.py` print)

| Exit | Message | Likely cause | Do this |
|---|---|---|---|
| 2 | no debug probe found | probe USB out / re-enumerating / held by another pyOCD | replug, wait 5 s, `pyocd list`, close other sessions |
| 3 | chip did not answer on SWD (No ACK) | board off, D cable off the probe, SD/SC loose or swapped | check power, D socket, J2-2/J2-4/J2-19 |
| 4 | debug link up but memory access refused (FAULT ACK) | chip running, not parked | `python bench\coldplug.py`, then rerun at once |
| 5 | image not found / not hex / empty / outside 0x08000000-0x0801FFFF / DFP pack missing | wrong path, not built, wrong address map | build the app; pass `zephyr.hex` |
| 6 | erase did not blank the flash | write-protect, boot config, failed erase | `bench\dsu_read.py` for FCW_STATUS; `bench\erase_test.py` |
| 7 | verify FAILED | erase not effective, or SWD data errors | **do not run it**; re-park and reflash; `bench\flash_map.py` |
| 8 | whole-chip erase cannot run on Windows | DFP writes `\key.bin` | not offered; use the block erase |
| 9 | NOT PARKED / core would not halt / debug domain did not power up | SW1 not held at the pulses, or released too early/late, or still held at connect | rerun; hold SW1 in the lead-in, release on the beeps |
| 1 | unexpected failure | not seen before | re-park, retry once; log the full output before changing anything |

## 7. V2 recommendations (debug and programming)
- Route **nRESET to a standard 10-pin SWD header** (1.27 mm, 2x5) or a Tag-Connect footprint and use a probe
  that drives it. Then no SW1 dance and no `coldplug.py`.
- Populate the debug header and a **3-pin UART header** (or an onboard USB-UART); see `V2_LESSONS_LEARNED.md`
  D1 to D3.
- Boot-stage LEDs driven **before** clock init so a hang is visible (D4).
- Fix the board `.dts` flash size (it says 72 MB; the DFP maps 128 KiB boot flash) so the linker and `flash.py`
  agree.
- Keep `flash.py`'s verify step. A flash tool that prints "done" without reading back cost us days.
- **Make the PHY clock source robust:** lock U5 to one exact oscillator MPN with a footprint that cannot take a crystal, or route XO so either a crystal (with 22 pF caps) or an oscillator can be fitted. Put the LCSC `C...` number in the BOM's JLCPCB-part column for every line so JLC cannot auto-match.
- **Add test points where we needed to look and could not:** the 25 MHz clock at XI, the 24 MHz at XIN, MDC and MDIO, the strap pins, and a labeled TP for LDO_O. Pads hidden under a part (U5) cannot be probed; the exposed via we used for LDO_O was luck.
- **Print the reason:** every tool should say why it failed (the `McError` pattern in `bench\mcdbg.py`) and every UART reader should state its DTR setting.

## 8. Files (all tracked; `bench\` not `tools\`, because `/tools` is gitignored for the west workspace)

| File | Purpose | Writes to the chip? |
|---|---|---|
| `flash.py` | the flashing tool: preflight, 4 KiB erase, program, verify, classified errors | yes |
| `bench\coldplug.py` | park the chip (SW1 + 4 SWCLK pulses) | no |
| `bench\mcdbg.py` | shared constants, `McError`, `classify()`, `check_hex()` | no |
| `bench\test_mcdbg.py` | offline tests for the error handling | no |
| `bench\dpstat.py` | debug-port status read (power acks, IDs) | no |
| `bench\dsu_read.py` | raw DSU/boot-ROM register reads | no |
| `bench\flash_map.py`, `bench\flash_who.py` | compare flash to a hex (per 1 KiB row) / to known images | no |
| `bench\erase_test.py` | prove the 4 KiB erase unit (erases one block) | **yes (one 4 KiB block)** |
| `bench\bringup_watch.ps1` | log COM5 + Ethernet 3 for N seconds | no |
| `bench\park_flash.py` | wrapper for `flash.py --regs` (old name) | yes |
| `phyprobe\` | **reference** PHY probe (fixed straps, MDIO scan, link watch). Untouched, flash it to go back | via `flash.py` |
| `phyprobe_sweep\` | strap sweep (19 strap sets) + TP1 125 MHz test; see its README | via `flash.py` |
| `bench\catch_boot.ps1`, `bench\hold_swclk_low.py` | earlier park attempts (did not work, kept as history) | no |
| `bench\scope.py` | Siglent scope control | no |

## 9. Checklist when programming new code
1. Build; confirm the hex is inside 0x08000000-0x0801FFFF (`flash.py` checks).
2. Park (`bench\coldplug.py`), then `python flash.py <hex>`. Insist on `[verify] PASS`.
3. Supply OFF, unplug D, power on, `bench\bringup_watch.ps1`; watch D6.
4. Log the result in `BRINGUP_SESSION_NOTES.md` section 10 and in section 4 above, including what did NOT work.
