# Phase 6 software validation

Validated on Windows on November 28, 2026. The parking application handled a complete visit using actual JPEG uploads, OpenCV and RapidOCR recognition, FastAPI, an authenticated native Mosquitto broker, Python device simulators and the built React dashboard in Microsoft Edge. The parking configuration and all three existing databases still contain P1–P4.

## Architecture and completed functions

- The camera simulator sends JPEGs over authenticated HTTP to the entrance or exit endpoint. The laptop performs recognition with OpenCV, RapidOCR and ONNX Runtime. FastAPI authorizes parking sessions, assigns a bay, calculates the fee and stores the workflow in SQLite. Alembic manages the schema.
- Mosquitto authenticates the backend, PARK and GATE as separate clients with topic ACLs. PARK reports sensor state for P1–P4 and receives a time-limited LED instruction. GATE accepts commands, acknowledges them and holds its commanded position through communication loss. An acknowledgement confirms command processing in the simulator. Passage and crossing clearance are separate events.
- React reads the authenticated dashboard API and uses WebSocket updates. During a socket interruption, it polls the HTTP API. The admin, operator, device and viewer roles retain their existing permissions. Development-only passage and clearance, mock ANPR and production restrictions were checked by the backend suite.

## Test results

| Check | Status | Observed result |
| --- | --- | --- |
| Backend regression | PASSED | 240 tests in 129.48 s, with all three native MQTT scenarios enabled and one Starlette `TestClient` deprecation warning. |
| Frontend regression | PASSED | 8 tests. TypeScript validation and the production build passed. |
| Clean Windows dependencies | PASSED | Fresh Python 3.12.10 virtual environment, locked requirements and `pip check`. Fresh `npm ci` with Node.js 24.14.0 and npm 11.9.0. No dependency overlay was used. |
| Clean local startup | PASSED | A fresh, migrated SQLite database; authenticated Mosquitto 2.1.4; `run_dev.py`; both controller CLI processes; the camera CLI; and a built Vite preview. The CLI startup check saw four available bays and both controllers online. |
| PowerShell demonstration commands | PASSED | The documented vehicle walkthrough ran against a separate local stack. It completed a 3 s visit, recorded 0.01, and restored P1 after the PARK console received EMPTY. |
| End-to-end lifecycle | PASSED | Live HTTP, MQTT and WebSocket in Edge, with the PARK and GATE controllers simulated. Both gates acknowledged OPEN and CLOSE. Explicit passage and clearance preceded closing. |
| Session duration, fee and release | PASSED | Edge recorded a 5 s visit and a 0.02 fee at a demo rate of 12.00/hour. The live suite independently checked the fee formula and availability after a fresh EMPTY reading. |
| Capacity and concurrent admissions | PASSED | Two simultaneous JPEG uploads competed for the last bay. Exactly one was admitted to P4, the other received `409 PARKING_FULL`, and only one gate command was created. The four active assignments were unique. After P1's vehicle departed and PARK sent a fresh EMPTY reading, the previously rejected plate was admitted to P1. |
| Broker disconnect and restart | PASSED | Backend broker status and PARK availability reflected the loss. The controllers reconnected after Mosquitto returned. A command that expired while offline was never applied. |
| PARK and GATE disconnect and recovery | PASSED | Both went offline in the native MQTT suite. PARK restored availability after fresh telemetry. A replacement GATE acknowledged a pending, unexpired command. |
| Backend restart | PASSED | A pending command survived restart and was acknowledged after GATE returned. Fresh telemetry restored availability. |
| Duplicate MQTT event and broker ACL | PASSED | Reused telemetry event ID and a GATE-originated PARK payload did not replace the accepted state. Anonymous connection was rejected. |
| Duplicate camera capture and invalid JPEG | PASSED | Replaying a capture ID returned `409 DUPLICATE_CAPTURE`. Invalid JPEG bytes returned `422 INVALID_JPEG`. |
| Unreadable plate and low OCR confidence | PASSED | Unreadable and no-plate fixtures returned `NO_MATCH`. The live suite raised the isolated confidence threshold to 1.0 and verified `LOW_CONFIDENCE` on a real OCR read with no session or gate command. |
| Stale and invalid ultrasonic data | PASSED | Native MQTT telemetry went stale and the bay remained unavailable. Backend validation covered invalid input and unknown/stale readings. |
| WebSocket interruption and fallback | PASSED | In Edge, the live socket was closed. A real PARK MQTT update appeared via HTTP polling, then live updates recovered when WebSocket connections were allowed again. |
| Authorization, invalid and revoked credentials | PASSED | Protected API and frontend routes enforced authentication and role permissions. Edge rejected an invalid token and signed out after the backend restarted with a different admin token digest. Existing opaque tokens are revoked by replacing their digest. |
| Four-space configuration and database preservation | PASSED | All existing SQLite files passed integrity and foreign-key checks, contained P1–P4, and matched their pre-validation SHA-256 hashes. |
| Arduino ESP32 compilation | PASSED | PARK and GATE each compiled in standalone and MQTT mode. All four fit the selected ESP32 application partition. |
| Updated Wokwi standalone runtime | NOT TESTED | The original diagrams were tested manually before Phase 6. Use the serial, virtual sensor and servo procedure for the updated builds. |
| Updated Wokwi Wi-Fi/MQTT runtime, reconnection and I/O | NOT TESTED | The native MQTT runs exercised the Python devices. Firmware MQTT topics, timestamps, gate deduplication, link-loss handling and LED leases were reviewed at source level. A Wokwi connection to the loopback broker requires existing Private Gateway access. |
| Representative real-world ANPR and physical hardware | NOT TESTED | There were no representative camera samples available. Physical wiring, flashing, sensor voltage, servo motion and camera-based passage or clearance were outside Phase 6. |

