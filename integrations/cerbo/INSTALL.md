# Saubere Installation auf dem Cerbo

Kurzfassung für den Neuanfang: erst alles Alte weg, dann frisch aufsetzen.
Ersetze `<gx-ip>` durch die IP des GX-Geräts. Die CAN-Schnittstelle ist im Beispiel `can8`.
`dbus-n2k-dimmer` ist eine Kopie des Ordners `integrations/cerbo`.

---

## 1. Altes restlos entfernen

`uninstall.sh` liegt bei einer älteren Installation noch nicht auf dem GX —
also erst hochladen. Auf deinem PC:

```powershell
cd <pfad>\dbus-n2k-dimmer
scp uninstall.sh root@<gx-ip>:/data/dbus-n2k-dimmer/
```

Dann auf dem GX:

```sh
ssh root@<gx-ip>
sh /data/dbus-n2k-dimmer/uninstall.sh
rm -rf /data/dbus-n2k-dimmer
```

Ist das Verzeichnis auf dem GX gar nicht mehr da, überspring den Upload und
lade `uninstall.sh` stattdessen nach `/tmp`:

```powershell
scp uninstall.sh root@<gx-ip>:/tmp/
```
```sh
sh /tmp/uninstall.sh
```

Es arbeitet mit festen Pfaden und funktioniert von überall aus.

Das Skript hält den Dienst an, entfernt beide Symlinks, den Eintrag aus
`/data/rc.local`, die Logdateien **und die Einträge in localsettings**.

Der letzte Punkt ist der, den man leicht übersieht: DeviceInstance,
Kanaltypen, Kanalnamen und der Energiezähler liegen unter
`/Settings/Devices/n2kdimmer_…` und überleben sonst jede Neuinstallation —
inklusive der `dcload:51`, die vom Versuch mit der klassischen Oberfläche
übrig geblieben ist.

Zum Kontrollieren, dass wirklich nichts mehr da ist:

```sh
dbus -y | grep -i n2k          # muss leer bleiben
ls /opt/victronenergy/service/ | grep n2k
```

Dann die SSH-Sitzung beenden.

---

## 2. Neu hochladen

Auf deinem PC:

```powershell
cd <pfad>
scp -r dbus-n2k-dimmer root@<gx-ip>:/data/
```

---

## 3. Installieren

```sh
ssh root@<gx-ip> "sh /data/dbus-n2k-dimmer/install.sh"
```

Das Skript prüft vorher, ob `dbus`, `gi` und `velib_python` vorhanden sind,
listet die CAN-Schnittstellen auf und meldet, ob `can8` existiert und UP ist.
Danach legt es beide Symlinks an — `/service/…` startet den Dienst sofort,
`/opt/victronenergy/service/…` nach jedem Neustart — und trägt sich in
`/data/rc.local` ein, damit ein Firmware-Update ihn nicht abhängt.

---

## 4. Nachsehen, ob es läuft

```sh
ssh root@<gx-ip>
tail -20 /var/log/dbus-n2k-dimmer/current
```

Erwartete Reihenfolge im Log:

```
dbus-n2k-dimmer 1.3 laeuft auf can8
Adresse 200 beansprucht (NAME 0x…)
Adresse 14 gefunden, sammle 8 s lang die Kanaele ein
Dienst com.victronenergy.switch.n2k_can8_… angelegt, DeviceInstance 50
Adresse 14: Kanal 0 angelegt (Dimmer)
Adresse 14: Kanal 1 angelegt (Dimmer)
Adresse 14: Kanal 2 angelegt (Dimmer)
Adresse 14: 3 Kanaele veroeffentlicht (0, 1, 2)
registered ourselves on D-Bus as com.victronenergy.switch.n2k_can8_…
```

Wichtig ist die Reihenfolge am Ende: **alle drei Kanäle vor** dem
`registered ourselves`. Steht das `registered` mittendrin, siehst du im GUI
nur einen Kanal.

Gegenprobe auf dem D-Bus:

```sh
dbus -y | grep switch
dbus -y com.victronenergy.switch.n2k_can8_<NAME> /SwitchableOutput/0/Dimming GetValue
```

Im GUI: **Switch-Panel** der neuen Oberfläche. Drei Regler unter der Karte
„Beleuchtung", jeder mit Stromanzeige.

---

## 5. Wenn nichts kommt

Der Vordergrundlauf zeigt den Grund — daemontools verschluckt Startfehler
sonst in einer Neustartschleife:

```sh
svc -d /service/dbus-n2k-dimmer
python3 /data/dbus-n2k-dimmer/dbus_n2k_dimmer.py --channel can8 -d
```

Das `svc -d` vorher ist wichtig, sonst laufen zwei Instanzen und beide machen
einen Address Claim gegeneinander. Zum Wiedereinschalten:

```sh
svc -u /service/dbus-n2k-dimmer
```

---

## Nach einem Venus-OS-Update

`/data` bleibt, `/opt` wird ersetzt. `install.sh` trägt deshalb einen
markierten Block in `/data/rc.local` ein, der beide Symlinks bei jedem Start
neu setzt — der Dienst kommt von allein wieder hoch.

Einmal kontrollieren schadet trotzdem nicht:

```sh
svstat /service/dbus-n2k-dimmer
tail -20 /var/log/dbus-n2k-dimmer/current
```

Falls doch nicht: `sh /data/dbus-n2k-dimmer/install.sh` genügt, ohne vorher zu
deinstallieren. Einstellungen und Kanalnamen bleiben dabei erhalten, die
stecken in localsettings.

---

## Befehle zum Nachschlagen

| Zweck | Befehl |
|---|---|
| Status | `svstat /service/dbus-n2k-dimmer` |
| Log mitlesen | `tail -F /var/log/dbus-n2k-dimmer/current` |
| Neu starten | `svc -t /service/dbus-n2k-dimmer` |
| Anhalten | `svc -d /service/dbus-n2k-dimmer` |
| Wieder starten | `svc -u /service/dbus-n2k-dimmer` |
| Einstellungen | `/data/dbus-n2k-dimmer/config` |
| Deinstallieren | `sh /data/dbus-n2k-dimmer/uninstall.sh` |
