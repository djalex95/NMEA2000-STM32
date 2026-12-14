# dbus-n2k-dimmer

Bringt NMEA-2000-Lastregler (PGN 127500) als `com.victronenergy.switch` auf
den D-Bus eines GX-Geräts. Danach erscheinen sie in Venus OS unter
**Switches** — mit Ein/Aus und Dimmregler.

Funktioniert mit Knoten auf Basis von NMEA2000-STM32 und grundsätzlich mit jedem
Knoten, der PGN 127500 sendet und 126208-Commands darauf annimmt.

## Warum das nötig ist

Venus OS erkennt am NMEA-2000-Eingang nur eine feste Liste von Gerätetypen.
Dimmer sind nicht darunter — der Energy Solutions Smartswitch DC4 wird nicht
etwa über einen generischen 127501/127502-Empfänger eingebunden, sondern über
seine Victron-Product-ID, fest verdrahtet im geschlossenen `vecan-dbus`. Mit
einer eigenen Geräte-Identität kommt man da nicht hinein.

Ein eigener D-Bus-Dienst umgeht das komplett. Er hängt an keiner Zulassung und
an keiner Hersteller-ID.

## Wie es arbeitet

1. Der Treiber beansprucht eine **eigene Adresse** auf dem CAN-Bus
   (ISO Address Claim, Standardwunsch 200). Ohne beanspruchte Adresse darf er
   keine adressierten Nachrichten schicken — ein stiller Mithörer, der trotzdem
   sendet, gehört auf einen NMEA-2000-Bus nicht.
2. Er hört mit, wer **PGN 127500** sendet, und sammelt **8 Sekunden lang**
   dessen Kanäle ein, bevor er den Dienst auf den Bus legt. Das ist nötig, weil
   die Oberfläche die Liste der `SwitchableOutput`s beim Registrieren liest —
   was später dazukommt, steht zwar auf dem D-Bus, taucht im GUI aber nicht mehr
   auf. Jeder Sender wird zu einem eigenen `com.victronenergy.switch`-Dienst,
   jede Connection ID zu einem `SwitchableOutput`.
3. Name, Modell und Firmwarestand kommen aus **60928 / 126996 / 126998**,
   Strom und Spannung je Kanal aus dem herstellereigenen **PGN 65280**.
4. Schreibt der Benutzer im GUI `State` oder `Dimming`, geht eine
   **126208 Command Group Function** auf 127500 an den Knoten.

Der angezeigte Zustand kommt **ausschließlich** aus der 127500-Meldung des
Knotens, nie aus dem, was wir befohlen haben. Das GUI zeigt damit immer, was
das Gerät wirklich tut — wenn ein Befehl nicht ankommt, springt der Regler
zurück, statt eine Änderung vorzutäuschen.

Als stabiler Schlüssel dient der **64-Bit-NAME**, nicht die Quelladresse.
Zieht ein Knoten nach einem Adresskonflikt um, folgt der Dienst ihm, ohne dass
in VRM ein neues Gerät entsteht.

### Regler oder Schalter

Jeder Kanal lässt sich im GUI zwischen **Dimmer** und **Ein/Aus-Schalter**
umschalten (`Settings/Type` 2 bzw. 1, `ValidTypes` = 6). Im Schaltbetrieb heißt
„ein" volle Helligkeit — sonst schaltet man ein und es passiert kaum etwas, weil
der Kanal noch auf 5 % steht. Der vorherige Dimmwert wird gemerkt und beim
Zurückschalten auf Dimmer wieder hergestellt.

Typ, Kanalname, Gruppe und `ShowUIControl` liegen in **localsettings** unter
`/Settings/Devices/n2kdimmer_<NAME>/<kanal>/` — sie überleben also einen
Neustart und stecken in einem Backup des GX. Nicht in einer eigenen Datei.

### Klassische Oberfläche (gui-v1)

> **Korrektur.** Hier stand, gui-v1 lasse sich mit eigenen QML-Dateien nicht
> nachrüsten. Das ist falsch. Was stimmt und was nicht:

Die Zuordnung Dienstname → Diensttyp steckt tatsächlich im **kompilierten**
Binary (`DBusService` in C++), und `victronenergy/gui` ist im Gegensatz zu
`gui-v2` **nicht** öffentlich.