### Observed vehicle visit

1. PARK published EMPTY and Edge showed P1 through P4 as available. The entrance CLI uploaded `frontal.jpg`. Real OCR recognized `AB1234`, the backend reserved P1, and GATE acknowledged entrance OPEN. Edge showed P1 reserved while its sensor still reported EMPTY.
2. The session remained pending until the explicit entrance passage POST. A separate clearance POST caused entrance CLOSE and an acknowledgement. MQTT then reported P1 OCCUPIED and the dashboard showed the change.
3. The exit CLI uploaded the same JPEG. Exit was authorized for the same session. GATE acknowledged OPEN, then acknowledged CLOSE after explicit exit passage and clearance. The session list displayed `AB1234`, Completed, and the 0.02 fee. The backend recorded 5 s.
4. With the visit closed, a fresh MQTT EMPTY reading restored P1 to available. Edge showed the bay available again.

## ANPR evaluation

The following results are from the repository's seven **fictional** JPEGs on the clean Windows installation. The frontal sample included cold OCR model initialization. Confidence is the engine score on a 0–1 scale. Representative field accuracy remains **NOT TESTED**.

| Fixture | Expected | Recognized | Confidence | Latency | Status |
| --- | --- | --- | ---: | ---: | --- |
| `frontal.jpg` | AB1234 | AB1234 | 0.99998 | 4210.81 ms | PASSED |
| `alternate.jpg` | 73K5291 | 73K5291 | 0.99998 | 33.60 ms | PASSED |
| `angled.jpg` | ZX4821 | ZX4821 | 0.99996 | 33.57 ms | PASSED |
| `low_light.jpg` | MN7256 | MN7256 | 0.99997 | 33.22 ms | PASSED |
| `blurred.jpg` | CF6920 | CF6920 | 0.99994 | 36.86 ms | PASSED |
| `unreadable.jpg` | Reject (`QP5826` obscured) | NO_MATCH | — | 6.04 ms | PASSED |
| `no_plate.jpg` | Reject | NO_MATCH | — | 8.54 ms | PASSED |

