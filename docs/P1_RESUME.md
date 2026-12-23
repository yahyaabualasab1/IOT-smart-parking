# P1 bench guide

The physical prototype uses P1. Keep P2–P4 blocked on this bench. The sensor,
both cameras and two unloaded servos completed an entry and exit demo. The
backend recorded 534 seconds and ₪5. Passage and clearance were simulated.
No barrier or vehicle safety sensors were tested. Never attach a barrier in this mode.

## Camera sources

The entrance sketch is in [CameraBench](../firmware/CameraBench), and the exit
sketch is in [ExitCamera](../firmware/ExitCamera). They adapt the Espressif
CameraWebServer example for the local bench. Use the matching partition CSV
and board configuration in each folder. To rebuild with Arduino ESP32 3.3.7,
copy [wifi_private.h.example](../firmware/wifi_private.h.example) into each
sketch as `wifi_private.h` and fill in credentials locally. Keep both headers
private. Already programmed boards need no flashing after a power cycle.

Both HTTP servers check the client address in `app_httpd.cpp`. Reserve
`192.168.1.7` for the laptop, `192.168.1.10` for entrance and `192.168.1.11`
for exit on the private LAN, or adapt the addresses before building.

## Running the demo

1. Use the [Windows runbook](DEMO_WINDOWS.md) for dependencies, isolated demo
   database, authenticated broker and local profiles. Keep credentials, photos,
   session records and backups off GitHub. Reuse an existing configured demo
   without seeding again.
2. Verify the standalone PARK and GATE ports after connecting USB. The tested
   assignments were COM7 and COM9 respectively. From `backend`, use the demo
   Python environment to run
   `python ../simulator/park_usb.py --serial-port COM7 --env-file .env.mqtt`
   instead of the PARK simulator. Do not run another gate driver.
3. Use the real ANPR profile with physical device mode. Add
   `PARKING_TIERED_ILS=true` in the private `backend/.env.mqtt`. Set up
   `backend/.mqtt-dev/monitor.json` with the verified ports and addresses.

   ```json
   {"entrance":"192.168.1.10","exit":"192.168.1.11","port":"COM9","unloaded_demo":false}
   ```

4. Start the development API and dashboard as documented. Verify devices
   online, P1 available and both controllers reporting closed. Only on a
   supervised table with both arms removed and shafts clear, switch
   `unloaded_demo` to true and restart the development API. Follow the
   continuous card demo in the runbook. Remove the test plate after each
   opening. Stop automation before leaving or changing hardware by setting
   the flag to false and restarting the API.

At confirmed exit the first started hour costs ₪5, the first two total ₪7,
and each additional started hour adds ₪5. The Sessions page shows the actual
duration and the stored fee. Existing sessions retain their original amounts.
