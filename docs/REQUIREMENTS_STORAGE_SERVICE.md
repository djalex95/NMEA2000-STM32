# Anforderung: entkoppelte Persistenz über einen anwendungsseitigen Storage-Dienst

Stand 04.12.2026. Auftrag für die Weiterentwicklung von NMEA2000-STM32, noch keine Implementierung. Bezugsstand: 13cd33cf8ec7542585aaf495f9f582a899739f8a.

## Ziel

Die Firmware betreibt genau einen EEPROM-/Storage-Dienst als FreeRTOS-Task. Dieser besitzt das M24C04, dessen Adressraum, Schreibschutz, Schreibzyklen und physische Transaktionen. NMEA2000 ist ein Client dieses Dienstes, neben Dimmer-Zuständen und weiteren Geräteeinstellungen. FreeRTOS selbst ist kein EEPROM-Treiber: Die Anwendung implementiert den Dienst und nutzt RTOS-Queues für Aufträge/Antworten.

Der portable Bibliothekskern bleibt C11, ohne HAL-/EEPROM-/FreeRTOS-Abhängigkeit, ohne Heap und ohne eigene Speicher-Tasks. Ein optionaler FreeRTOS-Adapter bildet die Schnittstelle auf Queues ab. Das bestehende M24C04-Backend darf als optionales Beispiel bleiben, ist aber keine Voraussetzung und darf den gesamten Speicher nicht automatisch reservieren.

## Verbindliche Anforderungen

STO-01 – Trennung von Daten und Medium
Die Bibliothek stellt ihre persistenten Einstellungen als versionierten, begrenzten Datensatz bereit. Sie kennt keine EEPROM-Adressen, I2C-Adressen, Seitengrößen, Slotgröße oder Gesamtkapazität. Keine feste Reservierung von 512 Byte. Bootloader-/Anwendungsdaten werden nicht als Teil der Bibliothek interpretiert.

STO-02 – Stabile Serialisierung
Dokumentierte Encode-/Decode-Funktionen mit expliziter Endianness, Formatversion und maximaler Länge; keine rohen C-Strukturen persistieren. Länge, Version, Werte und Strings vor Übernahme prüfen. Das aktuelle 134-Byte-Payloadformat kann Ausgangsbasis sein, aber die künftige API darf keine 256-Byte-Slots voraussetzen. Alte Daten entweder migrieren oder explizit UNSUPPORTED_VERSION melden; niemals still überschreiben.

STO-03 – Logischer Schlüssel statt Adresse
Persistenzanfragen verwenden einen logischen Schlüssel/Namespace, z.B. N2K_SETTINGS. Der Dienst entscheidet, ob er mehrere Clients in einem Gesamtrecord speichert oder getrennte Records verwendet. Physisches Format, Kapazitätsbudget, CRC, redundante Records, Commit-Markierung und Wear-Vermeidung gehören dem Dienst. RAM-Revision, Datenformatversion und persistente Commit-Generation sind verschiedene Größen.

STO-04 – Asynchrones Speichern
Der Protokoll-Owner erstellt einen unveränderlichen Snapshot einschließlich Revision/Request-ID. Enqueue darf nicht auf I2C/Flash warten. Ergebnis klar unterscheiden: QUEUED, BUSY, INVALID, TOO_LARGE, UNSUPPORTED. Das spätere Ergebnis meldet COMMITTED oder einen konkreten Fehler. COMMITTED darf erst nach dauerhaftem, verifiziertem Schreiben erfolgen, nicht beim Einreihen.

STO-05 – Thread- und Lebensdauersicherheit
Keine Zeiger auf Task-Stacks oder weiterveränderte Node-Daten in der Queue. Snapshot kopieren oder Eigentum bis Abschluss explizit übertragen. Der Storage-Task greift nie direkt auf n2k_node zu. Antworten werden vom einzigen Node-Owner verarbeitet. Completion für eine alte Revision darf eine inzwischen neuere Änderung nicht als gespeichert markieren. Verhalten bei Zählerüberlauf und erneutem Start des Dienstes definieren.

STO-06 – Laden und Fehler
Beim Start Einstellungen vor Address Claim laden und validieren. Die Anwendung darf vor Schedulerstart synchron laden oder einen asynchronen Startup-Zustand verwenden. Status mindestens OK, NOT_FOUND, CORRUPT, UNSUPPORTED_VERSION und IO_ERROR unterscheiden. IO_ERROR ist kein leeres EEPROM und darf kein automatisches Überschreiben mit Defaults auslösen. Die Anwendung legt den Default-/Recovery-Modus fest.

