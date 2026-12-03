# phyprobe_sweep: KSZ9031 strap sweep + TP1 clock test

Companion to `../phyprobe/` (the **reference**, left untouched; to go back to it, build and flash `phyprobe` as
usual). Written 2026-11-18 because `phyprobe` found the PHY silent on MDIO (every read `0xFFFF`) while power
(TP6 3.4 V, TP8 1.2 V) and RESET_N (3.4 V) were fine.

## What it does
1. **Phase 1:** 19 trials. Each trial resets the PHY with a different strap set and scans MDIO:
   - 4 x MODE `0001` (GMII/MII, the valid value) with every CLK125_EN / PHYAD2 combination,
   - then MODE `0000`..`1111` (all others) with CLK125_EN = 0, PHYAD2 = 0.
   The strap pins are read back before each release; a mismatch is flagged `[STRAP READBACK MISMATCH]`.
2. **Phase 2 (TP1 test):** MODE `0001` + CLK125_EN = 1 for 45 s. Put a multimeter (DC) on **TP1**
   (PHY pin 55, CLK125_NDO): about **1.6 V** = the PHY is clocked and running; **0 V or 3.3 V steady** = it is not.
3. **Phase 3:** if any trial got an answer, it re-runs that strap set and behaves like `phyprobe` (register dump,
   link watch). Otherwise it prints what is left to check and blinks the LED slowly.

## Build / flash / run (see FLASHING_AND_DEBUG_GUIDE.md section 0 for the order of operations)
```powershell
# build (from C:\zephyr, venv on PATH)
west build -p always -b mega_can C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr\phyprobe_sweep -d C:\Users\jonny\Projects\GIGE\CODE\Mega-CAN-Driver-zephyr\phyprobe_sweep\build
# flash: board ON and booted, THEN plug D in
python flash.py phyprobe_sweep\build\zephyr\zephyr.hex
# run: supply OFF, unplug D, supply ON; watch the UART with DTR on (bench\bringup_watch.ps1 or PuTTY)
```
Straps are only ever set with the MCU's **weak internal pulls** (never push-pull), so the MCU cannot fight the
PHY's RXD outputs after reset release.

## Reading the result
| Output | Meaning |
|---|---|
| a trial prints `KSZ9031 ANSWERS` | the PHY is alive; the strap set that worked tells us what to change |
| no trial answers, TP1 about 1.6 V | PHY runs: the MDC/MDIO path or MDIO timing is the suspect |
| no trial answers, TP1 steady | PHY not running: 25 MHz clock (U5), or the PHY itself |

Status and results: BRINGUP_SESSION_NOTES.md section 10.