Die QML-Dateien liegen aber als **normale Dateien** unter
`/opt/victronenergy/gui/qml/` und sind editierbar. GuiMods macht genau das —
es patcht dort unter anderem `PageMain.qml` (`qmlDir=/opt/victronenergy/gui/qml`
in dessen SetupHelper).

Und `PageMain.qml` verwirft unbekannte Dienste **im QML**, nicht im Binary:

```qml
function addService(service)
{
	var name = service.name
	var page
	switch(service.type)
	{
	case DBusService.DBUS_SERVICE_TANK:   page = tankPage;   break;
	...
	default:
		console.log("unknown service " + name)
		return;
	}
	deviceList.append(service, page.createObject(root, {service: service, bindPrefix: service.name}))
}
```

`service.name` steht also zur Verfügung. Ein eigener Zweig davor — auf den
Namen statt auf den Typ — kann einen `com.victronenergy.switch`-Dienst auf eine
selbst mitgebrachte Seite lenken. Ein `console.log` im `default:`-Zweig ist
kein Riegel.

**Offen bleibt eine Frage**, die sich nur auf dem Gerät beantworten lässt: ob
das C++-Modell `DBusServices` unbekannte Dienstnamen überhaupt nach QML
durchreicht oder schon vorher aussortiert. Der `default:`-Zweig legt nahe, dass
es sie durchreicht. Der Test dauert eine Sekunde und ändert nichts:

```sh
grep -a "unknown service" /var/log/gui/current | tail
```

Steht dort der Dimmer-Dienst, sieht das QML ihn und ein Patch trägt. Steht er
nicht da, bleibt nur der Weg über eine Dienstklasse, die gui-v1 schon kennt.

Welche Diensttypen das Binary überhaupt kennt:

```sh
grep -ao "DBUS_SERVICE_[A-Z_]*" /opt/victronenergy/gui/gui | sort -u
```

Was die klassische Oberfläche kennt, ist `com.victronenergy.dcload`. Deshalb
ist die Dienstklasse einstellbar (`SERVICE_CLASS` in `config`):

| Wert | Verhalten |
|---|---|
| `switch` (Standard) | Nur `com.victronenergy.switch`. Switch-Panel der neuen Oberfläche, in der klassischen Geräteliste unsichtbar. |
| `dcload` | Ein einziger Dienst als `com.victronenergy.dcload`, der die `SwitchableOutput`s mitführt. Steht in beiden Gerätelisten. |
| `both` | Zwei Dienste: `switch` zum Bedienen, `dcload` für die klassische Liste. Sicher, aber der Dimmer erscheint zweimal. |

Zur Einordnung: die Victron-Dokumentation sagt ausdrücklich, dass *jeder*
Dienst `SwitchableOutput`s tragen darf, und Victrons eigener `dbus-shelly`
macht genau das — er hängt sie an `acload`, `pvinverter` oder `genset`, statt
`com.victronenergy.switch` zu benutzen. Ob die **neue** Oberfläche die Kanäle
auch an einer `dcload` rendert, steht nirgends geschrieben; für `dcload`
speziell ist das unbelegt. Wenn `dcload` bei dir funktioniert, ist es die
elegantere Lösung — sonst `both`.

**Bedienen** lässt sich der Dimmer in der klassischen Oberfläche in keinem
Fall: eine `dcload` hat in der Victron-API keine schreibbaren Pfade. Sichtbar
mit Strom, Spannung, Leistung und Energiezähler — mehr ist nicht drin.

### Strom und Spannung

`/SwitchableOutput/<x>/Current` und `/Voltage` je Kanal, gespeist aus PGN 65280.
Für „Strom je Schaltausgang" gibt es in den offenen PGN-Listen nichts Passendes:
127500 hat kein Stromfeld, und 127506/127751 messen einen DC-Zweig statt eines
einzelnen Kanals. Maretron löst das über herstellereigene PGNs, und genau dafür
ist der Bereich 65280–65535 da. Die ersten zwei Bytes tragen wie vorgeschrieben
Manufacturer Code und Industry Group; Frames mit fremdem Code werden verworfen,
statt sie fehlzudeuten.

Solange kein Messwert hereinkommt, bleiben die Pfade leer — statt eine Null
anzuzeigen, die es so nicht gibt.

## Eine eigene D-Bus-Verbindung je Dienst

Der Treiber legt für **jeden** Dienst eine eigene `dbus.bus.BusConnection` an,
statt sich `dbus.SystemBus()` zu teilen. Das ist keine Vorsicht, sondern
Pflicht:

