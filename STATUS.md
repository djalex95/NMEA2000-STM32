# Arbeitsstand NMEA2000-STM32

Stand 20.12.2026. Funktionsumfang in der `README.md`, Änderungen im `CHANGELOG.md`.

Der veröffentlichte Commit f7cd7b1 ist in CAN Relay 0.1.6 und LED Dimmer 0.2.7 für Rev. 0.5 fest referenziert. GitHub-Tests für den Commit erfolgreich. Der separate GX-Treiber wurde als dbus-n2k-dimmer v1.15 veröffentlicht.

## Sendepuffer bei CAN-Ausfall · feature/tx-backpressure

- Automatische Heartbeats, Kanalwerte und Schaltzustände werden beim Senden aus dem aktuellen Zustand gebildet. PGN 65280 hält je Kanal nur die jüngste Messung. Explizite Nachrichten und Antworten behalten die FIFO-Reihenfolge. Nach Ablehnung durch den Treiber erneuter Versuch im nächsten Millisekundentick. Bereits vom CAN-Controller angenommene Frames sind davon ausgenommen.
- Vier Bibliothekstests inklusive Cerbo und 14 Dimmer-Hosttests bestanden. Simulation über 600 Zeitpunkte mit je 20 Poll-Aufrufen, anschließend aktueller Status, Messwert und Fehlerbit. Echte FIFO-Überläufe bleiben in tx_full sichtbar. Test für Ticküberlauf und Adressneustart. Alle Nutzer mit dem neuen n2k_node neu bauen.

## Stand 14.12.2026 – Branch `nmea-dev` (lokal, nicht gepusht)

- Bibliothek: Prüfskript `tools/n2k_check.py` (PCAN) und Simulator `tests/n2k_sim.c`; ausgelöste Kanäle als Error in 127501; Geräte- und Systeminstanz per 126208 auf 60928; 126996 mit 0xFF aufgefüllt und LEN aus der Identität; HAL2-Port prüft jeden TX-Puffer. Am echten Bus mit dem LED-Dimmer-Prototyp und einem Cerbo-Testplatz (Venus OS v3.85) geprüft.
- Cerbo-Treiber `integrations/cerbo` 1.13, läuft auf dem Testplatz: Gerätename vom Knoten; beim CAN LED Dimmer Kanalfunktion (DimMode), Auslösestrom (FuseRating), Hardware-Schwelle (nur Anzeige), Kanalnamen (im Knoten, bis 10 Byte), Startverhalten (StartupState) und Status „Tripped“ bei ausgelöstem Kanal. Treibertests 223/223, `test_n2k_can.py` 140/140. Seit 14.12.2026 eigenes Repo djalex95/dbus-n2k-dimmer (Paketformat, Installation mit venuspkg), hier nur noch der Codec `tools/n2k_can.py`. Details im Treiber-README und `CHANGELOG.md`.
- Offen: Push durch Alex, danach CI-Referenz der LED_DIMMER_FW anheben.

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
