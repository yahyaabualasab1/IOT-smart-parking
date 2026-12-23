# Instructions for Codex agents

Read `HANDOVER.md`, the root `README.md`, and applicable component documentation before making changes. This is the user's Smart Parking university IoT prototype. Carry out requested work in the existing project, and preserve its established behavior.

## Requirements to preserve

- The parking lot has exactly four spaces, P1–P4. P5 and P6 were removed intentionally. Keep database seeding, APIs, schemas, dashboard, firmware, simulator, tests, topic names and Wokwi diagrams at four spaces.
- Preserve existing authentication and role permissions, real ANPR camera flow, MQTT communication, parking lifecycle, timeout/reconciliation rules and frontend operation unless a specific user request changes them.
- Do not reset, delete or silently alter existing SQLite databases. Use an isolated development/test database. Back up and inspect the Alembic revision before migrating an existing database. Never run simulation or seed operations against production data.
- Do not expose backend, Mosquitto, credentials or vehicle/plate data publicly. Never commit, log, echo, or reveal `.env`, raw bearer tokens, MQTT passwords, Wi-Fi passwords, local MQTT password files, real plates or database contents. Keep local config in ignored files and use `.env.example` as a safe template.
- Treat sensor occupancy, reservations, gate ACK, vehicle passage and crossing-clear evidence as separate facts. A gate ACK does not establish physical position or passage. A plate recognition does not establish vehicle passage. Closing the gate requires explicit credible clear-zone evidence. Do not add timer-only automatic closing.
- Simulated passage/clearance are development-only. Clearly label simulator results. There are no IR sensors in the user's supplied hardware inventory.
- Do not perform physical wiring or flashing until the user explicitly approves Phase 7. Board variants, ESP32-CAM pinout, sensor electrical behavior and power supplies must be verified before any hardware steps. Do not assume RHYX M21-45 identifies a particular camera-board pinout.
- Do not purchase Wokwi Private Gateway. If live Wokwi-to-local MQTT is unavailable, use the native broker and Python device simulators.
- Keep scope appropriate for the small university prototype. No Docker, unrelated infrastructure, custom model training, unnecessary features or major frontend redesign without a direct user request.

## Development workflow

- Read existing callers and patterns before changing routes, models, migrations, configuration or frontend API behavior. Alembic owns schema changes; do not use destructive reset as a migration shortcut.
- Keep app code in `backend/app`; keep notebooks, caches and virtual environments out of application packages. Retain lockfiles and targeted dependency pins unless the user requests dependency work.
- Configuration changes require startup validation. Use `backend/run_dev.py` for a separate, guarded local development database, loopback bind and explicit development profiles. Respect the private MQTT ACL and separate per-device credentials.
- Preserve the existing four-space GPIO and topic mapping. Firmware compiles for a generic target, but an actual board target needs verified board identity. Compilation is not a runtime or hardware test.
- Keep field ANPR evidence separate from the seven generated fixture results. Do not claim representative real-world accuracy until it has been measured against independently verified labels.
- Follow the current user's task. Make small scoped changes, avoid unrelated refactoring, and report meaningful limitations and what was actually verified. Do not claim Wokwi runtime, physical safety, flashing or hardware results unless they were observed.
- For the full Windows demo and validation commands, use `docs/DEMO_WINDOWS.md`. For architecture, project state and migration, use `HANDOVER.md`. Consult `docs/PHASE6_VALIDATION.md`, `docs/WOKWI_VALIDATION.md` and `docs/HARDWARE_READINESS.md` for evidence and hardware limitations.

## Current baseline

At the last recorded Phase 6 validation, backend was 240 passed with native Mosquitto tests enabled, frontend was 8 passed, TypeScript and production build passed, and all four generic ESP32 builds compiled. This is prior-machine evidence. Re-run relevant checks on a new environment after changes. Updated Wokwi runtime, physical integration, representative field ANPR, and camera passage/clearance remain untested. The backend recorded one Starlette `TestClient`/httpx deprecation warning; evaluate upgrades deliberately.
