# bringup_watch.ps1 -- watch the board's UART (COM5) and the laptop's Ethernet port at the same time.
#
# Start it BEFORE powering the board, then power on. It records, with timestamps:
#   - every byte the board prints on UART (phyprobe's report)
#   - every change in the Ethernet adapter's status / link speed
#   - whether the adapter received ANY bytes (proves the laptop port "hears" something)
#
# Usage (PowerShell):
#   powershell -ExecutionPolicy Bypass -File bench\bringup_watch.ps1            # 120 s, COM5, "Ethernet 3"
#   powershell -ExecutionPolicy Bypass -File bench\bringup_watch.ps1 -Seconds 300
param(
    [int]$Seconds = 120,
    [string]$Port = 'COM5',
    [string]$Adapter = 'Ethernet 3',
    [string]$Log = "$PSScriptRoot\bringup_watch.log"
)

function Stamp { (Get-Date).ToString('HH:mm:ss.fff') }
$out = [System.IO.StreamWriter]::new($Log, $false); $out.AutoFlush = $true
function Say($msg) { $line = "[$(Stamp)] $msg"; Write-Host $line; $out.WriteLine($line) }

# --- open the UART -------------------------------------------------------------
$p = New-Object System.IO.Ports.SerialPort $Port, 115200, 'None', 8, 'One'
# DTR must be ON: the Raspberry Pi Debug Probe only forwards received UART data to USB while the host asserts DTR
# (PuTTY does this by default). With DTR off every board byte is silently dropped. (Found 2026-11-18.)
$p.DtrEnable = $true
try { $p.Open() } catch { Say "ERROR: cannot open $Port ($($_.Exception.Message)). Close PuTTY?"; $out.Close(); exit 1 }
Say "UART $Port open=$($p.IsOpen) @115200 8N1"

# --- baseline of the Ethernet adapter ------------------------------------------
$s0 = Get-NetAdapterStatistics -Name $Adapter
$a  = Get-NetAdapter -Name $Adapter
$lastState = "$($a.Status) $($a.LinkSpeed)"
Say "ETH '$Adapter' start: $lastState  (rx bytes so far: $($s0.ReceivedBytes))"
Say "Listening for $Seconds s. POWER THE BOARD ON NOW."

$uartBytes = 0; $uartText = ""; $everUp = $false; $bestSpeed = ""
$end = (Get-Date).AddSeconds($Seconds)
while ((Get-Date) -lt $end) {
    $chunk = $p.ReadExisting()
    if ($chunk) {
        $uartBytes += $chunk.Length; $uartText += $chunk
        foreach ($l in ($chunk -split "`r?`n")) { if ($l.Trim()) { Say "UART | $l" } }
    }
    $a = Get-NetAdapter -Name $Adapter
    $state = "$($a.Status) $($a.LinkSpeed)"
    if ($state -ne $lastState) {
        Say "ETH  | $lastState  ->  $state"
        $lastState = $state
        if ($a.Status -eq 'Up') { $everUp = $true; $bestSpeed = $a.LinkSpeed }
    }
    Start-Sleep -Milliseconds 200
}
$p.Close()

# --- summary --------------------------------------------------------------------
$s1 = Get-NetAdapterStatistics -Name $Adapter
$rx = $s1.ReceivedBytes - $s0.ReceivedBytes
Say "================ SUMMARY ================"
Say "UART bytes received : $uartBytes"
Say "ETH final state     : $lastState"
Say "ETH ever linked     : $everUp $(if ($everUp) { "($bestSpeed)" })"
Say "ETH rx bytes (delta): $rx"
if     ($everUp -and $bestSpeed -match '1 Gbps') { Say "RESULT: GIGABIT link (1000BASE-T)" }
elseif ($everUp -and $bestSpeed -match '100')    { Say "RESULT: 100 Mbps link (megabit, gigabit did not negotiate)" }
elseif ($everUp)                                 { Say "RESULT: link at $bestSpeed" }
else                                             { Say "RESULT: NO LINK" }
if ($uartText -match 'PASS: KSZ9031 answers at MDIO address (\d+)') { Say "PHY: alive at MDIO address $($Matches[1])" }
elseif ($uartText -match '0xFFFF')  { Say "PHY: no answer on MDIO (all 0xFFFF)" }
elseif ($uartBytes -eq 0)           { Say "UART: SILENT -- board did not print anything" }
Say "log: $Log"
$out.Close()
