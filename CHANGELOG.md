# Changelog

## Unreleased — 2026-12-05

- Addressed proprietary PGNs: 126720 is reassembled as fast packet and, like 61184,
  delivered to the message callback; `identity.proprietary` advertises both in 126464.
- Protocol-only nodes (`identity.channels == 0`, e.g. the dimmer bootloader): no
  127500/127501/65280 reports, channel PGNs not advertised.

## 0.1.0 development baseline — 2026-12-04

- Independent C11 node instances with address arbitration and request handling.
- Commanded Address BAM reception, bounded Fast Packet RX/TX and heartbeat.
- Persistent settings with two CRC-protected EEPROM slots and M24C04 backend.
- Single-owner FreeRTOS protocol task and separate snapshot-based EEPROM worker.
- STM32C552 HAL2, STM32F7 bxCAN HAL1 and STM32G0 FDCAN HAL1 adapters.
- Load-control and switch-bank profiles with output callbacks.
- Joint Cerbo bridge development, explicit relay capabilities and hardened RX.
- Host tests, C/Python interoperability tests, target compile-check tools and CI.

Hardware integration and live Cerbo validation are pending; see README scope.
