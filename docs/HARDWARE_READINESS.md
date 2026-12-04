# Phase 7 hardware readiness checklist

Phase 6 stops at software validation. The inventory is user supplied. Board variants, cable voltages, power supplies, clearance detection and physical results remain unverified.

## Inventory and existing controller GPIOs

- 2 ESP32-D development boards and 2 ESP32-CAM RHYX M21-45 units.
- 4 HC-SR04 ultrasonic units, 4 red LEDs and 4 green LEDs.
- 2 SG90 servos, 1 FTDI232 adapter, breadboards, resistors and leads.
- No IR sensors. Confirm the available resistor values, power supplies and a meter before wiring.

| ESP32-PARK space | TRIG | ECHO | Red LED | Green LED |
| --- | ---: | ---: | ---: | ---: |
| P1 | 16 | 34 | 23 | 25 |
| P2 | 18 | 35 | 26 | 27 |
| P3 | 21 | 36 | 33 | 22 |
| P4 | 32 | 39 | 13 | 14 |

| ESP32-GATE channel | PWM GPIO | Simulated closed | Simulated open |
| --- | ---: | ---: | ---: |
| Entrance | 18 | 0° | 90° |
| Exit | 19 | 0° | 90° |

These are GPIO numbers from the sketches, not physical header positions. Check labels on both actual boards. GPIOs 34–39 are input-only on the classic ESP32, which fits their use here. Confirm GPIO16 is available on the specific module before using it, especially if PSRAM is present. [Espressif ESP32 datasheet](https://documentation.espressif.com/esp32_datasheet_en.html)

## Electrical checks before connecting anything

- **Ultrasonic ECHO.** Identify each sensor variant and measure its ECHO high level with its intended supply. With a verified 5 V HC-SR04, treat ECHO as 5 V until measured and place a level shifter or divider on **each** ECHO line. A starting divider for a confirmed 5 V output is 2.2 kΩ from ECHO to the GPIO node and 3.3 kΩ from that node to ground, about 3.0 V at a 5.0 V input. Confirm both the peak voltage and the logic-high threshold for the actual ESP32. Confirm that the sensor accepts the 3.3 V TRIG signal. [HC-SR04 reference](https://cdn.sparkfun.com/datasheets/Sensors/Proximity/HCSR04.pdf) · [ESP32 electrical characteristics](https://documentation.espressif.com/esp32_datasheet_en.html)
- **LEDs.** Use one series resistor per LED. Start with 330 Ω to 470 Ω for low current at 3.3 V, then verify the LED's forward voltage, polarity, brightness and GPIO load. Keep all eight resistors independently wired.
- **Servos.** Check the part markings and supported supply voltage. Use a regulated external supply sized from startup and stall current measurements for both servos, with margin. Do not power them from the ESP32 3.3 V rail or FTDI programmer. Confirm the servos accept the 3.3 V control signal. Remove horns or disconnect the linkage for the first motion test. [TowerPro SG90](https://towerpro.com.tw/product/sg90-7/)
- **Ground.** Share the signal reference between each controller and its sensor or servo supply, and between the camera board and the FTDI adapter during programming. Route servo return current away from the controller's sensitive ground path. Keep separately powered positive rails separate unless the verified power design explicitly joins them.

## Identify the ESP32-CAM before choosing a pinout

Photograph both sides of each board and the camera flex markings. Match the PCB revision, module, sensor, power pins, UART, boot strap, PSRAM and camera connector against a vendor schematic or pin map. **RHYX M21-45 by itself does not establish the board pinout.** Select an Arduino camera target only after that match. Do not assume AI Thinker pins or use the size of the connector as evidence.

For the FTDI232 adapter, verify the actual TX logic voltage with its jumper in the intended position. A power-pin selection and a UART logic selection can be different on a breakout. Use 3.3 V UART levels as required by the confirmed ESP32 board, cross adapter TX to board RX and adapter RX to board TX, and share ground. Use the camera board's documented and adequately rated supply rather than assuming the adapter can supply its current. On a verified classic ESP32, follow the board's bootloader procedure, usually GPIO0 low during reset and released before booting the application. Do not run an upload until wiring and board selection are independently checked. [FTDI FT232R datasheet](https://ftdichip.com/wp-content/uploads/2020/08/DS_FT232R.pdf) · [Espressif boot mode guide](https://docs.espressif.com/projects/esptool/en/latest/esp32/advanced-topics/boot-mode-selection.html)

## Network plan for the controlled bench

- Use a private 2.4 GHz SSID that the verified boards support. Keep SSID and passwords in untracked local configuration. The current PARK and GATE network sketches use `Wokwi-GUEST`; physical Wi-Fi provisioning is still a Phase 7 change. Check the RTC/NTP clock before testing timestamped MQTT messages.
- Keep the existing loopback demo intact. For an approved Phase 7 LAN test, use an isolated development profile and database. Bind the camera HTTP endpoint to the laptop's specific private IPv4 address, then restrict the firewall to the two camera IPs or an isolated test subnet. The existing `run_dev.py` binds to loopback and has no LAN mode. No port forwarding or public proxy.
- Keep the backend MQTT connection on loopback. Configure a separate listener on the confirmed private LAN address for the controllers. Require credentials and the existing device-specific ACLs. Restrict the firewall to the two controllers and leave anonymous access off. The Phase 6 Mosquitto development launcher binds only to loopback. Use encrypted transport or an isolated lab network for device traffic and keep device credentials separate.
- Test HTTP and MQTT connectivity with the motor linkage disconnected. Check that reconnecting or restarting a controller never serves as evidence of a clear crossing. Retest expired/replayed commands and missing LED leases at the isolated bench.

## Suggested order after approval

1. Photograph and identify all boards, sensors, power supplies and the FTDI adapter. Check resistance values, ground continuity and voltages with the controller unpowered before attaching GPIOs.
2. Flash PARK first. Test one ultrasonic channel and its two LEDs with protected ECHO. Repeat for all four before testing reserve versus physically empty, occupied, unknown and broker-offline states.
3. Flash GATE with servos disconnected. Verify logical ACKs, explicit clearance, command expiration and recovery first. Test each powered servo separately with the linkage removed; verify the startup angle on every reboot. The current sketch writes a boot position, so there is no approval to attach it to a moving barrier.
4. Flash only a confirmed target on the first ESP32-CAM. Verify serial boot, one local JPEG and the entrance capture endpoint using that camera's identity. Repeat for the exit module. A capture or recognized plate does not show that a vehicle crossed an area.
5. Run supervised entry and exit with the barrier mechanism disconnected or with a safe tabletop rig approved for that motion. Log each failure case. Attach a mechanism only after clearance and local obstruction protection are demonstrated.

## Camera passage plan and release gate

Today the laptop accepts JPEGs and can read plates. The simulator causes the upload and provides separate authenticated **passage** and **crossing-clear** events. The system does not yet detect arrivals, track a vehicle through a crossing zone, or verify that a barrier path is empty.

1. Collect short, privacy-safe sequences with a fixed view of the approach, barrier zone and downstream line. Include pedestrians or obstacles, stopped and reversing vehicles, adjacent traffic, tailgating, headlights and dark frames. Align timestamps, confirm coverage on both entrances and exits, and keep recognition and tracking tests independent.
2. Use a conservative region of interest to detect an approach and trigger a JPEG. Associate plate reads and crossing evidence with a single tracked vehicle and the authorized session. Confirm passage only when a consistent track crosses the configured line in the intended direction. An interrupted track, frame gap or ambiguity must not silently advance a session.
3. Consider the crossing clear only with continuous, healthy observations of the complete swept zone and no vehicle, pedestrian or obstruction in it. Test stationary and occluded objects explicitly. A time window can filter flicker but cannot replace clear-zone evidence. Treat missing evidence as unknown, and do not send automatic closing commands.
4. If reliable visibility or device-local protection is unavailable, operate the prototype under **manual supervision**. The operator verifies the zone is clear and controls the demonstration. Neither the plate read, a gate ACK, nor a timer establishes clearance.

### Representative ANPR samples to collect

Provide consented/private test images or licensed samples with a separate verified plate label, camera side, distance, condition and expected accept/reject outcome. Start with 30–50 snapshots across frontal/angled, daylight/low light/backlit and motion/blur conditions. Add empty frames and rectangular signs as negatives. Use the intended camera framing and resolution. Keep unrelated plates, people and addresses out of shared files. Record exact-plate match rate, false accepts, rejects, confidence and cold versus warm latency. Split tuning and evaluation sets. Synthetic samples are useful regression cases and cannot establish field accuracy.
