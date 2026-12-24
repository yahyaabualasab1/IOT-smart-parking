# Project handover

Prepared for transfer to another computer and continued work under a different Codex account. This is the Smart Parking Management System project. Read this file and `AGENTS.md` before changing code. The latest completed stage is Phase 6 software validation. Physical Phase 7 is not yet approved.

## Project overview

A university IoT prototype with a React dashboard, FastAPI parking service, SQLite database, real JPEG-based license-plate recognition, authenticated MQTT, ESP32 parking and gate firmware, Wokwi circuit examples, and Python camera/controller simulators. The project manages vehicle entry and exit, session duration and fee, parking availability, logical gate commands, and device state.

The system has **exactly four spaces P1–P4**. P5 and P6 were deliberately removed from the complete project. Keep all application, database seeding, dashboard, firmware, tests, diagrams and MQTT behavior consistent with four spaces. Parking allocation requires an active bay, a fresh EMPTY sensor report, and no reservation. A new EMPTY report newer than confirmed exit is required to release a completed space. Passage and crossing-clear events are distinct from OCR and gate acknowledgements. There are no IR sensors.

## Transfer and repository state

The folder is `smart-parking`, under `C:\Users\lenovo\Desktop\IOT_project` on the original PC. It is a Git repository on `main` with `origin` set to `https://github.com/yahyaabualasab1/IOT-smart-parking.git`. The repository status was clean before this handover work. Confirm branch and status on the new PC and ensure the new GitHub identity has access. Codex conversations, settings, installed apps and secrets do not transfer when changing accounts.

Clone the repository using Git credentials on the destination, or copy the repository folder if local Git history is needed. Git does **not** transfer ignored files. Before leaving the source computer, privately decide whether any untracked data must be preserved. In particular, `backend/*.db`, `.env`/`.env.*`, `backend/.mqtt-dev/`, `firmware/**/mqtt_local.h`, Python virtual environments, `frontend/node_modules`, `frontend/dist`, model downloads, temporary build files and test scratch directories are ignored/generated. Database files can contain vehicle plates and session history. Transfer any required database through an encrypted private method and preserve a backup. Create fresh destination credentials and local config. Never paste credentials or private profiles into Codex.

The repository source, lockfile, synthetic samples, firmware sketches and diagrams, tests, migration scripts and documentation are tracked and should be transferred. No private Git submodules were found.

## Architecture and stack

- **Backend:** Python 3.12, FastAPI, Pydantic, SQLAlchemy, SQLite and Alembic. Under `backend/app/` are the API routes, settings, schemas, models and services for parking, availability, pricing, transactions, reconciliation, gates, MQTT, dashboard and camera/ANPR. SQLite transactions serialize competing allocation requests. The managed worker expires pending authorizations and logical commands.
- **Security:** Role-based bearer tokens; only SHA-256 token digests are configured for principals. Separate `camera` roles identify entrance and exit cameras. Protected records require role authorization. Simulation and mock recognition are development/test-only.
- **ANPR:** authenticated HTTP JPEG camera capture followed by OpenCV, RapidOCR and ONNX Runtime on the local backend. Synthetic regression samples are in `simulator/anpr_samples/`.
- **MQTT:** native Mosquitto, password-file authentication and `mqtt/parking.acl`. The Paho-based backend bridge talks to local PARK/GATE clients. Telemetry timestamps and IDs, online status, stale sensor handling, LED availability leases, command expiry, acknowledgements, duplicates and reconnect are handled by the existing software.
- **Frontend:** React 19, TypeScript, Vite, React Router, Vitest and Testing Library. Dashboard reads HTTP and WebSocket API data, and falls back to polling when the WebSocket drops.
- **Firmware:** Arduino ESP32 PARK and GATE sketches in `firmware/esp32-park/` and `firmware/esp32-gate/`. PARK uses four ultrasonic channels and corresponding red/green LEDs. GATE commands two servo channels. `firmware/mqtt_transport.h` is the MQTT transport. `mqtt_local.h.example` is a safe template. Each Wokwi directory includes its original circuit diagram and library list.
- **Simulation/docs:** Python camera, PARK and GATE simulators, local demo provisioning in `simulator/`, compile/browser helper scripts in `scripts/`, and current validation/hardware/demo docs in `docs/`.

