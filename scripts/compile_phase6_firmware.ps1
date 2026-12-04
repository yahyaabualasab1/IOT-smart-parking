param(
    [Parameter(Mandatory)][string]$ArduinoCli,
    [string]$WorkDirectory = (Join-Path $env:TEMP 'smart-parking-esp32-compile'),
    [string]$Board = 'esp32:esp32:esp32'
)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$firmware = Join-Path $project 'firmware'
$cli = (Resolve-Path -LiteralPath $ArduinoCli).Path
New-Item -ItemType Directory -Path $WorkDirectory -Force | Out-Null
$run = Join-Path (Resolve-Path -LiteralPath $WorkDirectory).Path ([guid]::NewGuid().ToString('N'))
foreach ($mode in 'standalone', 'mqtt') {
    foreach ($device in 'esp32-park', 'esp32-gate') {
        $name = if ($device -eq 'esp32-park') { 'ParkController' } else { 'GateController' }
        $sketch = Join-Path (Join-Path $run $mode) $name
        New-Item -ItemType Directory -Path $sketch -Force | Out-Null
        # Arduino CLI requires the main .ino to match the folder name; Wokwi uses sketch.ino.
        Copy-Item -LiteralPath (Join-Path $firmware "$device/sketch.ino") -Destination (Join-Path $sketch "$name.ino")
        if ($mode -eq 'mqtt') {
            Copy-Item -LiteralPath (Join-Path $firmware 'mqtt_transport.h') -Destination $sketch
            Copy-Item -LiteralPath (Join-Path $firmware 'mqtt_local.h.example') -Destination (Join-Path $sketch 'mqtt_local.h')
        }
        & $cli compile --fqbn $Board --jobs 2 $sketch
        if ($LASTEXITCODE -ne 0) { throw "Compilation failed: $device ($mode)" }
        Write-Output "PASSED firmware compilation: $device ($mode)"
    }
}
