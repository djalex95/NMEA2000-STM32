# NMEA2000-STM32

Portable C11 NMEA 2000 library for STM32-based CAN nodes such as load
controllers (dimmers) and switch banks (relays), with a Cerbo GX / Venus OS
D-Bus bridge. MIT licensed.

**Status: 0.2.0 development release.** Host-tested and compile-checked against
STM32C552 HAL2, STM32F767 bxCAN HAL1 and STM32G0B1 FDCAN HAL1. Not yet validated
on real hardware or a live Cerbo GX; not a certified NMEA 2000 stack.

The protocol core has no HAL, RTOS, heap allocation or global singleton. Each
`n2k_node` owns its buffers and state. Applications may use a main loop or the
included FreeRTOS adapter.

## Included

- Address Claim with NAME arbitration, conflict recovery, 250 ms claim wait,
  cannot-claim state, and duplicate-NAME detection. Startup uses the last saved
  address. A firmware address change starts a new claim before persisting it.
- ISO Request / negative acknowledgement, product/configuration information,
  supported-PGN lists and heartbeat.
- Fast Packet with bounded independent sessions, sequence/destination checks,
  timeout handling and complete-message TX queue reservation.
- Commanded Address via the 9-byte global ISO-TP BAM transfer (two DT packets).
- Load-controller reports and Group Function commands for switching/dimming,
  binary switch-bank control/status and optional per-channel measurements.
- Installation descriptions writable via CAN or the firmware API.
- Versioned, CRC32-protected settings in two alternating EEPROM records.
- M24C04 driver with 16-byte page splitting, A8 bank addressing, bounded ACK
  polling through callbacks, readback verification and write suppression.
- FreeRTOS ISR queue, protocol task and separate EEPROM task. Application
  commands cross a queue; only the protocol task mutates the node.
- Cerbo bridge draft, codec/driver tests, hardware-relay configuration and
  an actual C/Python compatibility test.

## Layout

| Directory | Purpose |
| --- | --- |
| `include/`, `src/` | Portable core, persistent settings and M24C04 backend |
| `ports/stm32/` | HAL2 C552 and HAL1 bxCAN/FDCAN adapters |
| `ports/freertos/` | Static queues and two task entry points |
| `examples/` | C552 FreeRTOS integration for dimmer or relay profiles |
| `tools/` | Bench check (`n2k_check.py`) and the Python codec `n2k_can.py` shared with the Cerbo driver |
| `tests/` | Bus simulation, parser, power-loss and interoperability tests |
| `docs/` | Protocol scope, integration requirements and validation record |

## Build and test on a PC

Requires CMake 3.21+, a C11 compiler and Python 3 for the Cerbo tests.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Debug
cmake --build build --config Debug
ctest --test-dir build -C Debug --output-on-failure
```

On Windows, run from a Visual Studio Developer terminal or select an installed
Visual Studio CMake generator. No D-Bus, CAN adapter or STM32 hardware is needed
for these tests. GitHub Actions runs Windows/Linux tests and Linux ASan/UBSan.

## Embed in firmware

```cmake
set(N2K_BUILD_TESTS OFF CACHE BOOL "" FORCE)
add_subdirectory(external/NMEA2000-STM32)
target_link_libraries(my_firmware PRIVATE n2k)
# Add the selected HAL adapter and, optionally, the FreeRTOS adapter to your
# firmware target with its existing HAL/RTOS include paths and definitions.
```

Pin the library to a reviewed commit or release in each firmware repository.
Keep Cube-generated code in the board project. The library does not choose pins,
clocks, transceiver controls, interrupt priorities, output boot states or channel
counts. See [integration instructions](docs/INTEGRATION.md).

For **STM32C552RET6** and **STM32C552CET6**, use the HAL2 adapter and
[`examples/stm32c552_freertos.c`](examples/stm32c552_freertos.c). A relay profile
sets `dimmable_mask=0`; a dimmer sets one bit per PWM-capable channel.

## Address and settings behavior

1. Load a valid EEPROM record. If both records are invalid, use firmware defaults.
   Treat an I2C read error as a fault, not as an empty EEPROM.
2. Initialize with a uniquely provisioned manufacturer/unique-number identity.
3. Claim the saved/default address. Resolve conflicts using the full 64-bit NAME.
4. Persist the successfully claimed address and later settings changes.
5. On restart, claim again: a stored address is not a permanent reservation.

Addresses and device/channel instances are different things. Device instances
are explicitly configured; address arbitration does not assign application
instances. Truncating a 96-bit STM32 UID to 21 bits does **not** guarantee unique
NAMEs. Production provisioning must avoid duplicate manufacturer/unique-number
pairs. No manufacturer number is hardcoded into the core.

The **legacy standalone EEPROM backend** reserves all 512 bytes of the M24C04.
It remains available for compatibility. Applications sharing the EEPROM with
other settings should instead use `n2k_persistence.h`: a schema-versioned logical
settings codec and revision snapshot, without physical storage ownership.
See [shared storage integration](docs/SHARED_STORAGE.md). Do not run both writers
on the same EEPROM. Output on/off and brightness remain application-owned.

## Cerbo GX

The bridge is a development companion, not a finished integration. Its CAN
commands are tested against the C implementation. Hardware relay channels are
configured by **NAME and channel**, so address changes do not break the mapping:

```sh
python3 dbus_n2k_dimmer.py --channel can0 --write-name \
  --relay-channel C03C8C00FF400001:0
```

Replace the example NAME with the actual NAME from your device. Repeat the flag
for further relay channels, or put it in `EXTRA` in the bridge's `config` file.
This avoids interpreting an unavailable PWM value as proof of hardware capability.
The driver lives in its own repository,
[dbus-n2k-dimmer](https://github.com/djalex95/dbus-n2k-dimmer), installed with
[venuspkg](https://github.com/djalex95/venuspkg).

## Scope and next integration work

The initial interoperability profile uses **127500 + 126208** for dimming and
**127501/127502** for switch banks. Experimental Lighting Zone PGN 130561 from
an earlier prototype is **not implemented or advertised**; its field
interpretation needs an independently verified reference before inclusion.
General ISO-TP RTS/CTS, all Group Function variants, remote bank-instance writes and
arbitrary vendor PGNs are not implemented. See the exact
[protocol contract](docs/PROTOCOL.md).

Open integration work per board: connect real PWM/relay and current/voltage callbacks, confirm
EEPROM straps/WP and ownership, and test simultaneous startup, hot-plug, bus-off,
power interruption and Cerbo GUIv2 control on physical hardware. Bus-off recovery
and actual transmit-completion timing remain board responsibilities.

## Sources

The C implementation was written for this repository, informed by earlier
prototypes. The Cerbo bridge started from an earlier draft and is maintained
here alongside the protocol. See [provenance](docs/PROVENANCE.md).

- [NMEA2000 reference implementation documentation](https://ttlappalainen.github.io/NMEA2000/)
- [ST M24C04 datasheet](https://www.st.com/resource/en/datasheet/m24c04-w.pdf)

Open-source interoperability tests do not establish full standards conformance.
