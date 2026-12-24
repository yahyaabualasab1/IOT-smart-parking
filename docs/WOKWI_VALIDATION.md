# ESP32 firmware and Wokwi validation

The project has separate ESP32 PARK and GATE sketches. The [Phase 6 report](PHASE6_VALIDATION.md) records earlier builds. The following standalone tests were run later in Wokwi with the sketches in this workspace.

## Classroom demo

Open [PARK](https://wokwi.com/projects/484331157835823105) and [GATE](https://wokwi.com/projects/484331178579803137) in separate tabs and press Play in each. Both public projects include the demo code and diagrams. GATE includes ESP32Servo. Zoom out over the circuit if the serial monitor covers the lower components.

For the Arabic walkthrough, [download the demo archive](Smart-Parking-Wokwi.zip?raw=true), extract it and open `Wokwi.html` in a browser. The guide also includes copy buttons for the commands and source files. To rebuild the archive from the repository root, run `py scripts/package_wokwi.py docs/Smart-Parking-Wokwi.zip`.

The display diagrams preserve the GPIO connections, label the sensors and servos and hide selected wires. All four sensors start at 30 cm. The repository's original PARK diagram has different starting distances. The serial monitor lists changed observations and reports totals across all four spaces.

| Test | Expected | Observed in Wokwi |
| --- | --- | --- |
| Start PARK at 30 cm | Four green LEDs | 4 empty, 0 occupied, 0 unknown |
| Set P1 to 10 cm | Only P1 red | P1 measured 10.22 cm, 3 empty, 1 occupied |
| Set P2, P3 and P4 to 10 cm in order | One more red LED per change | Occupied count rose to 2, 3 and 4, with 0 unknown |
| Restore P1 through P4 to 30 cm in order | Each corresponding LED turns green | Empty count rose to 1, 2, 3 and 4. P1 measured 30.52 cm and P2 through P4 measured 30.47 cm. Final counts were 4 empty, 0 occupied, 0 unknown |
| Send ENTRY_OPEN then ENTRY_CLOSE | Only the orange servo moves | Entrance opened then closed, exit stayed closed |
| Send EXIT_OPEN then EXIT_CLOSE and STATUS | Only the blue servo moves, both finish closed | Exit opened then closed, final status CLOSED for both |

Both standalone and MQTT variants compiled locally for generic ESP32. These Wokwi tests used standalone firmware, with serial commands substituting for the gate controller's network inputs. They do not verify live MQTT, camera recognition, vehicle passage, physical barrier clearance or billing.

## Compile on Windows

Extract the Windows Arduino CLI 1.6.0 ZIP to `D:\Codex\smart-parking-phase6\arduino`. These commands keep the toolchain and build files in that directory. They target the generic ESP32 board and perform compilation only. Select the actual board after identifying it for Phase 7.

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking'
$arduino = 'D:\Codex\smart-parking-phase6\arduino'
$cli = Join-Path $arduino 'arduino-cli.exe'
$env:ARDUINO_DIRECTORIES_DATA = Join-Path $arduino 'data'
$env:ARDUINO_DIRECTORIES_DOWNLOADS = Join-Path $arduino 'cache'
$env:ARDUINO_DIRECTORIES_USER = Join-Path $arduino 'user'
$env:TEMP = Join-Path $arduino 'tmp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
$esp32Index = 'https://espressif.github.io/arduino-esp32/package_esp32_index.json'
& $cli core update-index --additional-urls $esp32Index
& $cli core install esp32:esp32@3.3.7 --additional-urls $esp32Index
& $cli lib install ArduinoJson@7.4.3 PubSubClient@2.8 ESP32Servo@3.0.9
& .\scripts\compile_phase6_firmware.ps1 -ArduinoCli $cli -WorkDirectory (Join-Path $arduino 'builds')
```

[Arduino CLI download instructions](https://docs.arduino.cc/arduino-cli/installation/) · [Espressif board package](https://docs.espressif.com/projects/arduino-esp32/en/latest/installing.html)

## Standalone simulation

1. Use the [classroom demo links](#classroom-demo) above. To recreate the demos in new ESP32 Arduino projects, use the corresponding PARK and GATE folders from the archive. Keep `mqtt_local.h` and all credentials out of public projects.
2. Run PARK. Open its serial monitor. Change P1’s virtual HC-SR04 distance from 30 cm to 10 cm and back to 30 cm. Verify `EMPTY`, `OCCUPIED`, `EMPTY` and green, red, green in that order. Repeat for P2 through P4 and check that each change affects the corresponding bay only. If a missing echo can be produced, check `UNKNOWN` and both LEDs off for that bay in standalone mode.
3. Run GATE. Open its serial monitor at 115200 and send `STATUS`, `ENTRY_OPEN`, `ENTRY_CLOSE`, `EXIT_OPEN`, `EXIT_CLOSE`, and `STATUS`, one command per line. Check that each command moves only the intended servo and both gates finish closed.

## MQTT simulation with existing Private Gateway access

The Wokwi Public Gateway cannot access the Windows loopback broker. If Private Gateway access is already available, use private Wokwi projects, run the local gateway on the Windows machine and enable it for the projects according to Wokwi’s guide. Keep Mosquitto on `127.0.0.1:18883` with its existing authentication and ACLs. [Wokwi ESP32 Wi-Fi and Private Gateway guide](https://docs.wokwi.com/guides/esp32-wifi#the-private-gateway)

1. Start Mosquitto, FastAPI and the frontend using the [Windows runbook](DEMO_WINDOWS.md). For each private sketch, add the shared `firmware/mqtt_transport.h`, then add `mqtt_local.h` by copying `firmware/mqtt_local.h.example`. Set `PARKING_MQTT_HOST` to `host.wokwi.internal`, `PARKING_MQTT_PORT` to `18883` and `PARKING_MQTT_PASSWORD` to that device’s local password from `backend/.env.mqtt`. PARK uses `PARKING_MQTT_PARK_PASSWORD`, and GATE uses `PARKING_MQTT_GATE_PASSWORD`. Keep these passwords local or in private projects. The sketches use Wokwi’s `Wokwi-GUEST` network and need a working NTP source to validate message times.
2. Start PARK and GATE. Stop the matching Python simulator first if it is running, since each logical device ID can have only one client connected. Check broker authentication, fresh telemetry, both device statuses and the GATE acknowledgements. In MQTT mode the GATE serial monitor accepts `STATUS` only.
3. With a physically `EMPTY` bay, confirm green only while the backend reports the bay available and the availability message is current. Reserve it through the entrance workflow and verify red while the sensor still reports `EMPTY`. Verify red for `OCCUPIED` and for a lease that becomes stale. Restore a fresh `EMPTY` report after closing the parking session and verify green again.
4. Run the [Windows runbook](DEMO_WINDOWS.md) entrance and exit steps, including explicit passage and crossing-zone clearance. Verify that each gate stays open until clearance arrives and that duplicate or expired commands produce no additional servo motion. Use the automated live suite to inject duplicates and expired messages through the test broker.
5. Stop and restart the authenticated broker. Verify PARK goes red while disconnected, and verify fresh telemetry, subscriptions and acknowledgements return after the broker is back. To check Wi-Fi reconnection separately, briefly interrupt the simulated access point if the Wokwi setup supports it, then restore it and check the same behavior. If the setup can interrupt only the gateway, record that result as a broker-path interruption.

If Private Gateway access is unavailable, the local Python PARK and GATE simulators provide the live MQTT validation path documented in the Windows runbook.
