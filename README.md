# IoT Smart Parking

For the physical P1 demo with two ESP32 cameras, USB controllers and shekel billing,
start with the [P1 bench guide](docs/P1_RESUME.md). The automatic demo is for
supervised testing with unloaded servo shafts only.

A smart parking prototype that combines a live operations dashboard, a parking API, device messaging, and ESP32 firmware. It models parking availability and entry/exit workflows, with camera based number plate recognition and MQTT telemetry for connected devices.

## Wokwi simulations

Open either public demo and press **▶ Start the simulation**. Both run in your browser without hardware or a local server.

| Demo | What to try |
| --- | --- |
| [PARK · Four parking spaces (P1–P4)](https://wokwi.com/projects/484331157835823105) | Click a sensor and change its distance from 30 cm to 10 cm, then back to 30 cm. Its LED changes from green to red and back. Watch the totals in the Serial Monitor. |
| [GATE · Entry and exit servos](https://wokwi.com/projects/484331178579803137) | In the Serial Monitor, send `ENTRY_OPEN`, `ENTRY_CLOSE`, `EXIT_OPEN`, `EXIT_CLOSE` and `STATUS` one at a time. The orange arm controls entry and the blue arm controls exit. |

These standalone demos use simulated distances and manual gate commands. They run independently of the cameras, MQTT broker and Node-RED dashboard.

[Test results](docs/WOKWI_VALIDATION.md#classroom-demo) · [Download the demo files and Arabic guide](docs/Smart-Parking-Wokwi.zip?raw=true)

## What is included

- **[Node-RED monitor](node-red/README.md)** — Read-only P1 telemetry, device health, outage alerts and occupancy statistics. Includes a local Arabic dashboard and an isolated MQTT smoke test.
- **Dashboard** — React, TypeScript, and Vite interface for parking spaces, sessions, devices, and operations.
- **Backend** — FastAPI service with SQLite and Alembic migrations, role based bearer authentication, parking sessions, availability checks, and optional camera and MQTT features.
- **Firmware and simulators** — ESP32 examples for parking sensors and gate control, plus local camera, gate, and MQTT simulators.
- **Documentation** — setup and demo instructions, hardware readiness notes, and validation guides.

## Project layout

```text
backend/     FastAPI application, migrations, and backend setup notes
docs/        Demo, hardware, and validation documentation
firmware/    ESP32 parking and gate examples
frontend/   React and TypeScript dashboard
mqtt/        Mosquitto ACL example
scripts/     Build and browser utilities
simulator/  Local device and camera simulators with synthetic ANPR samples
```

## Getting started

For the complete Windows demo, including the backend, dashboard, MQTT broker, and simulators, follow [docs/DEMO_WINDOWS.md](docs/DEMO_WINDOWS.md). For API setup and configuration details, see [backend/README.md](backend/README.md).

To install and run the dashboard on its own:

```bash
cd frontend
npm ci
npm run dev
```

The dashboard expects the backend API to be available through the Vite development proxy. See the demo guide for the matching backend and local configuration.

## Safety and configuration

- Copy example configuration files for local use and keep real credentials in ignored `.env` files. Never commit tokens, passwords, private keys, local databases, or backups.
- The included plate images are synthetic test samples. Do not use real vehicle or personal data without appropriate authorization and safeguards.
- This is a prototype. The firmware examples and logical gate commands are not a certified barrier safety system. Review [docs/HARDWARE_READINESS.md](docs/HARDWARE_READINESS.md) before connecting hardware.

## License

No license is currently specified. All rights remain with the project owner unless a license is added.
