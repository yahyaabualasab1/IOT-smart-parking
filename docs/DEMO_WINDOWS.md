# Phase 6 Windows demo runbook

Use Windows x64 with Python 3.12, Node.js 22.12 or newer on a supported release line, and native Eclipse Mosquitto. Validation used Python 3.12.10, Node.js 24.14.0, npm 11.9.0, and Mosquitto 2.1.4. Keep this demo on loopback. The development launch below uses HTTP 8001 and Vite 5174 so it can coexist with the earlier demo on 8000 and 5173.

## One-time setup

Use a dedicated virtual environment and the locked Python dependencies. No `PYTHONPATH` overlay is required. The first install fetches the wheels, including RapidOCR's packaged model. Use a folder on a drive with space. The commands below use D: as on the validation computer.

```powershell
$project = 'C:\Users\lenovo\Desktop\IOT_project\smart-parking'
$toolRoot = 'D:\Codex\smart-parking-phase6'
New-Item -ItemType Directory -Path $toolRoot -Force | Out-Null
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
py -3.12 -m venv (Join-Path $toolRoot 'python')
$python = Join-Path $toolRoot 'python\Scripts\python.exe'
& $python -m pip install -r (Join-Path $project 'backend\requirements-phase6.txt')
& $python -m pip check
Set-Location (Join-Path $project 'frontend')
npm.cmd ci
npm.cmd run build
```

## Startup in order

Before starting, check that ports 18883, 8001 and 5174 are free. If a matching authenticated demo broker is already running on 18883, reuse it. If a different process owns a port, use a free port and change the matching client settings. Leave existing services and databases alone.

**Terminal 1 — authenticated Mosquitto**

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking\backend'
$python = 'D:\Codex\smart-parking-phase6\python\Scripts\python.exe'
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
& $python ..\simulator\prepare_mqtt_demo.py --port 18883
& 'C:\Program Files\mosquitto\mosquitto.exe' -c .\.mqtt-dev\mosquitto.conf
```

This provisions a local ignored `.env.mqtt`, hashed broker credentials, and device ACLs. The command preserves a complete existing profile on the same port. If it reports a mismatch or incomplete profile, inspect the existing configuration and continue in a separate demo directory rather than deleting it.

**Terminal 2 — development database and backend**

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking\backend'
$python = 'D:\Codex\smart-parking-phase6\python\Scripts\python.exe'
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
$env:PARKING_DATABASE_URL = 'sqlite:///./smart_parking_mqtt_dev.db'
& $python -m alembic upgrade head
& $python seed.py
$env:PARKING_HOURLY_RATE = '12.00'
& $python run_dev.py --env-file .env.mqtt --port 8001
```

The configured rate is a demonstration value. If your private profile declares a rate, that value takes precedence. Use the same isolated database value in the migration command and profile. This step keeps existing sessions. It does not reset a full or previously used demo lot.

**Terminals 3 and 4 — one controller per terminal**

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking\backend'
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
& 'D:\Codex\smart-parking-phase6\python\Scripts\python.exe' ..\simulator\park_sim.py --env-file .env.mqtt --initial EMPTY
```

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking\backend'
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
& 'D:\Codex\smart-parking-phase6\python\Scripts\python.exe' ..\simulator\gate_sim.py --env-file .env.mqtt
```

**Terminal 5 — built frontend through the local proxy**

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking\frontend'
$env:VITE_DEV_PROXY_TARGET = 'http://127.0.0.1:8001'
npm.cmd run preview -- --host 127.0.0.1 --port 5174 --strictPort
```

Open [the dashboard](http://127.0.0.1:5174) and paste the value of `PARKING_DEV_ADMIN_TOKEN` from the same private `backend/.env.mqtt`. Viewers can monitor the demo using their own token. Use the admin token privately in [Swagger](http://127.0.0.1:8001/docs) to send development passage and clearance events.

## Demonstrate one vehicle

1. In Parking, verify that all four available bays have a fresh `EMPTY` reading. Check that PARK and GATE are online. The cameras should remain `Unknown` for connectivity.
2. From `backend` in another terminal, prepare the API calls and upload the entrance JPEG. The admin credential is read directly from the private profile.

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking\backend'
$python = 'D:\Codex\smart-parking-phase6\python\Scripts\python.exe'
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
$base = 'http://127.0.0.1:8001'
$api = "$base/api/v1"
$adminToken = & $python -c 'from dotenv import dotenv_values; import sys; print(dotenv_values(sys.argv[1])[sys.argv[2]])' .env.mqtt PARKING_DEV_ADMIN_TOKEN
$headers = @{ Authorization = "Bearer $adminToken" }
Remove-Variable adminToken

function Wait-GateAck($id) {
    if (-not $id) { throw 'The backend returned no gate command.' }
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        $gate = Invoke-RestMethod "$api/gates/commands/$id" -Headers $headers
        if ($gate.status -eq 'ACKNOWLEDGED') { return }
        Start-Sleep -Milliseconds 250
    }
    throw 'The gate did not acknowledge the command.'
}

$entry = & $python ..\simulator\camera_sim.py entrance ..\simulator\anpr_samples\frontal.jpg --env-file .env.mqtt --backend-url $base | Out-String | ConvertFrom-Json
Wait-GateAck $entry.gate_command.id
$passage = @{ session_id = $entry.session.id; plate_number = 'AB1234' } | ConvertTo-Json -Compress
```

