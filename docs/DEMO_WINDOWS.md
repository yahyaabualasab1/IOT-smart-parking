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
