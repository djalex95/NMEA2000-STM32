# Changelog

## Unreleased

- Keep periodic reports and latest per-channel measurements out of the reply FIFO.
  Retry a blocked driver on the next millisecond tick. Rebuild consumers because
  n2k_node grew. Frames already accepted by the CAN controller are unaffected.

- Cerbo driver moved to its own repository djalex95/dbus-n2k-dimmer (history
  kept, SetupHelper package format, installer venuspkg). `integrations/cerbo`
  holds only a pointer. The codec stays as `tools/n2k_can.py`, its test is
  `tests/test_n2k_can.py`; the `cerbo_driver` CTest is gone.
- Cerbo driver 1.13: a tripped channel of the CAN LED Dimmer (127501 Error) shows
  Status 0x02 "Tripped" (red in gui-v2) until it is cleared; switching it on once
  clears it in the node, the second switch-on turns it on. n2k_can: 127501 decoder.
- Cerbo driver 1.12: start behaviour of the CAN LED Dimmer on the standard path
  Settings/StartupState (gui-v2 "Startup switch state"): -1 restore = last value,
  0 = all off, 1 (on) is refused; one value for all channels (ops 10/11). The
  hardware trip entry gets Settings/Adjustable 0 so gui-v2 shows it read-only.
- Cerbo driver 1.11: channel names live in the node (firmware with schema 1
  ops 8/9): Settings/CustomName mirrors the node, writes go to the node (max
  10 bytes UTF-8, no control characters, longer is refused); a name kept only on
  the GX is written once into a node without a name. Older firmware keeps names
  on the GX. The hardware trip is display only (node: highest channel + 1 A).
- Cerbo driver 1.10: DimMode is the only choice on the channel page; Type follows
  it and ValidTypes holds just that type, so gui-v2 shows Type as text.
- Cerbo driver 1.9: hardware trip current as an extra entry "HW-Schwelle (alle
  Kanaele)" (/SwitchableOutput/hwtrip, no State, ValidTypes 0) with Settings/FuseRating,
  so it is set in the device settings next to the channels; current texts no
  longer fail on string values from SetValue.
- Cerbo driver 1.8: curve and trip current on the standard paths that gui-v2 (1.3+)
  shows on the output page: Settings/DimMode (0 on/off, 1 linear, 2 optical/CIE)
  and Settings/FuseRating (A); replaces DimmingCurve/TripCurrent from 1.7.
- Cerbo driver 1.7: channel configuration of the CAN LED Dimmer (0.2.x) over
  schema 1 ops 4..7 on PGN 126720 (addressed fast packet). Settings/Type
  (on/off or dimmer), Settings/DimmingCurve, Settings/TripCurrent per channel and
  /Settings/HardwareTripCurrent come from the node every 30 s and GUI writes go to
  the node; a refused write falls back to the node's value. On/off channels are
  switched with State only (no duty field) and refuse Dimming.
- Cerbo driver 1.6: the node owns the name. /CustomName always shows Installation
  Description 1, GUI edits are written to the node by default (`--no-write-name`
  to turn off), 126998 is requested every 30 s and 1 s after a write.
- 126996: Load Equivalency Number from `identity.load_equivalency`.
- 126996: text fields are padded with 0xFF instead of the NUL bytes from the
  identity arrays; Venus OS kept the NULs and the D-Bus rejected the strings.
- Cerbo driver: 126996 texts are cut at the first NUL as well; a refused GUI
  command now falls back to the reported state even if that did not change.
- HAL2 port: `n2k_hal2_tx_pending()` checks each TX buffer; HAL2 2.1.0 reports
  `HAL_FDCAN_TX_BUFFER_ALL` as pending only when all buffers are pending, so
  `n2k_hal2_cancel()` could report "nothing pending" too early.
- ISO Request 59904 is accepted with 3..8 data bytes (padded requests), not only DLC 3.
- Device/system instance via 126208 Command on 60928 (fields 3, 4, 8), applied
  after the ACK with a new address claim and persisted.
- `n2k_observe_fault()`: a faulted channel is reported as Error (2) in 127501.
- `tools/n2k_check.py`: bench check of a node over python-can (e.g. PCAN-USB) with
  claim, product/configuration information, PGN list, heartbeat, 127500/127501 reports,
  126208/127502 commands, NAK, optional ON test, address conflict and Commanded Address.
  `tests/n2k_sim.c` simulates a node for its host self-test (`bench_check_sim`).

## 0.2.0 — 2026-12-09

- Shared storage service `n2k_persistence` (EEPROM/flash) with documentation;
  Cerbo driver and tests updated accordingly.
- Addressed proprietary PGNs: 126720 is reassembled as fast packet and, like 61184,
  delivered to the message callback; `identity.proprietary` advertises both in 126464.
- Protocol-only nodes (`identity.channels == 0`, e.g. a bootloader): no
  127500/127501/65280 reports, channel PGNs not advertised.
- Doxygen documentation of the public API and the ports.

## 0.1.0 development baseline — 2026-12-04

- Independent C11 node instances with address arbitration and request handling.
- Commanded Address BAM reception, bounded Fast Packet RX/TX and heartbeat.
- Persistent settings with two CRC-protected EEPROM slots and M24C04 backend.
- Single-owner FreeRTOS protocol task and separate snapshot-based EEPROM worker.
- STM32C552 HAL2, STM32F7 bxCAN HAL1 and STM32G0 FDCAN HAL1 adapters.
- Load-control and switch-bank profiles with output callbacks.
- Cerbo bridge development, explicit relay capabilities and hardened RX.
- Host tests, C/Python interoperability tests, target compile-check tools and CI.

Hardware integration and live Cerbo validation are pending; see README scope.