* `dbus.SystemBus()` und `dbus.SessionBus()` sind Singletons — jeder Aufruf
  liefert dieselbe Verbindung.
* `VeDbusService` exportiert in seinem Konstruktor bedingungslos ein Objekt
  auf dem Pfad `/` (`VeDbusRootExport` in `vedbus.py`).
* Ein Objektpfad darf pro Verbindung nur einmal vergeben sein.

Jeder Dienst außer dem ersten scheitert sonst mit

```
KeyError: Can't register the object-path handler for '/': there is already a handler
```

Das betrifft zwei Fälle, und beide sehen nach etwas anderem aus:

| Fall | Symptom |
|---|---|
| `SERVICE_CLASS=both` | die `dcload` kommt nie auf den Bus, nur der `switch` |
| **zwei Dimmerknoten am selben Bus** | der zweite Knoten fehlt komplett |

Mit einem Knoten und `SERVICE_CLASS=switch` fällt gar nichts auf — deshalb ist
das lange unbemerkt geblieben. `velib_python` macht es in `dbusmonitor.py`
selbst so: eigene `BusConnection` statt des geteilten Singletons.

Für `localsettings` gilt das nicht: `SettingsDevice` liest nur und exportiert
nichts, das bleibt auf der gemeinsamen Verbindung.

Scheitert das Anlegen trotzdem, gilt der Knoten **nicht** als erledigt: der
Treiber räumt halb Angelegtes ab und versucht es später erneut, mit wachsendem
Abstand. Vorher wäre `self.service` gesetzt geblieben — der Knoten hätte als
fertig gegolten und wäre dauerhaft verschwunden, ohne dass etwas im Log fehlt.

## Installation

Schritt für Schritt inklusive sauberer Neuinstallation: **[INSTALL.md](INSTALL.md)**.

```sh
scp -r dbus-n2k-dimmer root@<gx-ip>:/data/
ssh root@<gx-ip> "sh /data/dbus-n2k-dimmer/install.sh"
```

Braucht kein `python-can` — der Treiber spricht SocketCAN direkt über
`AF_CAN` aus der Standardbibliothek.

`velib_python` nimmt er, wenn vorhanden, aus
`/opt/victronenergy/dbus-systemcalc-py/ext/velib_python`. Sicherer ist eine
eigene Kopie, die kein Firmware-Update wegräumen kann:

```sh
git clone https://github.com/victronenergy/velib_python \
          /data/dbus-n2k-dimmer/ext/velib_python
```

Die mitgelieferte Kopie hat Vorrang.

### Was ein Venus-OS-Update damit macht

Bleibt erhalten:

* `/data/dbus-n2k-dimmer` samt `config` — `/data` ist genau dafür da.
* `/data/rc.local` mit dem Eintrag, der den Dienst wieder einhängt.
* Alle Einstellungen in localsettings: DeviceInstance, Kanaltyp, Kanalname,
  Gruppe, Energiezähler. Die liegen in `/data/conf/settings.xml`.

Wird weggeräumt:

* Der Symlink in `/opt/victronenergy/service` — ein Update ersetzt `/opt`
  komplett. Genau deshalb steht der Eintrag in `rc.local`.
* `/service` sowieso, das ist ein tmpfs und entsteht bei jedem Start neu.

Der `rc.local`-Eintrag legt **beide** Symlinks an, und das mit Absicht:
`/opt/victronenergy/service/…` für alle späteren Starts und `/service/…` für
genau diesen. `/service` wird beim Booten einmalig aus
`/opt/victronenergy/service` befüllt — läuft `rc.local` erst nach diesem
Kopiervorgang, würde ein Eintrag allein in `/opt` den Dienst erst beim
übernächsten Start hochbringen. Mit beiden Symlinks ist die Reihenfolge egal.

Der Block ist mit `# >>> dbus-n2k-dimmer >>>` markiert und wird bei jedem
`install.sh` ersetzt statt ein zweites Mal angehängt.

Was ein Update trotzdem brechen kann:

* **velib_python.** Der Treiber nimmt es aus
  `/opt/victronenergy/dbus-systemcalc-py/ext/velib_python`, und dieser Pfad ist
  Konvention, nicht Zusage. Eine eigene Kopie unter `ext/velib_python` hat
  Vorrang und ist die sichere Variante.