Five of five expected plates matched. Both expected rejects were rejected, with zero false accepts in those two cases. The [hardware readiness checklist](HARDWARE_READINESS.md#representative-anpr-samples-to-collect) specifies the samples and labels to collect.

## Firmware builds

Arduino CLI 1.6.0, Arduino ESP32 core 3.3.7 and board target `esp32:esp32:esp32`. Installed libraries were ArduinoJson 7.4.3, PubSubClient 2.8 and ESP32Servo 3.0.9. Maximum program storage was 1,310,720 bytes and maximum dynamic memory was 327,680 bytes on the selected target.

| Sketch | Mode | Program storage | Global memory | Status |
| --- | --- | ---: | ---: | --- |
| PARK | Standalone | 284,404 B | 22,084 B | PASSED |
| GATE | Standalone | 295,619 B | 22,528 B | PASSED |
| PARK | MQTT | 935,550 B | 47,244 B | PASSED |
| GATE | MQTT | 946,521 B | 47,724 B | PASSED |

The MQTT builds used compile-only placeholder credentials. Updated standalone and network runtime checks are documented in the [Wokwi procedure](WOKWI_VALIDATION.md). No firmware was flashed.

## Database preservation

Validation used temporary databases and development-only profiles. All three existing database files were inspected read-only before and after Phase 6.

| Existing database | Alembic revision | Integrity | Spaces | Before/after SHA-256 |
| --- | --- | --- | --- | --- |
| `smart_parking.db` | `0003_backend_hardening` | OK, zero foreign-key violations | P1–P4 | `26557b408a5f8f3726b97e157724a1faaaede828e3519324073e7fb5d7f3b876` |
| `smart_parking_dev.db` | `0003_backend_hardening` | OK, zero foreign-key violations | P1–P4 | `edd348ed6842faf86ba73177de1ae13a3cfdaabfc04db76795a6a823abedc0c1` |
| `smart_parking_anpr_dev.db` | `0005_mqtt_telemetry` | OK, zero foreign-key violations | P1–P4 | `bb84f7319345228b1201e61e133f3ef41bed1e11abea19e7a73600c32b270599` |

Plan a separate migration with a backup and verification before using either `0003` database for the current application. The development launcher guards the default production database path.

## Known issues and Phase 7 readiness

- The firmware patch invalidates its TCP connection after Wi-Fi loss so reconnect can establish clean MQTT subscriptions. PARK now checks LED availability before a reconnect attempt. The updated firmware runtime still needs Wokwi and isolated bench testing.
- The current GATE sketch sets closed angles at boot. Keep the linkage disconnected during the first bench checks. The simulator's acknowledgements establish commanded position only. There is no physical position or obstruction feedback.
- Vehicle arrival, passage tracking and crossing-zone clearance are pending camera work. Keep demonstrations supervised until clearance can be verified reliably. The prototype requires explicit passage and clearance and has no timer-only closing logic. The [Phase 7 readiness checklist](HARDWARE_READINESS.md) covers GPIOs, ECHO protection, servo power, common ground, FTDI logic, camera identification, private networking and bench order.
- The clean frontend dependency installation reported a transitive `whatwg-encoding` deprecation. The backend suite reported a Starlette `TestClient` deprecation. They did not cause failures.

## Reproduce and demonstrate

Follow the [Windows demo runbook](DEMO_WINDOWS.md) for exact PowerShell install, startup, test and demonstration commands. Start Mosquitto, migrate and seed the separate demo database, start FastAPI, start both MQTT simulators, then launch the dashboard and run the camera CLI. The runbook also includes the reusable Edge smoke test. See the [Wokwi procedure](WOKWI_VALIDATION.md) for the four compile commands and manual runtime checks.

## Files created or modified

- Created `backend/requirements-phase6.txt` for the validated Windows Python 3.12 environment.
- Updated `backend/run_dev.py` with an optional loopback port, `backend/tests/test_mqtt_live.py` with live coverage, and `backend/README.md` with the Phase 6 links.
- Updated `firmware/mqtt_transport.h` and `firmware/esp32-park/sketch.ino` for link loss and LED handling. The GPIO definitions and Wokwi diagrams were preserved.
- Created `scripts/compile_phase6_firmware.ps1`, `scripts/phase6_browser.py` and `scripts/phase6_browser.cjs` to reproduce the firmware builds and clean browser test.
- Created `docs/PHASE6_VALIDATION.md`, `docs/DEMO_WINDOWS.md`, `docs/WOKWI_VALIDATION.md` and `docs/HARDWARE_READINESS.md`.