## Implemented phases and decisions

1. Backend and database, migrations, parking, authorization and session workflows.
2. Standalone Wokwi circuits and ESP32 sketches.
3. Real ANPR, camera JPEG flow, entry/exit and explicit development passage/clearance events.
4. MQTT, authenticated per-device local broker, telemetry/commands and Python PARK/GATE simulators.
5. Dashboard with protected role-aware views and live state.
6. Regression, live integration, clean environment, concurrency, recovery and firmware compile checks, plus current handover/hardware documentation.

Important user requirements from the conversation:

- Delete P5/P6 entirely and use four spaces only.
- Perform regression checks when changing project behavior. Latest recorded Phase 6 run: 240 backend tests passed with native live MQTT enabled; 8 frontend tests passed; TypeScript and production build passed.
- Preserve current authentication, ANPR, MQTT and parking behavior. Do not reset or modify production databases. Use a separate development database.
- Keep real OCR in the camera system; do not substitute mock recognition for it. Do not train a custom AI model unless asked. Synthetic test success is not field accuracy.
- Do not introduce Docker, unnecessary services, public exposure, unrelated features or a major frontend redesign.
- Do not hardcode or disclose credentials.
- A license plate recognition does not prove passage. A gate ACK does not prove physical position, passage or clear zone. Never add timer-only automatic gate closing.
- Private Gateway must not be purchased. If Wokwi cannot reach local Mosquitto, use the verified Python simulators.
- User-supplied hardware inventory: two ESP32-D development boards, two ESP32-CAM RHYX M21-45 modules, four HC-SR04 sensors, four red and four green LEDs, two SG90 servos, one FTDI232, breadboards, resistors and wires. No IR sensors. Board revisions, exact camera pinout and sensor/electrical properties need verification.
- No physical wiring or firmware flashing until the user approves Phase 7.

## Current status and evidence

Full results are in `docs/PHASE6_VALIDATION.md`. The exact Windows setup/demo is in `docs/DEMO_WINDOWS.md`. Firmware build and manual Wokwi procedure are in `docs/WOKWI_VALIDATION.md`. Camera passage plan and electrical/board readiness are in `docs/HARDWARE_READINESS.md`.

The recorded Windows validation used Python 3.12.10, Node 24.14.0/npm 11.9.0, Mosquitto 2.1.4, Arduino CLI 1.6.0 and ESP32 Arduino core 3.3.7:

- Fresh pinned Python environment and `pip check` passed. Fresh `npm ci` and frontend production build passed.
- 240 backend tests passed, including native Mosquitto cases. One Starlette `TestClient`/httpx deprecation warning occurred. Eight frontend tests passed, plus typecheck and build.
- Clean local service startup passed using Mosquitto, guarded `run_dev.py`, both Python controller CLI processes, camera CLI and built frontend.
- Real JPEG-to-OCR-to-MQTT lifecycle passed in Edge with explicit passage/clearance. Dashboard showed fee/duration and returned P1 to available after fresh EMPTY. A documented PowerShell demonstration also completed.
- Concurrent claims for the last space admitted exactly one vehicle and generated no gate command for the rejected vehicle. On exit and a fresh EMPTY report the previously rejected vehicle could be assigned.
- Broker loss/restart, PARK/GATE loss and recovery, backend restart, duplicate and invalid messages, stale telemetry, expired commands, invalid JPEG, duplicate capture, unreadable/low-confidence OCR, unauthorized requests, WebSocket fallback and revoked credentials were covered. Refer to the report for exact observations.
- Both ESP32 sketches compiled in standalone and MQTT modes for generic target `esp32:esp32:esp32`. PARK/GATE program storage was 284,404/295,619 bytes in standalone and 935,550/946,521 bytes in MQTT mode. Compilation does not verify runtime or flash a device.
- Five of five fictional expected plates matched and two synthetic negatives were rejected. Representative real-world ANPR accuracy remains untested.
- The three original databases passed integrity and foreign-key checks, retained P1–P4 and retained pre-validation SHA-256 hashes. `smart_parking.db` and `smart_parking_dev.db` are Alembic revision `0003_backend_hardening`; `smart_parking_anpr_dev.db` is `0005_mqtt_telemetry`. Plan a backup and migration before reusing older databases against the current app.
- Standalone Wokwi runtime was subsequently verified for all four sensors and both servos. Live Wokwi MQTT, physical wiring/flashing, sensor voltage/servo motion, field ANPR, and camera-based arrival/passage/clearance are outside those tests.