* **Die Switch-API selbst.** Sie ist dokumentiert und Victrons eigener
  `dbus-shelly` benutzt dieselbe, sie wird also nicht leichtfertig geändert —
  in v3.70 sind aber die GX-Relais auf `/SwitchableOutput` umgezogen, so etwas
  kommt vor.

Nach einem Update einmal nachsehen:

```sh
svstat /service/dbus-n2k-dimmer
tail -20 /var/log/dbus-n2k-dimmer/current
```

Steht der Dienst nicht, hilft in aller Regel schon:

```sh
sh /data/dbus-n2k-dimmer/install.sh
```

### Deinstallation

```sh
sh /data/dbus-n2k-dimmer/uninstall.sh
rm -rf /data/dbus-n2k-dimmer
```

Entfernt auch die Einträge in localsettings unter
`/Settings/Devices/n2kdimmer_…` — sonst überleben DeviceInstance, Kanaltypen
und Energiezähler jede Neuinstallation.

### Kontrolle

```sh
svstat /service/dbus-n2k-dimmer
tail -F /var/log/dbus-n2k-dimmer/current
dbus -y | grep switch
```

### Wenn nichts passiert

Der schnellste Weg zur echten Fehlermeldung ist der Vordergrundlauf — daemontools
verschluckt Startfehler sonst in einer Neustartschleife:

```sh
python3 /data/dbus-n2k-dimmer/dbus_n2k_dimmer.py --channel can8 -d
```

Die drei häufigsten Ursachen:

* **Kein Log, kein `svstat`.** `/service` ist ein tmpfs und wird nur beim Booten
  aus `/opt/victronenergy/service` befüllt — ein dort nachträglich angelegter
  Symlink bewirkt bis zum Neustart nichts. `install.sh` legt deshalb beide an:
  `/opt/victronenergy/service/…` für dauerhaft, `/service/…` für sofort.
* **`run: not found`.** CRLF aus Windows. Der Kernel sucht dann einen Interpreter
  namens `/bin/sh\r`. `install.sh` bereinigt das inzwischen selbst.
* **Nur ein Kanal im GUI sichtbar.** Behoben ab Version 1.1 durch das
  Sammelfenster. Wer eine ältere Version laufen hat, erkennt es im Log daran,
  dass `registered ourselves on D-Bus` mitten zwischen den `Kanal … angelegt`-
  Zeilen steht.
* **Falscher CAN-Port.** `ip -br link | grep can`. Auf dem Cerbo ist `can0`
  VE.Can und `can1` BMS-Can; bei einem USB-CAN-Adapter oder einer CAN-HAT an
  Venus OS auf dem Raspberry Pi kann die Nummer ganz anders ausfallen (`can8`
  ist gesehen worden). Der Wert steht in `config`.

## Einstellungen

Alles Konfigurierbare steht in **`config`** im Installationsverzeichnis.
`service/run` liest die Datei ein, `install.sh` fasst sie nicht an — ein Update
des Treibers überschreibt sie also nicht.

```sh
vi /data/dbus-n2k-dimmer/config
svc -t /service/dbus-n2k-dimmer      # übernehmen
```

```sh
CHANNEL=can8            # ip -br link | grep can
ADDRESS=200             # Wunschadresse auf dem Bus
GROUP="Beleuchtung"     # gleiche Gruppe = eine Karte im Switch-Panel
SERVICE_CLASS=switch    # switch | dcload | both
EXTRA=""                # z. B. "-d" oder "--only 14"
```

## Optionen

Direkt an `dbus_n2k_dimmer.py`, für den Vordergrundlauf:

| Option | Bedeutung |
|---|---|
| `--channel can0` | SocketCAN-Schnittstelle. Welche es gibt: `ip -br link \| grep can` |
| `--address 200` | Wunschadresse auf dem Bus. Bei Konflikt weicht der Treiber selbst aus. |
| `--base-instance 50` | Start-DeviceInstance, falls `localsettings` noch keine vergeben hat |
| `--group "Beleuchtung"` | Gruppenname. Gleiche Gruppe = eine Karte im Switch-Panel. |
| `--service-class switch\|dcload\|both` | Dienstklasse, siehe oben |
| `--only 14` | nur diese Quelladressen bedienen, mehrfach angebbar |
| `--no-write-name` | `/CustomName` nicht per 126208 in den Knoten schreiben. Standard ist schreiben: der Knoten führt den Namen (gilt dort auch für BLE), das GUI zeigt immer seinen Namen, 126998 wird alle 30 s nachgefragt |
| `--session-bus` | zum Testen auf dem Session-Bus statt dem System-Bus |
| `-d` | ausführliches Log |