3. Simulate entrance passage and then clearance. After the entrance closes, type `P1 OCCUPIED` in the PARK console, or use the space shown in `$entry.session.space_id`.

```powershell
Invoke-RestMethod "$api/simulate/entry/passage" -Method Post -Headers $headers -ContentType 'application/json' -Body $passage
$entranceClose = Invoke-RestMethod "$api/simulate/gates/entrance/crossing-clear/$($entry.gate_command.id)" -Method Post -Headers $headers
Wait-GateAck $entranceClose.id
```

4. Upload the exit image. After the exit `OPEN` acknowledgement, simulate exit passage and clearance. Check the recorded duration and fee.

```powershell
$exitCapture = & $python ..\simulator\camera_sim.py exit ..\simulator\anpr_samples\frontal.jpg --env-file .env.mqtt --backend-url $base | Out-String | ConvertFrom-Json
Wait-GateAck $exitCapture.gate_command.id
$completed = Invoke-RestMethod "$api/simulate/exit/passage" -Method Post -Headers $headers -ContentType 'application/json' -Body $passage
$exitClose = Invoke-RestMethod "$api/simulate/gates/exit/crossing-clear/$($exitCapture.gate_command.id)" -Method Post -Headers $headers
Wait-GateAck $exitClose.id
$completed | Select-Object space_id, status, parking_duration, fee
```

5. After completion, type `P1 EMPTY` in PARK. Observe the green LED state and the available bay in the dashboard. The acknowledgement alone never confirms passage.

## Run the checks

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking\backend'
$python = 'D:\Codex\smart-parking-phase6\python\Scripts\python.exe'
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
$env:PARKING_MQTT_LIVE_TEST = '1'
& $python -m pytest -q
& $python evaluate_anpr.py
Set-Location ..\frontend
npm.cmd run test
npm.cmd run typecheck
npm.cmd run build
```

The optional browser smoke test starts its own native broker and FastAPI on dynamically selected loopback ports, uses a fresh SQLite database, and serves the built frontend via Vite preview. It runs the camera simulator CLI and both controller transports. Set the path to a portable `puppeteer-core` install and your existing Chromium browser:

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking'
$browserTools = 'D:\Codex\smart-parking-phase6\browser'
npm.cmd install --prefix $browserTools --save-exact puppeteer-core@24.43.1
$env:P6_PUPPETEER = Join-Path $browserTools 'node_modules\puppeteer-core'
$env:P6_CHROMIUM = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
& 'D:\Codex\smart-parking-phase6\python\Scripts\python.exe' .\scripts\phase6_browser.py
```

If login shows a backend failure, first open `http://127.0.0.1:8001/health` and compare the actual server port with `VITE_DEV_PROXY_TARGET`. If you receive a 401, use the token from the profile actually loaded by that backend. Keep existing database files intact while troubleshooting.
## Optional physical entrance camera

From `backend` with the Phase 6 Python environment, pause the browser stream and run
`python camera_bridge.py 192.168.1.9` with the current private camera IP.
The laptop must be allowed by the camera firmware. Preview reads up to five JPEGs in
memory and requires two consecutive matching real OCR results. Agreement can still
be wrong. Use fictional plates and the simulated gate for bench tests.

For one entrance request, first start the local REAL demo on 127.0.0.1 port 8001
as described above. For a P1-only test use `park_usb.py` instead of the PARK
simulator and verify only P1 has fresh EMPTY telemetry. The normal allocator
still considers all four bays. Run `python camera_bridge.py 192.168.1.9 --submit`.
The bridge sends one matching JPEG with the entrance token from `.env.mqtt`.
The backend performs recognition and authorization independently. Check the
dashboard before retrying an uncertain request. This command never reports
passage or clearance. Stop previewing real plates before starting the test.

### P1 entrance servo bench test

Keep the barrier linkage off. Verify the GATE board and PARK board ports
each time. Opening a serial port or reconnecting power can reset the board
and command the startup angle. Keep the movement area clear. Use an external
regulated servo supply and common ground as described in HARDWARE_READINESS.md.

Use the local demo above with pyserial 3.5 and standalone GATE firmware.
Stop gate_sim.py and any serial monitor. Run park_usb.py on the verified
PARK port instead of park_sim.py. Confirm that only P1 is available.
From backend, replace the example IP and GATE port with verified values.

    python camera_bridge.py 192.168.1.9 --submit --gate-port COM7