Previously observed warnings: Starlette’s TestClient integration with `httpx` is deprecated. A transitive `whatwg-encoding` dependency deprecation appeared in frontend install. Neither failed the reported validation. Do not change dependencies casually; review lockfiles, supported platforms and regression results before upgrading.

## Source tree map

```text
backend/app/       FastAPI API, models, schemas, settings and services
backend/alembic/   Alembic migration environment and revision history
backend/tests/     backend unit, integration and native live MQTT tests
backend/*.txt      dependency profiles and Phase 6 Windows/Python 3.12 pins
backend/.env.example   safe backend configuration template
backend/run_dev.py     guarded loopback development server
frontend/          React/TypeScript/Vite source and npm lockfile
firmware/          ESP32 sketches, diagrams, library lists and MQTT transport
simulator/         camera/PARK/GATE simulator and synthetic ANPR test images
mqtt/              Mosquitto ACL
scripts/           portable compile helper and browser smoke test harness
 docs/             validation, Windows demo, Wokwi and hardware guidance
```

## Install on the new computer

Use Windows 10/11 x64 for the documented commands. Install Git, Python 3.12, Node.js 22.12+ on a supported line, npm and native Eclipse Mosquitto. A Chromium browser is needed for the optional Edge/Chromium browser harness. Arduino CLI is needed only to rebuild firmware. Keep dependencies in local environments; no Docker is required.

Clone and install from the destination project directory:

```powershell
git clone https://github.com/yahyaabualasab1/IOT-smart-parking.git
Set-Location .\IOT-smart-parking
git status --short --branch
$project = (Get-Location).Path
$toolRoot = Join-Path $env:LOCALAPPDATA 'smart-parking-phase6'
New-Item -ItemType Directory -Path $toolRoot -Force | Out-Null
py -3.12 -m venv (Join-Path $toolRoot 'python')
$python = Join-Path $toolRoot 'python\Scripts\python.exe'
& $python -m pip install --upgrade pip
& $python -m pip install -r (Join-Path $project 'backend\requirements-phase6.txt')
& $python -m pip check
Set-Location (Join-Path $project 'frontend')
npm ci
npm run build
```

The Phase 6 requirements pins were validated on Windows x64 and Python 3.12. Other operating systems/Python versions may need separate OCR/OpenCV/ONNX Runtime dependency resolution and revalidation. Do not assume the lock is platform-independent.

Install Mosquitto natively and update its executable path in the demo instructions if its location differs from `C:\Program Files\mosquitto`. Verify Mosquitto and its `mosquitto_passwd` utility exist. The project demo binds broker and backend to loopback. Never publicly expose them.

### Configuration without transferring secrets

Use `backend/.env.example` and `frontend/.env.example` to understand settings. The startup runbook provisions fresh ignored local profiles. Important settings:

- `PARKING_ENV=development` for the simulator run; `PARKING_DATABASE_URL` must point at a separate local SQLite development DB. Do not point it at the default production DB.
- `PARKING_AUTH_PRINCIPALS` contains principal names, roles and **SHA-256 digests** of high-entropy bearer tokens. Generate separate fresh credentials for admin, operator, device, viewer, entrance camera and exit camera. Raw local client values are stored only in ignored private profiles.
- `PARKING_CAMERA_ANPR_MODE=REAL` for real OCR. Keep camera credentials independent. Preserve configured OCR threshold, allowed characters, pattern and JPEG limits unless a tested change is needed.
- `PARKING_MQTT_ENABLED`, host/port, username and broker/PARK/GATE passwords, plus MQTT timeout values. The demo creates separate local passwords and applies `mqtt/parking.acl`.
- Optional rate and grace period, gate expiry, timeout/reconciliation values, allowed frontend origins and dashboard device mode.
- `VITE_API_BASE_URL` can be blank when using the same-origin Vite proxy. `VITE_DEV_PROXY_TARGET` must match the FastAPI port.