Dauerhaft geändert wird das in `config`.

## Tests

```sh
python3 test_n2k_can.py     # 135 Prüfungen: PGN-Codecs, Fast Packet, NAME
python3 test_driver.py      # 126 Prüfungen: der ganze Treiber
```

Beide laufen ohne CAN-Hardware, ohne D-Bus und ohne Venus OS — `test_driver.py`
ersetzt D-Bus, GLib und den CAN-Socket durch Attrappen und prüft dann genau die
zwei Richtungen, auf die es ankommt: CAN-Frame rein → D-Bus-Pfade stimmen, und
D-Bus-Schreibzugriff → richtiges CAN-Frame raus.

Enthalten sind unter anderem der echte Cerbo-Mitschnitt einer Umbenennung und
das Carling/Maretron-Referenzframe `ff 0b 02 00 00 64 00 00`.

## Was der Knoten können muss

* **PGN 127500 senden**, zyklisch und bei jeder Änderung. Byte 1 =
  Connection ID, Byte 2 = State (2 = ein), Byte 5 = PWM Duty in Prozent.
* **PGN 126208 Command auf 127500 annehmen**, Parameterindizes
  2 = Connection ID, 3 = State, 6 = PWM Duty Cycle, je ein Byte.
* **PGN 60928** beantworten — daher kommt der Schlüssel.
* Für die Stromanzeige: **PGN 65280** im Layout aus `n2k_config.h` der Firmware.
  Ohne das bleiben `Current` und `Voltage` einfach leer.
* Schön, aber nicht nötig: 126996 für den Produktnamen, 126998 für den
  Custom Name.

## Grenzen

* Das VRM-Switch-Panel im Web zeigt `com.victronenergy.switch` nach
  Community-Stand noch nicht in Produktion, nur die lokale Konsole. Kann sich
  geändert haben — im Zweifel selbst nachsehen.
* Die Feldlayouts stammen aus der offenen Canboat-Datenbank und aus
  `ttlappalainen/NMEA2000`, **nicht** aus der lizenzierten
  NMEA-2000-Spezifikation. Für ein Produkt braucht es eine NMEA-Mitgliedschaft,
  einen zugeteilten Manufacturer Code und eine Zertifizierung.
* `Settings/StartupState` wird bewusst nicht veröffentlicht: die Victron-Doku
  widerspricht sich dort selbst (`2 = restore` an einer Stelle,
  `-1 = restore` an einer anderen).
* Die Bedienelemente erscheinen im **Switch-Panel**. Ob sie zusätzlich auf der
  Geräteseite in der Geräteliste auftauchen, entscheidet die Oberfläche (QML) —
  darauf hat ein Treiber keinen Einfluss. Was von unserer Seite dafür nötig ist,
  steht: `Name`, `Settings/CustomName`, `Settings/ShowUIControl` (1 = in allen
  Oberflächen zeigen), `Settings/Type` und ein `ValidTypes` mit gesetztem Bit.
* PGN 65280 ist **herstellereigen**, nicht standardisiert. Sender und Empfänger
  müssen dasselbe Layout benutzen; ein fremdes Gerät versteht es nicht.
* Getestet gegen STM32-Knoten mit dieser Bibliothek. Andere Hersteller können
  die Parameterindizes von 126208 anders belegen.


## Optional: bestaetigter Fehlerreset (Treiber 1.5)

Fuer Knoten, die den proprietaeren Fehlerreset (PGN 61184, Schema 1) unterstuetzen,
gibt es zusaetzlich je Kanal
`/SwitchableOutput/<cid>/Settings/ResetFault` (1 schreiben), `ResetFaultResult`
(None pending/unbekannt, 0..4 Firmwareergebnis, -1 Timeout) und `Faults`.
Der Treiber fragt Fehler alle 2 s ab; Reset erfolgt ausschliesslich explizit,
mit adressiertem PGN 61184 Schema 1 und passendem Antwort-Token. Keine automatischen
Reset-Retries. Reset schaltet den Kanal nicht ein. Der Trigger wird nach Antwort
oder 3-s-Timeout wieder 0. Diese D-Bus-Erweiterung erzeugt noch keinen sichtbaren
Knopf in der unveraenderten GX-GUI; Oberflaechenintegration und Hardwaretest stehen aus.
Das Wire-Format ist in der Firmware-Dokumentation des jeweiligen Geraets
beschrieben. Der Treiber erkennt solche Knoten derzeit an Modell und
Softwareversion (`_private_supported()` im Treiber). Nicht mit einem standardisierten NMEA-Reset
oder einem funktionierenden Update-Bootloader verwechseln.

