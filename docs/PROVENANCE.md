# Provenance

Initial development: December 2026 for djalex95's LED Dimmer and Relay Card.

- `src/`, public headers, adapters, examples and C tests are newly authored for
  this project. The user's `CAN_Dimmer_NUCLEO/App` prototype supplied the initial
  PGN choices and Cerbo-compatible load-control message layout.
- `integrations/cerbo/` starts from the user's `dbus-n2k-dimmer` draft supplied
  for joint development. Changes here add explicit relay capabilities, stricter
  Fast Packet validation and compatibility tests. Original files outside this
  repository were left unchanged.
- The referenced `LevelsensorV1` GitHub repository was not imported. Its contents
  were unavailable during the initial review.
- No ST HAL/CMSIS/FreeRTOS source is vendored. Target compile checks use local
  SDK installations. Their licenses remain with those distributions.
- Reference reading: Timo Lappalainen's NMEA2000 project documentation and ST's
  M24C04 datasheet. No upstream NMEA2000 source files were copied into the C core.

The initial public repository uses MIT for the project code. Existing notices
inside supplied files are preserved. Experimental examples and manufacturer
numbers are not evidence of registration or product certification.