This can move the servo. Only an approved P1 capture starts a short-lived
MQTT client for the returned entrance OPEN ID. A USB status mismatch,
expiry or timeout can leave a pending session. Inspect the dashboard and
actual position before any retry. The device goes offline after the attempt.
A controller reply indicates a commanded position only. There is no automatic
passage or closing. For an unloaded bench demo only, follow the explicit
development passage and clearance procedure above. After verifying the
crossing is still clear, use the new, unexpired CLOSE command ID:

    python ../simulator/gate_usb.py --env-file .env.mqtt --serial-port COM7 --command-id <close-uuid> --action CLOSE --clearance-confirmed

### Exit camera and servo (P1 bench)

The default direction remains entrance. For the second camera use its own
current LAN IP and the exit profile. From backend, preview first:

    python camera_bridge.py <exit-camera-ip> --direction exit

Only with a matching ACTIVE demo session, both USB programming jumpers
(EN and IO0) removed, UART programming leads disconnected, the GATE firmware
running normally, and the unloaded servo path clear, request physical opening:

    python camera_bridge.py <exit-camera-ip> --direction exit --submit --gate-port <gate-port>

This uses PARKING_CAMERA_EXIT_TOKEN and cam-exit-01. The camera stays on
the private LAN. The USB gate bridge requires an approved P1 PENDING_EXIT
session and the matching exit command ID. Acknowledgement only reports the
commanded position. Record exit passage separately in the demo, then verify
clearance and use the exit crossing-clear event to obtain a fresh CLOSE ID:

    python ../simulator/gate_usb.py --direction exit --env-file .env.mqtt --serial-port <gate-port> --command-id <close-uuid> --action CLOSE --clearance-confirmed

Never use the programming port for gate commands while the board is a USB
adapter for the camera. Verify each board identity again after reconnecting.

### Optional live dashboard for the physical Windows bench

Install requirements-dashboard.txt. With the development MQTT backend stopped,
create backend/.mqtt-dev/monitor.json (ignored) using the confirmed GATE
port and the two reserved camera addresses. Example:

    {"entrance":"192.168.1.10","exit":"192.168.1.11","port":"COM9"}

Start run_dev.py with .env.mqtt as above. The monitor only runs in development
with MQTT enabled and device mode other than simulated. Remove the file and
restart before simulation, programming or changing boards. Check port and
DHCP assignments after reconnecting. Use the standalone GATE sketch.
The dashboard samples camera /status and USB STATUS about every two seconds.
Online means a valid response, not a successful recognition or measured arm
position. A failed poll hides positions and marks recent replies stale. After
seven seconds without a successful response the device is offline. These
probes do not issue movement commands or change gate ACKs, sessions or captures.

### One supervised, arm-free servo demonstration

Only on the development bench with both servo arms physically removed, shafts
clear, stationary cameras and the live monitor verified. No connected barrier.
From backend run once per demonstration after confirming those conditions:

    python bench_cycle.py --unloaded-clear-bench

Present the synthetic ABC0123 plate to entrance, then remove it. After the
entrance cycle and when P1 is empty, present the plate at exit. Each direction
needs two matching real OCR results, matching server authorization, P1 and an
acknowledged OPEN. Five seconds later the program checks the USB report and
runs development-only simulated passage and crossing-clear events. This updates
the local session and demo fee. Only a matching approved CLOSE can return the
bare shaft. This does not sense a real vehicle or verify a physical crossing.
The process stops after one pair or a ten-minute recognition window. Ctrl+C
stops waiting. If interrupted, inspect the gate and session before retrying.
Never run concurrently with other gate drivers or on a physical barrier.

### Continuous P1 card demonstration (unloaded shafts only)

This mode starts with the local development server when the ignored
backend/.mqtt-dev/monitor.json contains "unloaded_demo": true. Only enable it
on a supervised clear table with the arms physically removed. Turn it off by
setting this field to false and restarting before changing hardware or leaving
the bench unattended. Never use it with a barrier. No clearance sensor is present.
Use the real ANPR .env.mqtt profile, local broker, PARK bridge and physical
monitor. Do not start bench_cycle.py, camera_bridge submission or another
gate driver in parallel.

Show a synthetic test plate at the entrance when P1 is available. Three matching
readings from different frames and backend authorization request OPEN. Remove
the card completely. At least five seconds after the OPEN acknowledgement,
three successive distinct valid frames with a changed scene and no detected
plate candidate allow a development-only simulated passage and simulated
clearance. This updates the demo session and fees. Present the same plate to
the exit camera when P1 is empty and the session is ACTIVE. Remove the card
again. After exit and a fresh EMPTY reading the next entry can begin.
No plate values or images are stored by the watcher itself. The authenticated
overview exposes bench_cycle and bench_frames. On paused_check_session,
inspect the controller and session before restarting. No movement is replayed.
