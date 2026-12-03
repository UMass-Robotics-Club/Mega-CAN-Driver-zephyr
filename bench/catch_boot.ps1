# catch_boot.ps1 -- catch the PIC32CZ core in the boot ROM right after power-on, halt it, dump state.
#
# Why: once the app runs, every SWD memory access returns FAULT ACK (even 0xE000ED00), and the
# Raspberry Pi Debug Probe has no nRESET wire, so "attach + halt" / "reset halt" are impossible.
# Connecting in the first moments after power-on (boot ROM still in control) works.
#
# Usage: start this, THEN power-cycle the board with the SWD (D) cable connected.
#   powershell -ExecutionPolicy Bypass -File bench\catch_boot.ps1 [-Seconds 90]
param([int]$Seconds = 90)

$env:Path = "C:\zephyr\.venv\Scripts;$env:Path"
Set-Location (Split-Path $PSScriptRoot -Parent)
$pack = 'Microchip.PIC32CZ-CA80_DFP.1.7.219.pack'

# Registers dumped once the core is halted:
#   0xE000ED04 ICSR  0xE000ED08 VTOR  0xE000ED28 CFSR  0xE000ED2C HFSR  0xE000ED34 MMFAR  0xE000ED38 BFAR
#   0x44040010 OSCCTRL_STATUS (b0 XOSCRDY, b8 DFLLRDY, b24 PLL0LOCK)   0x44040014 XOSCCTRLA   0x44040040 PLL0CTRL
#   0x44050020.. GCLK_GENCTRL[0..2] (SRC = bits 3:0)   0x4405200C/10 MCLK_CLKDIV0/1
#   0x08000000 app vector table (expect 0x20021050, 0x08001249)
$cmds = @(
  'status', 'halt', 'reg',
  'read32 0xE000ED04', 'read32 0xE000ED08', 'read32 0xE000ED28', 'read32 0xE000ED2C',
  'read32 0xE000ED34', 'read32 0xE000ED38',
  'read32 0x44040010', 'read32 0x44040014', 'read32 0x44040040',
  'read32 0x44050020 12', 'read32 0x4405200C 8',
  'read32 0x08000000 16'
)
$c = $cmds | ForEach-Object { '-c'; $_ }

$end = (Get-Date).AddSeconds($Seconds); $n = 0
Write-Host "[catch] retrying SWD connect for $Seconds s -- POWER-CYCLE THE BOARD NOW"
while ((Get-Date) -lt $end) {
  $n++
  $out = & pyocd commander -t pic32cz8110ca80208 --pack $pack -O resume_on_disconnect=false @c 2>&1 | ForEach-Object { "$_" }
  if (($out -join "`n") -match 'e000ed04:') {
    Write-Host "[catch] CONNECTED on attempt $n at $((Get-Date).ToString('HH:mm:ss.fff'))"
    $out | Where-Object { $_ -notmatch 'At line|CategoryInfo|FullyQualified|~~~|^\+' } | ForEach-Object { Write-Host $_ }
    exit 0
  }
  if ($n % 5 -eq 1) { Write-Host "[catch] attempt $n : $((($out | Select-String 'Error|error' | Select-Object -First 1)) -replace '\s+',' ')" }
}
Write-Host "[catch] gave up after $n attempts"
exit 1