## Optional: Kanalkonfiguration im Knoten (Treiber 1.7)

Beim CAN LED Dimmer (Firmware 0.2.x) fuehrt der Knoten Kanalfunktion und
Ausloesestroeme. Der Treiber liest sie alle 30 s (Schema 1, Op 4 und 6 auf PGN
126720) und schreibt Aenderungen aus dem GUI in den Knoten (Op 5 und 7):

* `/SwitchableOutput/<cid>/Settings/Type`: 1 Ein/Aus, 2 Dimmer (Flag ON_OFF im Knoten).
* `/SwitchableOutput/<cid>/Settings/DimMode`: 0 Dimmen aus (Ein/Aus), 1 linear, 2 optisch (CIE 1931).
  Standardpfad, gui-v2 ab 1.3 zeigt ihn auf der Kanalseite als "Dim mode". Er ist
  die einzige Auswahl: Type folgt daraus (0 -> Toggle, sonst Dimmable), ValidTypes
  enthaelt nur diesen Typ, das GUI zeigt den Typ deshalb nur als Text.
* `/SwitchableOutput/<cid>/Settings/FuseRating`: Ausloesestrom in A (0,5 bis 9,5).
  Standardpfad, gui-v2 zeigt ihn als "Fuse rating", aber nur in ganzen Ampere.
* `/Settings/HardwareTripCurrent`: gemeinsame Hardware-Schwelle in A, nur Anzeige (ab
  Treiber 1.11): der Knoten rechnet sie aus (hoechster Kanalwert + 1 A, 2,5–9,5 A).
  Kein Standardpfad. Fuer das GUI gibt es ihn zusaetzlich als Eintrag
  `/SwitchableOutput/hwtrip` ("HW-Schwelle (max. Kanal + 1 A)") in der Kanalliste der
  Geraeteeinstellungen, mit `Settings/FuseRating` in ganzen A. Ohne `/State` und mit
  `ValidTypes` 0 erscheint er nicht in der Schalteransicht und hat keine Typauswahl.

Lehnt der Knoten ab, zeigt das GUI wieder seinen Wert. Ein/Aus-Kanaele werden nur
mit State geschaltet (der Knoten gibt dann 100 % aus); Dimming wird abgelehnt.
Kurve und Ausloesestroeme haben in der Standard-GUI noch keine eigene Seite.

Kanalnamen (Treiber 1.11, Firmware mit Op 8/9): der Knoten speichert sie (je
bis 10 Byte UTF-8, Umlaute zaehlen 2 Byte). `Settings/CustomName` zeigt den Namen
des Knotens (alle 30 s nachgefragt), Aenderungen im GUI gehen in den Knoten;
zu lange Namen lehnt der Treiber ab. Hat der Knoten noch keinen Namen, schreibt
der Treiber einmal den bisher nur am GX gespeicherten hinein, wenn er passt.
Bei aelterer Firmware bleibt der Name wie bisher nur am GX.

Startverhalten (Treiber 1.12): Standardpfad `/SwitchableOutput/<cid>/Settings/StartupState`,
gui-v2 zeigt ihn auf jeder Kanalseite als "Startup switch state". -1 "Restore from
memory" = letzter Wert, 0 "Off" = alle Kanaele bleiben aus; "On" lehnt der Treiber ab.
Der Knoten kennt nur einen Wert fuer alle Kanaele: Aendern auf einer Kanalseite
aendert alle. Der HW-Schwellen-Eintrag hat `Settings/Adjustable` 0 (nur Anzeige).

Ausgeloeste Kanaele (Treiber 1.13): meldet der Knoten in 127501 einen Fehler (2),
steht `/SwitchableOutput/<cid>/Status` auf 0x02 "Tripped" (gui-v2: rot). Einmal
einschalten loescht den Fehler im Knoten (Kanal bleibt aus), das zweite Einschalten
schaltet ein.