STO-07 – Nur ein Speicher-Owner
Der bisherige n2k_freertos_storage_task ist im neuen Integrationsmodus deaktivierbar bzw. durch den gemeinsamen Dienst ersetzbar. n2k_freertos_init darf kein M24C04-spezifisches Backend erzwingen. Bibliothek und Dimmer dürfen keinen zweiten konkurrierenden EEPROM-Task betreiben. Ein gemeinsam genutzter I2C-Bus wird zusätzlich auf Anwendungsebene serialisiert.

STO-08 – Speicherzeitpunkt als Policy
Bibliothek meldet Änderungen und kann einen Speicherbedarf signalisieren. Fristen und Zusammenfassung übernimmt die Anwendung; keine unveränderliche Ein-Sekunden-Policy in der Bibliothek. Für den Dimmer gelten 10 Sekunden Ruhezeit nach letzter relevanter Änderung. Dringendere NMEA-Adressänderungen dürfen separat geplant werden, ohne noch nicht fällige Helligkeitsänderungen unbeabsichtigt vorzeitig mitzuschreiben: ein Gesamtrecord muss pro Client den zuletzt freigegebenen Snapshot enthalten.

STO-09 – Gemeinsamer Record ohne Datenverlust
Updates eines Clients dürfen unveränderte Daten anderer Clients nicht löschen. Bei Gesamtrecords kontrolliert der Dienst Generation und Snapshot-Konsistenz. Unbekannte Namespaces nach Firmwarewechsel nicht unbemerkt verwerfen. Ein Speicherfehler lässt den bisherigen gültigen Stand erhalten, Dirty bleibt gesetzt; Retry mit begrenzter Last statt enger Endlosschleife.

STO-10 – Kompatibilität und Migration
Bestehende API-Nutzer erhalten einen dokumentierten Übergang oder eine klar versionierte Breaking Change. Für das M24C04 muss ein Beispiel NMEA-Einstellungen plus vier Kanalzustände gemeinsam speichern, mit Budget für zwei atomare Records. Die bisherige Slot-Dokumentation aktualisieren. Nicht einfach einen zusätzlichen Offset-Parameter einführen: Der bisherige feste 512-Byte-Bedarf würde das Problem nicht lösen.

## Vorgeschlagener API-Vertrag, Namen nicht bindend

- n2k_settings_encode / decode: Schema, Puffer, Länge, Formatversion.
- n2k_get_persist_snapshot: Kopie plus monotone lokale Revision.
- Anwendung: storage_submit(key, schema, revision, payload) mit sofortigem Queue-Ergebnis.
- Anwendung: Completion-Ereignis(key, revision, status) zurück zum Protokoll-Owner.
- n2k_persist_complete: markiert ausschließlich bestätigten Snapshot als dauerhaft; jüngere Änderungen bleiben dirty.

Zeitplanung und Persistenz dürfen die erfolgreiche Bearbeitung von CAN-Nachrichten nicht blockieren. Bestehende Regeln zur Speicherung erst nach erfolgreichem Address Claim erhalten.

## Abnahme

1. Kern ohne FreeRTOS, HAL und EEPROM-Treiber baubar.
2. Fake-Backend, RAM-Backend und FreeRTOS-Queue-Adapter erfüllen denselben Vertrag.
3. NMEA- und Dimmer-Einstellungen über einen Worker speichern und nach Neustart vollständig laden.
4. Tests für Queue voll, veraltete Completion, zwei schnelle Revisionen, I/O-Fehler, unbekannte Version, kaputte CRC, fehlende Records und unveränderte Daten.
5. Stromausfalltests an jedem Commit-Schritt im gemeinsamen Backend; vorheriger oder neuer vollständiger Record, kein gemischter Stand.
6. 10-s-Dimmerfrist bleibt bei vorgezogener NMEA-Speicherung erhalten; keine zusätzliche physische Speicherung ohne semantische Änderung.
7. Normale CAN-Verarbeitung läuft bei langsamen/fehlerhaften EEPROM-Operationen weiter. Ressourcenbedarf statisch begrenzt und dokumentiert.

Nur Dokumentationsauftrag: kein Commit/PR/Issue veröffentlicht und kein Bibliothekscode geändert.
