# Firmware integration

## Ownership and memory

Allocate a persistent `n2k_node` in static/global storage, not on a small task
stack. It contains the TX queue and all reassembly slots. No malloc is used.
Every node API call must run in a single owner context. Callbacks run in that
context and must not re-enter the node.

`send` returns true when the CAN driver accepts a frame; false means retry later.
`cancel_tx` must cancel/drain pending hardware frames before a new claim. This
prevents stale application frames from transmitting with a superseded address.
The included HAL adapters provide cancellation functions; use a wrapper when
your callback context also contains board-specific output state.

The HAL acceptance callback is not physical transmit confirmation. Validate
claim timing and recovery under real bus load/ACK loss before deployment.
The board must handle error-passive/bus-off, peripheral restart and transceiver
standby; a restart must re-enter address claiming, not resume stale queued TX.

## STM32C552 HAL2

Compile `ports/stm32/n2k_stm32_hal2.c` with the board's normal HAL2 headers and
definitions. Configure classic CAN, 250 kbit/s, extended IDs, no BRS, FIFO0 for
accepted extended data frames and rejection of remote/standard frames.

`n2k_hal2_receive` checks identifier type, classic format and DLC before returning
a frame. It uses a 64-byte temporary buffer to safely reject unexpected FD input.
Do not pass local TX echo into the node: matching NAME reception indicates a
duplicate identity and stops application traffic.

The example does not install callbacks or enable IRQs. Enable RX notifications
after `example_start` has initialized the queues and created the tasks. Use an
interrupt priority allowed to call FreeRTOS `FromISR` functions. Only one
serialized RX producer should update the adapter's diagnostic counter.

## FreeRTOS

Compile `ports/freertos/n2k_freertos.c`; enable
`configSUPPORT_STATIC_ALLOCATION=1`. Use `configTICK_RATE_HZ >= 1000` for the
documented queue/work budget, then measure scheduling and bus-load behavior on
the actual firmware. The protocol task processes up to 32 RX frames and eight
commands per pass; it yields one tick between passes.

- ISR: read hardware FIFO and call `n2k_freertos_rx_isr`.
- Protocol task: run `n2k_freertos_task`; it exclusively owns the node.
- EEPROM task: run `n2k_freertos_storage_task` at lower priority.
- Other application tasks: use `n2k_freertos_submit`, not direct node calls.

The storage worker receives a settings snapshot with a revision. It never reads
or writes the node itself. Success acknowledges only that revision; a newer
change remains dirty. Failures are retried, counted, and never reported as saved.
The normal snapshot delay is up to one second plus storage task scheduling and
EEPROM write time. Sudden power loss before completion retains the previous
valid configuration, not necessarily the most recent RAM change.

An accepted command queue submission is not confirmation that the output changed.
For CAN commands, Group Function ACK/status reports reflect processing; firmware
applications should add their own result/event plumbing where needed. Keep
output callbacks short and non-blocking. Report actual applied state only;
do not return success for a failed hardware operation.

The example uses a 1536-word protocol stack and 512-word storage stack. Measure
high-water marks with your callbacks enabled. Monitor `rx_dropped`,
`storage_errors` and `node.stats` in your diagnostics. These counters do not
replace a board-level fault policy.

## M24C04-FMC6TG

The generic backend uses unshifted 7-bit I2C addresses. Set `base_address` to
0x50, 0x52, 0x54 or 0x56 according to E2/E1 straps; bit 0 is EEPROM memory bit A8.
The HAL2 adapter shifts the device address for ST HAL calls and uses an 8-bit
memory subaddress. Do not configure this device as a 16-bit-address EEPROM.

Writes split at every 16-byte page boundary; reads split at 256-byte banks.
Each page write is followed by bounded ACK polling. The included I2C adapter
uses 20 ms transfer timeouts and 10 ms ready polling. Configure WP appropriately.
If other tasks share I2C, wrap these operations with your board's bus mutex.
Only one storage worker may access the library's 512-byte region.

The store alternates slots 0..255 and 256..511. Each has a magic, format version,
payload length, sequence number, explicit little-endian settings, CRC32 and a
commit byte at offset 255. Before replacement, it invalidates/verifies the target
commit byte, writes/verifies the record, then writes/verifies the commit byte.
The other slot is never invalidated. Reads reject torn/corrupted records and
select the newest valid sequence, including sequence wraparound.

Address and string setters validate before committing RAM changes. Firmware
factory-reset logic should pass desired defaults through the settings API and
wait for the resulting configuration to be saved. Do not erase EEPROM from an ISR.

## HAL1 portability

Compile `n2k_stm32_hal1.c` with `N2K_HAL_HEADER` set to the family HAL header and
exactly one of `N2K_HAL1_BXCAN` / `N2K_HAL1_FDCAN`. DLC mapping uses HAL constants
because HAL1 releases differ in whether the numeric DLC is shifted.

Examples:

```cmake
target_compile_definitions(my_firmware PRIVATE
  N2K_HAL_HEADER="stm32f7xx_hal.h" N2K_HAL1_BXCAN)
```

Filter/clock/start/IRQ handling remains in the board project. The generic M24C04
driver can use your existing HAL1 I2C callbacks; only HAL2 I2C wrappers are supplied.

## Reproducible target compile check

`tools/check_stm32.py path/to/compile_commands.json` compiles the library,
HAL2/FreeRTOS ports and example using an existing C552 project's flags and SDK.
It produces ignored object files and never edits, links or flashes that project.
`tools/check_hal1.py` similarly checks against an installed Cube F7 or G0 package.
