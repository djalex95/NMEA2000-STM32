# Validation record

Initial local validation, 2026-12-04:

| Check | Result |
| --- | --- |
| Windows x64, MSVC 19.51, C11, core `/W4 /WX` | Build passed |
| CTest protocol/storage suite | Passed, 1660 assertions/checks |
| Actual Cerbo Python codec against compiled C messages | Passed both directions |
| Cerbo codec tests | Passed |
| Cerbo D-Bus driver tests with mocked services/socket | Passed, including relay behavior |
| STM32C552, GCC 15.3.1, HAL drivers 2.1.0 | Core, HAL2 port, FreeRTOS port and example compiled |
| STM32F767xx, Cube F7 1.17.4 | bxCAN HAL1 adapter compiled |
| STM32G0B1xx, Cube G0 1.6.3 | FDCAN HAL1 adapter compiled |
| GitHub Actions Windows and Ubuntu host jobs | Passed on initial source commit |
| GitHub Actions Linux AddressSanitizer + UndefinedBehaviorSanitizer | Passed on initial source commit |

The protocol suite covers identical startup addresses on a simulated shared bus,
winning/losing NAME arbitration, address exhaustion, duplicate NAME, busy TX,
hardware cancellation gating, timer wraparound, address requests, valid/invalid
Commanded Address, unknown directed/broadcast requests, product reports,
heartbeat, valid/invalid output commands, malformed/truncated/interleaved Fast
Packets, timeout, bounded TX capacity and 20,000 deterministic malformed frames.

Storage tests interrupt every byte boundary in a save, check CRC corruption
fallback, unchanged-write suppression, I/O errors, sequence wraparound, real node
restart from persisted settings, and M24C04 page/bank splitting. These simulate
power loss; they do not substitute for physical power-interruption tests.

`sizeof(n2k_node)` is 6504 bytes in the Windows x64 test build. Target ABI sizes
may differ. Task stacks and queue storage are additional. Measure stack high-water
marks and RX queue occupancy in the complete firmware.

## Bench check on a real bus

`tools/n2k_check.py` runs the protocol checks against a device over python-can,
for example a PEAK PCAN-USB at 250 kbit/s:

```sh
pip install python-can
python tools/n2k_check.py --interface pcan --channel PCAN_USBBUS1
python tools/n2k_check.py --interface pcan --channel PCAN_USBBUS1 --switch-on --conflict --long
```

Without options only OFF commands are sent. `--switch-on` tries ON with 10 % and
switches off again; `--conflict` moves the node with a lower NAME and returns it with
Commanded Address (the node stores the address). Bus-off, hot-plug and power
interruption remain manual tests. The CTest `bench_check_sim` runs the same script
against the simulated node `tests/n2k_sim.c`.

Not performed: physical board execution, linked/flashed device firmware, live
I2C bus measurements, long-duration EEPROM wear test, bus-off/hot-plug testing,
live Cerbo GUIv2 test, NMEA certification or exhaustive protocol conformance.
GitHub CI results are available under the repository Actions tab and apply to
their corresponding commit, not automatically to later edits.

Initial source commit `0ff5a1518df9d2b6a5fd57bbb0e88c55ddcd5c79`:
[successful CI run](https://github.com/djalex95/NMEA2000-STM32/actions/runs/47288121989).
