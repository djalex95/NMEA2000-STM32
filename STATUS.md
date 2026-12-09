# Arbeitsstand NMEA2000-STM32

Stand: 09.12.2026. Funktionsumfang in der `README.md`, Änderungen im `CHANGELOG.md`.

## Git

- `main` = `24b249d` („Dokumentation projektneutral formuliert“), gepusht; keine offenen Änderungen.
- Tags: v0.1.0, v0.2.0 (zeigt auf `24b249d`). CI: `.github/workflows/test.yml`.

## Nutzer der Bibliothek

| Projekt | Einbindung | Stand |
|---|---|---|
| LED_DIMMER_FW | Nachbarordner `../NMEA2000-STM32`, CI-Ref `tools/ci/nmea2000.ref` | `5572a94` |
| CAN_RELAY/fw | Git-Submodule `lib/NMEA2000-STM32`, Ref `tools/ci/nmea2000.ref` | `5572a94` |

Beide stehen noch vor v0.2.0 (u. a. `n2k_persistence`, proprietäre PGNs 61184/126720, protokollreine Knoten).

## Letzte Prüfung

- Host- und Interop-Tests sowie Compile-Checks (STM32C552 HAL2, STM32F767 bxCAN, STM32G0B1 FDCAN) laut README/CI. In dieser Sitzung nicht erneut ausgeführt.

## Offene Punkte

1. Validierung auf echter Hardware und am Cerbo GX (laut README noch nicht erfolgt; kein zertifizierter Stack).
2. Nutzerprojekte auf v0.2.0 anheben.