Never transfer `.env`, `.env.mqtt`, `.mqtt-dev/passwords`, local Wi-Fi credentials or `firmware/**/mqtt_local.h` in source control. The `.gitignore` excludes these. Do not display tokens, print secret values or include them in commands/logs. Generate new credentials locally. The backend README explains token digest provisioning and variable meanings.

## Start, demo and test

Use `docs/DEMO_WINDOWS.md` for exact terminal commands. Startup order: prepare authenticated Mosquitto profile and start broker; set a separate demo database URL and migrate/seed it; start FastAPI on loopback; start PARK and GATE simulators; start the built frontend preview; upload entrance and exit JPEGs through the camera CLI. Verify all P1–P4 have fresh EMPTY readings. For each direction, explicitly POST passage, then crossing clearance, wait for gate CLOSE acknowledgement, and observe the dashboard. Do not treat OCR or ACK as passage evidence.

For test commands from `backend` with the new venv active:

```powershell
$env:PARKING_MQTT_LIVE_TEST = '1'
python -m pytest -q
python evaluate_anpr.py
Remove-Item Env:PARKING_MQTT_LIVE_TEST -ErrorAction SilentlyContinue
Set-Location ..\frontend
npm run test
npm run typecheck
npm run build
```

Native live tests require installed Mosquitto; setup and browser harness instructions are in `docs/DEMO_WINDOWS.md`. The recorded baseline is evidence for the previous computer and should be re-run on the destination after dependency installation.

## Unfinished work and next steps

1. Clone/copy the full repository under the new account and verify branch, origin, project docs, firmware diagrams, simulator data and lockfiles. Ensure GitHub permissions are set for the new identity.
2. Inspect source-PC ignored files and preserve only databases/local work that genuinely need migration. Protect plate/session data in any transfer. Do not copy secrets. Create fresh private destination credentials.
3. Install dependencies and Mosquitto. Run `pip check`, all backend tests with native live MQTT, ANPR fixture evaluation, frontend tests/typecheck/build. Resolve machine-specific setup without changing established behavior.
4. Run the isolated loopback demonstration and confirm four spaces, full lifecycle, fee, explicit clearance and recovery.
5. Open `docs/Wokwi.html` locally for the tested standalone PARK and GATE demo. See `docs/WOKWI_VALIDATION.md` for observed results and the four firmware builds. Wokwi MQTT runtime remains unverified. Use isolated Python simulators for live broker checks. Do not buy Private Gateway.
6. Before hardware integration, wait for user approval for Phase 7. Photograph/identify exact ESP32 and camera board revisions, sensor models and FTDI logic voltage. Verify vendor pinouts, supplies, grounds, GPIO availability and resistors. Protect every confirmed 5 V HC-SR04 ECHO input using a correctly verified divider or logic shifter. Do not wire until those details are established.
7. On approval, bench-test one PARK ultrasonic/LED channel at a time, then all P1–P4; use an external regulated servo supply with motor linkage disconnected for first GATE tests. Flash an ESP32-CAM only after identifying its board and supply/pinout. Use private Wi-Fi and restricted authenticated LAN services only if explicitly required and approved. Never expose services publicly.
8. Collect privacy-safe, consented representative real camera samples with verified labels for field ANPR testing. Keep field accuracy separate from synthetic regression results.
9. Design and validate camera arrival/passage/crossing-clear detection for each gate separately. Test occlusion, reversal, stopping, pedestrians, tailgating and poor light. Until reliable clear-zone evidence and hardware safeguards are demonstrated, gate operation remains manually supervised. No timer-only auto-close.

## Navigation

- `AGENTS.md`: persistent instructions for future Codex agents.
- `README.md`: short project introduction.
- `backend/README.md`: backend rules, APIs, environment, migrations and workflow detail.
- `docs/PHASE6_VALIDATION.md`: complete measured Phase 6 results and limitations.
- `docs/DEMO_WINDOWS.md`: verified Windows setup, ordered startup and demonstration.
- `docs/WOKWI_VALIDATION.md`: firmware compile and manual Wokwi runtime steps.
- `docs/HARDWARE_READINESS.md`: inventory, GPIOs, electrical and camera readiness, passage plan.
- `backend/.env.example` and `frontend/.env.example`: safe configuration templates.
