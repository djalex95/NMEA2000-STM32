# Provenance

Initial development: December 2026.

- `src/`, public headers, adapters, examples and C tests are newly authored for
  this repository. An earlier NUCLEO-based prototype supplied the initial
  PGN choices and Cerbo-compatible load-control message layout.
- The Cerbo driver (formerly `integrations/cerbo/`, since 14.12.2026 its own
  repository djalex95/dbus-n2k-dimmer) started from an earlier `dbus-n2k-dimmer` draft. Changes here add explicit relay capabilities, stricter
  Fast Packet validation and compatibility tests. Original files outside this
  repository were left unchanged.
- No ST HAL/CMSIS/FreeRTOS source is vendored. Target compile checks use local
  SDK installations. Their licenses remain with those distributions.
- Reference reading: Timo Lappalainen's NMEA2000 project documentation and ST's
  M24C04 datasheet. No upstream NMEA2000 source files were copied into the C core.

The initial public repository uses MIT for the project code. Existing notices
inside supplied files are preserved. Experimental examples and manufacturer
numbers are not evidence of registration or product certification.
