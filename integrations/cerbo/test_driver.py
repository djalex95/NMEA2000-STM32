#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Treibertest ohne Venus OS, ohne D-Bus und ohne CAN-Hardware.

D-Bus, GLib und der CAN-Socket werden durch Attrappen ersetzt. Damit
laesst sich der ganze Weg pruefen, auf den es ankommt:

    CAN-Frame rein  ->  D-Bus-Pfade stimmen
    D-Bus-Schreibzugriff  ->  richtiges CAN-Frame raus

    python3 test_driver.py
"""

import struct
import time
import sys
import types

fails = 0
checks = 0


def check(cond, what):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("  FAIL %s" % what)


def eq(a, b, what):
    global fails, checks
    checks += 1
    if a != b:
        fails += 1
        print("  FAIL %s: %r != %r" % (what, a, b))


def section(s):
    print("\n== %s ==" % s)


# ==========================================================================
# Attrappen
# ==========================================================================
class FakeBus(object):
    """Verbindung mit Objektpfaden - wie der echte D-Bus.

    Entscheidend: ein Objektpfad darf pro Verbindung nur EINMAL vergeben
    sein, und SystemBus() ist ein Singleton. Ohne diese Nachbildung
    faellt nicht auf, dass sich zwei Dienste eine Verbindung teilen -
    und genau daran scheitert auf dem Geraet jeder Dienst ausser dem
    ersten.
    """

    shared = None

    def __init__(self, tag="privat"):
        self.tag = tag
        self.paths = set()
        self.closed = False

    def export(self, path):
        if path in self.paths:
            raise KeyError("Can't register the object-path handler for %r: "
                           "there is already a handler" % path)
        self.paths.add(path)

    def close(self):
        self.closed = True


def _shared_bus():
    if FakeBus.shared is None:
        FakeBus.shared = FakeBus("geteilt")
    return FakeBus.shared


class FakeService(dict):
    registered = []

    def __init__(self, name, bus=None, register=None):
        dict.__init__(self)
        # Wie VeDbusService: exportiert bedingungslos den Pfad "/".
        if bus is not None:
            bus.export("/")
        self.bus = bus
        self.name = name
        self.writeable = set()
        self.callbacks = {}
        self.is_registered = False

    def __missing__(self, path):
        # Ein fehlender Pfad soll als Wertfehler GEMELDET werden, nicht
        # den ganzen Lauf mit einem KeyError abbrechen - sonst verdeckt
        # der erste fehlende Dienst alle folgenden Pruefungen.
        return None

    def add_path(self, path, value, description="", writeable=False,
                 onchangecallback=None, gettextcallback=None,
                 valuetype=None, itemtype=None):
        self[path] = value
        if writeable:
            self.writeable.add(path)
        if onchangecallback:
            self.callbacks[path] = onchangecallback

    def __del__(self):
        # Wie VeDbusService.__del__: nimmt die Objektpfade von der
        # Verbindung. Ohne das wuerde die Attrappe ein Wiederanlegen auf
        # derselben Verbindung faelschlich scheitern lassen.
        if getattr(self, "_dead", False):
            return
        self._dead = True
        if getattr(self, "bus", None) is not None:
            self.bus.paths.discard("/")

    def register(self):
        self.is_registered = True
        # Genau das ist der Punkt, an dem die Oberflaeche die Kanalliste
        # liest. Was danach dazukommt, sieht sie nicht mehr.
        self.channel_paths_at_register = {
            k.split("/")[2] for k in self if k.startswith("/SwitchableOutput/")}
        FakeService.registered.append(self)

    def gui_write(self, path, value):
        """Simuliert, was velib_python bei einem SetValue macht."""
        if path not in self.writeable:
            return 1                              # NOT OK
        cb = self.callbacks.get(path)
        if cb is None or cb(path, value):
            self[path] = value                    # die Bibliothek setzt selbst
            return 0
        return 2                                  # abgelehnt


class FakeSettingsDevice(dict):
    def __init__(self, bus, supported, cb, timeout=0):
        dict.__init__(self)
        for k, v in supported.items():
            self[k] = v[1]


class FakeSocket(object):
    AF_CAN = 29
    SOCK_RAW = 3
    CAN_RAW = 1

    def __init__(self, *a, **kw):
        self.sent = []
        self.rx = []

    def bind(self, addr):
        pass

    def setblocking(self, flag):
        pass

    def fileno(self):
        return 0

    def send(self, frame):
        self.sent.append(frame)
        return len(frame)

    def recv(self, n):
        if not self.rx:
            raise BlockingIOError()
        return self.rx.pop(0)


def install_fakes():
    dbus_mod = types.ModuleType("dbus")
    dbus_mod.SystemBus = _shared_bus
    dbus_mod.SessionBus = _shared_bus

    bus_mod = types.ModuleType("dbus.bus")

    class BusConnection(object):
        TYPE_SYSTEM = 0
        TYPE_SESSION = 1

        def __new__(cls, bustype=0):
            return FakeBus("privat")

    bus_mod.BusConnection = BusConnection
    dbus_mod.bus = bus_mod
    sys.modules["dbus.bus"] = bus_mod
    glib_mod = types.ModuleType("dbus.mainloop.glib")
    glib_mod.DBusGMainLoop = lambda **kw: None
    mainloop_mod = types.ModuleType("dbus.mainloop")
    mainloop_mod.glib = glib_mod
    dbus_mod.mainloop = mainloop_mod
    sys.modules["dbus"] = dbus_mod
    sys.modules["dbus.mainloop"] = mainloop_mod
    sys.modules["dbus.mainloop.glib"] = glib_mod

    glib = types.ModuleType("gi.repository")
    g = types.SimpleNamespace(
        PRIORITY_DEFAULT=0, IO_IN=1,
        io_add_watch=lambda *a, **kw: 1,
        timeout_add=lambda *a, **kw: 1,
        timeout_add_seconds=lambda *a, **kw: 1,
        MainLoop=lambda: types.SimpleNamespace(run=lambda: None))
    glib.GLib = g
    gi = types.ModuleType("gi")
    gi.repository = glib
    sys.modules["gi"] = gi
    sys.modules["gi.repository"] = glib

    ved = types.ModuleType("vedbus")
    ved.VeDbusService = FakeService
    sys.modules["vedbus"] = ved

    sd = types.ModuleType("settingsdevice")
    sd.SettingsDevice = FakeSettingsDevice
    sys.modules["settingsdevice"] = sd


install_fakes()

import n2k_can as n2k                                  # noqa: E402
import dbus_n2k_dimmer as drv                          # noqa: E402


# ==========================================================================
# Helfer
# ==========================================================================
def make_frame(pgn, prio, src, dst, data):
    cid = n2k.encode_id(pgn, prio, src, dst) | n2k.CAN_EFF_FLAG
    return struct.pack(n2k.CAN_FRAME_FMT, cid, len(data),
                       bytes(data).ljust(8, b"\x00"))


def sent_messages(sock):
    """Rohe TX-Frames -> (pgn, prio, src, dst, payload je Frame)."""
    out = []
    for f in sock.sent:
        cid, dlc, data = struct.unpack(n2k.CAN_FRAME_FMT, f)
        pgn, pri, src, dst = n2k.decode_id(cid & n2k.CAN_EFF_MASK)
        out.append((pgn, pri, src, dst, data[:dlc]))
    return out


def build_driver(**over):
    FakeService.registered = []
    FakeBus.shared = None
    n2k.socket = types.SimpleNamespace(        # socket.socket(...) -> FakeSocket
        socket=lambda *a, **kw: FakeSocket(), AF_CAN=29, SOCK_RAW=3)
    args = types.SimpleNamespace(
        channel="can0", address=200, base_instance=50,
        group="Beleuchtung", only=None, write_name=True,
        service_class="switch", system_bus=True, debug=False)
    for k, v in over.items():
        setattr(args, k, v)
    d = drv.Driver(args)
    d.iface._claimed = True                    # Claim-Wartezeit ueberspringen
    d.iface.sock.sent = []
    return d


def feed(d, pgn, src, data, prio=3, dst=255):
    d.iface.sock.rx.append(make_frame(pgn, prio, src, dst, data))
    d.iface.read_ready()


def finish(d):
    """Sammelfenster ueberspringen und den Tick einmal laufen lassen."""
    for node in d.nodes.values():
        node.discovered_at = 0.0
    d._tick()


NODE_NAME = n2k.N2kInterface._build_name(859414, 2042)
CLAIM = NODE_NAME.to_bytes(8, "little")


# ==========================================================================
section("Address Claim des Treibers")

d = build_driver()
check(d.iface.name != NODE_NAME, "eigener NAME unterscheidet sich vom Knoten")
eq(d.iface.address, 200, "Wunschadresse uebernommen")

# Ein fremder Knoten mit KLEINEREM NAME beansprucht unsere Adresse.
smaller = (NODE_NAME & ~0x1FFFFF) | 0x000001
if smaller >= d.iface.name:
    smaller = d.iface.name - 1
d.iface._claimed = False
d.iface._on_claim(200, smaller.to_bytes(8, "little"))
check(d.iface.address != 200, "bei kleinerem NAME weichen wir aus")
check(not d.iface.claimed, "und beanspruchen neu")

# Ein fremder Knoten mit GROESSEREM NAME muss weichen, nicht wir.
d = build_driver()
addr = d.iface.address
bigger = d.iface.name + 1
d.iface._on_claim(addr, bigger.to_bytes(8, "little"))
eq(d.iface.address, addr, "bei groesserem NAME bleiben wir")

# ==========================================================================
section("Knoten wird erkannt")

d = build_driver()

# 127500, bevor wir den NAME kennen: der Treiber muss erst fragen.
feed(d, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0xFF, 0, 2, 0, 0, 20, 0, 0]))
eq(len(FakeService.registered), 0, "ohne NAME noch kein Dienst")
msgs = sent_messages(d.iface.sock)
reqs = [m for m in msgs if m[0] == n2k.PGN_ISO_REQUEST]
check(len(reqs) >= 1, "ISO-Request auf 60928 geschickt")
eq(reqs[0][4][:3], n2k.PGN_ISO_ADDRESS_CLAIM.to_bytes(4, "little")[:3],
   "und zwar auf 60928")
eq(reqs[0][3], 14, "gezielt an den unbekannten Knoten")

# Jetzt der Claim. Danach meldet der Knoten reihum seine drei Kanaele.
feed(d, n2k.PGN_ISO_ADDRESS_CLAIM, 14, CLAIM, prio=6)
d.iface.sock.sent = []
feed(d, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0xFF, 0, 2, 0, 0, 20, 0, 0]))
eq(len(FakeService.registered), 0,
   "waehrend des Sammelfensters noch kein Dienst")
feed(d, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0xFF, 1, 2, 0, 0, 50, 0, 0]))
feed(d, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0xFF, 2, 0, 0, 0, 80, 0, 0]))

finish(d)
eq(len(FakeService.registered), 1, "ein Dienst angelegt")
svc = FakeService.registered[0]
check(svc.is_registered, "und registriert")
check(svc.name.startswith("com.victronenergy.switch."), "richtiger Dienstname")
check("%016X" % NODE_NAME in svc.name, "NAME steckt im Dienstnamen")

# Der Dienst darf erst auf den Bus, wenn /DeviceInstance steht.
check("/DeviceInstance" in svc, "/DeviceInstance vorhanden")
eq(svc["/ProductId"], 0xC069, "ProductId")
eq(svc["/State"], 0x100, "/State = Connected (0x100, nicht 0)")
eq(svc["/Connected"], 1, "/Connected")
check("/Mgmt/ProcessName" in svc, "/Mgmt/ProcessName")
check("/Mgmt/ProcessVersion" in svc, "/Mgmt/ProcessVersion")
check("/Mgmt/Connection" in svc, "/Mgmt/Connection")
check("/CustomName" in svc.writeable, "/CustomName ist schreibbar")

# Nach dem Anlegen fragt der Treiber Produkt- und Konfigdaten nach.
msgs = [m for m in sent_messages(d.iface.sock) if m[0] == n2k.PGN_ISO_REQUEST]
want = {n2k.PGN_PRODUCT_INFORMATION, n2k.PGN_CONFIGURATION_INFO}
got = {int.from_bytes(m[4][:3], "little") for m in msgs}
check(want <= got, "126996 und 126998 nachgefragt")

# ==========================================================================
section("Kanal-Pfade")

p = "/SwitchableOutput/0/"
eq(svc[p + "Settings/Type"], 2, "Type 2 = dimmable (pwm)")
eq(svc[p + "Settings/ValidTypes"], 6,
   "ValidTypes = Ein/Aus (1<<1) und Dimmer (1<<2)")
eq(svc[p + "State"], 1, "State aus dem 127500-Report")
eq(svc[p + "Dimming"], 20, "Dimming aus dem 127500-Report")
eq(svc[p + "Status"], 0x09, "Status 0x09 = On")
eq(svc[p + "Settings/Group"], "Beleuchtung", "Gruppenname")
check(p + "Name" in svc, "Name vorhanden")
check(p + "Name" not in svc.writeable, "Name ist nicht schreibbar")
check(p + "Settings/ValidTypes" not in svc.writeable,
      "ValidTypes ist nicht schreibbar")
for w in ("State", "Dimming", "Settings/CustomName", "Settings/Group",
          "Settings/Type", "Settings/ShowUIControl"):
    check(p + w in svc.writeable, "%s ist schreibbar" % w)
check(p + "Status" not in svc.writeable, "Status ist nicht schreibbar")

# Alle drei Kanaele stehen VOR dem register() - sonst zeigt das GUI nur
# den einen, der zufaellig als erster gemeldet hat.
eq(svc["/SwitchableOutput/1/Dimming"], 50, "Kanal 1 dabei")
eq(svc["/SwitchableOutput/2/State"], 0, "Kanal 2 ist aus")
eq(svc["/SwitchableOutput/2/Status"], 0x00, "Status 0x00 = Off")
eq(svc["/SwitchableOutput/2/Dimming"], 80, "Sollwert bleibt trotz aus sichtbar")
eq(len(svc.channel_paths_at_register), 3,
   "alle drei Kanaele waren beim Registrieren da")

# ==========================================================================
section("Schreibzugriff aus dem GUI")

d.iface.sock.sent = []
eq(svc.gui_write("/SwitchableOutput/1/Dimming", 75), 0, "Dimming angenommen")
msgs = sent_messages(d.iface.sock)
# 12 Byte Nutzlast passen nicht in ein Frame -> Fast Packet, zwei Frames.
eq(len(msgs), 2, "als Fast Packet in zwei Frames")
pgn, pri, src, dst, data = msgs[0]
eq(pgn, n2k.PGN_GROUP_FUNCTION, "126208 gesendet")
eq(pri, 3, "Prioritaet 3")
eq(dst, 14, "an die Adresse des Knotens")
eq(src, d.iface.address, "mit unserer beanspruchten Adresse")
eq(data[1], 12, "Gesamtlaenge im ersten Frame")

fp = n2k.FastPacket()
payload = None
for m in msgs:
    payload = fp.feed(n2k.PGN_GROUP_FUNCTION, src, m[4]) or payload
eq(payload[0], 0x01, "Function Code 1 = Command")
eq(int.from_bytes(payload[1:4], "little"), 127500, "Ziel-PGN 127500")
eq(payload[5], 3, "drei Parameter")
eq(payload[6:8], bytes([2, 1]), "Connection ID = Kanal 1")
eq(payload[8:10], bytes([3, 2]), "State = HIGH, der Regler schaltet mit ein")
eq(payload[10:12], bytes([6, 75]), "Duty = 75 %")

# Ein Zug auf 0 darf NICHT einschalten.
d.iface.sock.sent = []
svc.gui_write("/SwitchableOutput/1/Dimming", 0)
fp = n2k.FastPacket()
payload = None
for m in sent_messages(d.iface.sock):
    payload = fp.feed(n2k.PGN_GROUP_FUNCTION, m[2], m[4]) or payload
eq(payload[5], 2, "auf 0 nur Connection ID und Duty")
eq(payload[8:10], bytes([6, 0]), "Duty = 0")

# Aus- und Einschalten
d.iface.sock.sent = []
svc.gui_write("/SwitchableOutput/0/State", 0)
fp = n2k.FastPacket()
payload = None
for m in sent_messages(d.iface.sock):
    payload = fp.feed(n2k.PGN_GROUP_FUNCTION, m[2], m[4]) or payload
eq(payload[8:10], bytes([3, 0]), "State = 0 = aus")

# ==========================================================================
section("Der Knoten hat das letzte Wort")

# Wir befehlen 75 %, der Knoten meldet 30 % - das GUI muss 30 zeigen.
svc.gui_write("/SwitchableOutput/1/Dimming", 75)
feed(d, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0xFF, 1, 2, 0, 0, 30, 0, 0]))
eq(svc["/SwitchableOutput/1/Dimming"], 30,
   "die Meldung des Knotens gewinnt gegen den Befehl")

# Der Knoten lehnt ab (z. B. Ausgaenge gesperrt) und meldet unveraendert
# "aus": das GUI darf nicht auf "ein" stehen bleiben, obwohl sich am
# gemeldeten Zustand nichts geaendert hat (am Cerbo gesehen 14.12.2026).
feed(d, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0xFF, 1, 0, 0, 0, 30, 0, 0]))
svc.gui_write("/SwitchableOutput/1/State", 1)
svc.gui_write("/SwitchableOutput/1/Dimming", 80)
feed(d, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0xFF, 1, 0, 0, 0, 30, 0, 0]))
eq(svc["/SwitchableOutput/1/State"], 0, "abgelehntes Einschalten springt zurueck")
eq(svc["/SwitchableOutput/1/Dimming"], 30, "abgelehnte Helligkeit springt zurueck")

# Ohne eigene Busadresse wird gar nicht erst gesendet.
d.iface._claimed = False
d.iface.sock.sent = []
eq(svc.gui_write("/SwitchableOutput/1/Dimming", 60), 2,
   "ohne Adresse wird der Schreibzugriff abgelehnt")
eq(len(d.iface.sock.sent), 0, "und nichts gesendet")
d.iface._claimed = True

# ==========================================================================
section("Umschalten Dimmer <-> Ein/Aus")

d5 = build_driver()
feed(d5, n2k.PGN_ISO_ADDRESS_CLAIM, 14, CLAIM, prio=6)
feed(d5, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0xFF, 0, 2, 0, 0, 35, 0, 0]))
finish(d5)
s5 = FakeService.registered[-1]
q = "/SwitchableOutput/0/"

eq(s5[q + "Settings/Type"], 2, "Start als Dimmer")
eq(s5[q + "Dimming"], 35, "mit 35 %")

# Auf Ein/Aus umschalten: der Kanal ist an, also volle Helligkeit.
d5.iface.sock.sent = []
eq(s5.gui_write(q + "Settings/Type", 1), 0, "Ein/Aus ist erlaubt")
eq(s5[q + "Settings/Type"], 1, "Typ uebernommen")
fp = n2k.FastPacket(); payload = None
for m in sent_messages(d5.iface.sock):
    payload = fp.feed(n2k.PGN_GROUP_FUNCTION, m[2], m[4]) or payload
eq(payload[8:10], bytes([6, 100]), "beim Wechsel wird auf 100 % gestellt")

# Ein Schaltbefehl im Ein/Aus-Betrieb setzt State UND volle Helligkeit.
feed(d5, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0xFF, 0, 0, 0, 0, 100, 0, 0]))
d5.iface.sock.sent = []
s5.gui_write(q + "State", 1)
fp = n2k.FastPacket(); payload = None
for m in sent_messages(d5.iface.sock):
    payload = fp.feed(n2k.PGN_GROUP_FUNCTION, m[2], m[4]) or payload
eq(payload[5], 3, "drei Parameter")
eq(payload[8:10], bytes([3, 2]), "State = ein")
eq(payload[10:12], bytes([6, 100]), "und volle Helligkeit")

# Zurueck auf Dimmer: der alte Wert kommt wieder.
feed(d5, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0xFF, 0, 2, 0, 0, 100, 0, 0]))
d5.iface.sock.sent = []
eq(s5.gui_write(q + "Settings/Type", 2), 0, "zurueck auf Dimmer")
fp = n2k.FastPacket(); payload = None
for m in sent_messages(d5.iface.sock):
    payload = fp.feed(n2k.PGN_GROUP_FUNCTION, m[2], m[4]) or payload
eq(payload[8:10], bytes([6, 35]), "der Dimmwert von vorher ist wieder da")

# Unsinnige Typen bleiben draussen.
eq(s5.gui_write(q + "Settings/Type", 11), 2, "RGB wird abgelehnt")
eq(s5[q + "Settings/Type"], 2, "Typ unveraendert")

# Der Typ landet in den GX-Einstellungen, nicht in einer eigenen Datei.
node5 = list(d5.nodes.values())[0]
eq(node5._settings["type_0"], 2, "Typ gespeichert")
s5.gui_write(q + "Settings/CustomName", "Salon")
eq(node5._settings["name_0"], "Salon", "Kanalname gespeichert")
s5.gui_write(q + "Settings/Group", "Achtern")
eq(node5._settings["group_0"], "Achtern", "Gruppe gespeichert")

# ==========================================================================
section("Strom und Spannung")

d6 = build_driver()
feed(d6, n2k.PGN_ISO_ADDRESS_CLAIM, 14, CLAIM, prio=6)
feed(d6, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0xFF, 0, 2, 0, 0, 50, 0, 0]))
finish(d6)
s6 = FakeService.registered[-1]
check(s6["/SwitchableOutput/0/Current"] is None, "ohne Messwert bleibt es leer")

hdr = (n2k.OWN_MANUFACTURER_CODE & 0x7FF) | (3 << 11) | (4 << 13)
meas = bytes([hdr & 0xFF, hdr >> 8, 0,
              0xE0, 0x2E,          # 12000 mA
              0xE9, 0x04,          # 1257 * 10 mV
              0xFF])
feed(d6, n2k.PGN_LOAD_MEASUREMENT, 14, meas, prio=6)
eq(s6["/SwitchableOutput/0/Current"], 12.0, "Strom in Ampere")
eq(s6["/SwitchableOutput/0/Voltage"], 12.57, "Spannung in Volt")

# Nicht verfuegbar bleibt nicht verfuegbar.
na = bytes([hdr & 0xFF, hdr >> 8, 0, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF])
feed(d6, n2k.PGN_LOAD_MEASUREMENT, 14, na, prio=6)
eq(s6["/SwitchableOutput/0/Current"], 12.0,
   "0xFFFF ueberschreibt den letzten Wert nicht")

# Ein fremder Hersteller im selben PGN-Bereich geht uns nichts an.
foreign = bytes([0x9C, 0x80, 0, 0x10, 0x27, 0x00, 0x00, 0xFF])
feed(d6, n2k.PGN_LOAD_MEASUREMENT, 99, foreign, prio=6)
eq(s6["/SwitchableOutput/0/Current"], 12.0, "fremdes 65280 wird ignoriert")
check(n2k.decode_load_measurement(foreign) is None,
      "fremder Manufacturer Code -> None")

# ==========================================================================
section("Produkt- und Konfigdaten")

pi = struct.pack("<HH", 2101, 1234)
for txt in ("LED Dimmer 4CH", "0.1.0", "F767ZI Testnode", "0000000001"):
    pi += txt.encode("ascii").ljust(32, b"\xff")
for f in n2k.fastpacket_frames(pi, 0):
    feed(d, n2k.PGN_PRODUCT_INFORMATION, 14, f, prio=6)
eq(svc["/ProductName"], "LED Dimmer 4CH", "ProductName aus 126996")
eq(svc["/FirmwareVersion"], "0.1.0", "FirmwareVersion aus 126996")
eq(svc["/Serial"], "0000000001", "Serial aus 126996")

cfg = bytes([11, 1]) + b"NAME TEST" + bytes([2, 1]) + bytes([2, 1])
for f in n2k.fastpacket_frames(cfg, 1):
    feed(d, n2k.PGN_CONFIGURATION_INFO, 14, f, prio=6)
eq(svc["/CustomName"], "NAME TEST", "CustomName aus 126998")

# Der Knoten fuehrt den Namen (gilt auch fuer BLE): eine Aenderung am
# Knoten, z. B. per App, kommt ins GUI.
cfg2 = bytes([11, 1]) + b"Salon BLE" + bytes([2, 1]) + bytes([2, 1])
for f in n2k.fastpacket_frames(cfg2, 2):
    feed(d, n2k.PGN_CONFIGURATION_INFO, 14, f, prio=6)
eq(svc["/CustomName"], "Salon BLE", "Name vom Knoten kommt ins GUI")

# Ein leerer Name im Knoten loescht den GUI-Namen nicht.
cfg3 = bytes([2, 1]) + bytes([2, 1]) + bytes([2, 1])
for f in n2k.fastpacket_frames(cfg3, 3):
    feed(d, n2k.PGN_CONFIGURATION_INFO, 14, f, prio=6)
eq(svc["/CustomName"], "Salon BLE", "leerer Knotenname aendert nichts")

# Im GUI geaendert: geht per 126208 in den Knoten (Standard), und bald
# danach wird 126998 nachgefragt.
node = list(d.nodes.values())[0]
d.iface.sock.sent = []
svc.gui_write("/CustomName", "Kombuese")
fp = n2k.FastPacket()
cmd = None
for m in sent_messages(d.iface.sock):
    if m[0] == n2k.PGN_GROUP_FUNCTION and m[3] == 14:
        cmd = fp.feed(n2k.PGN_GROUP_FUNCTION, m[2], m[4]) or cmd
check(cmd is not None and cmd[0] == 1 and
      int.from_bytes(cmd[1:4], "little") == n2k.PGN_CONFIGURATION_INFO and
      cmd.endswith(b"Kombuese"), "Name per 126208 an den Knoten")
d.iface.sock.sent = []
node.private_tick(time.monotonic() + 1.5)
reqs = [m for m in sent_messages(d.iface.sock) if m[0] == n2k.PGN_ISO_REQUEST
        and m[3] == 14 and int.from_bytes(m[4][:3], "little") == n2k.PGN_CONFIGURATION_INFO]
eq(len(reqs), 1, "126998 kurz nach dem Schreiben nachgefragt")
# Der Knoten lehnt ab und meldet weiter seinen Namen: GUI springt zurueck.
for f in n2k.fastpacket_frames(cfg2, 4):
    feed(d, n2k.PGN_CONFIGURATION_INFO, 14, f, prio=6)
eq(svc["/CustomName"], "Salon BLE", "abgelehnter Name springt zurueck")
d.iface.sock.sent = []
node.private_tick(time.monotonic() + 3.0)
eq(len([m for m in sent_messages(d.iface.sock) if m[0] == n2k.PGN_ISO_REQUEST
        and int.from_bytes(m[4][:3], "little") == n2k.PGN_CONFIGURATION_INFO]), 0,
   "danach erst wieder nach 30 s")
node.private_tick(time.monotonic() + 32.0)
check(any(m[0] == n2k.PGN_ISO_REQUEST and int.from_bytes(m[4][:3], "little")
          == n2k.PGN_CONFIGURATION_INFO for m in sent_messages(d.iface.sock)),
      "126998 alle 30 s nachgefragt")

# ==========================================================================
section("Adresswechsel des Knotens")

feed(d, n2k.PGN_ISO_ADDRESS_CLAIM, 33, CLAIM, prio=6)
feed(d, n2k.PGN_LOAD_CONTROLLER, 33, bytes([0xFF, 0, 2, 0, 0, 44, 0, 0]))
eq(len(FakeService.registered), 1, "kein zweiter Dienst entstanden")
eq(svc["/SwitchableOutput/0/Dimming"], 44, "Report der neuen Adresse zaehlt")
d.iface.sock.sent = []
svc.gui_write("/SwitchableOutput/0/Dimming", 10)
eq(sent_messages(d.iface.sock)[0][3], 33, "Befehl geht an die neue Adresse")

# ==========================================================================
section("Filter --only")

d2 = build_driver(only=[14])
feed(d2, n2k.PGN_ISO_ADDRESS_CLAIM, 99,
     (NODE_NAME + 7).to_bytes(8, "little"), prio=6)
feed(d2, n2k.PGN_LOAD_CONTROLLER, 99, bytes([0xFF, 0, 2, 0, 0, 20, 0, 0]))
eq(len(FakeService.registered), 0, "Adresse 99 wird ignoriert")
feed(d2, n2k.PGN_ISO_ADDRESS_CLAIM, 14, CLAIM, prio=6)
feed(d2, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0xFF, 0, 2, 0, 0, 20, 0, 0]))
finish(d2)
eq(len(FakeService.registered), 1, "Adresse 14 wird bedient")

# ==========================================================================
section("Spaeter Kanal loest einen Neuaufbau aus")

d4 = build_driver()
feed(d4, n2k.PGN_ISO_ADDRESS_CLAIM, 14, CLAIM, prio=6)
feed(d4, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0xFF, 0, 2, 0, 0, 20, 0, 0]))
finish(d4)
eq(len(FakeService.registered), 1, "erst ein Dienst mit einem Kanal")
eq(len(FakeService.registered[0].channel_paths_at_register), 1, "ein Kanal")

# Ein vierter Kanal meldet sich erst jetzt - der Dienst muss neu aufgebaut
# werden, sonst bliebe er im GUI unsichtbar.
feed(d4, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0xFF, 3, 2, 0, 0, 90, 0, 0]))
eq(len(FakeService.registered), 2, "Dienst neu aufgebaut")
new_svc = FakeService.registered[1]
eq(new_svc.channel_paths_at_register, {"0", "3"},
   "beide Kanaele beim erneuten Registrieren dabei")
eq(new_svc["/SwitchableOutput/0/Dimming"], 20, "alter Kanal behaelt seinen Wert")
eq(new_svc["/SwitchableOutput/3/Dimming"], 90, "neuer Kanal ist da")

# ==========================================================================
section("Dienstklassen fuer die klassische Oberflaeche")

hdr = (n2k.OWN_MANUFACTURER_CODE & 0x7FF) | (3 << 11) | (4 << 13)


def meas_frame(cid, ma, mv=1250):
    return bytes([hdr & 0xFF, hdr >> 8, cid,
                  ma & 0xFF, ma >> 8, mv & 0xFF, mv >> 8, 0xFF])


def bring_up_node(driver, channels=(0, 1)):
    feed(driver, n2k.PGN_ISO_ADDRESS_CLAIM, 14, CLAIM, prio=6)
    for cid in channels:
        feed(driver, n2k.PGN_LOAD_CONTROLLER, 14,
             bytes([0xFF, cid, 2, 0, 0, 50, 0, 0]))
    finish(driver)


# ---- Voreinstellung: nur switch ----
d7 = build_driver()
bring_up_node(d7)
eq(len(FakeService.registered), 1, "switch: genau ein Dienst")
check(FakeService.registered[0].name.startswith("com.victronenergy.switch."),
      "switch: richtige Klasse")
check("/Dc/0/Current" not in FakeService.registered[0],
      "switch: keine DC-Pfade")

# ---- dcload: ein Dienst, der beides traegt ----
d8 = build_driver(service_class="dcload")
bring_up_node(d8)
eq(len(FakeService.registered), 1, "dcload: genau ein Dienst")
s8 = FakeService.registered[0]
check(s8.name.startswith("com.victronenergy.dcload."), "dcload: richtige Klasse")
check("/Dc/0/Current" in s8, "dcload: DC-Pfade vorhanden")
check("/SwitchableOutput/0/Dimming" in s8,
      "dcload: SwitchableOutputs trotzdem dabei")
eq(s8["/Settings/MonitorMode"], 1, "MonitorMode 1 = Generic load")
node8 = list(d8.nodes.values())[0]
eq(node8._settings["instance"], "dcload:50", "ClassAndVrmInstance dcload")

# Kanalstroeme werden zur DC-Summe zusammengefasst.
feed(d8, n2k.PGN_LOAD_MEASUREMENT, 14, meas_frame(0, 1500), prio=6)
feed(d8, n2k.PGN_LOAD_MEASUREMENT, 14, meas_frame(1, 500), prio=6)
eq(s8["/Dc/0/Current"], 2.0, "1,5 A + 0,5 A = 2,0 A")
eq(s8["/Dc/0/Voltage"], 12.5, "Spannung uebernommen")
eq(round(s8["/Dc/0/Power"], 1), 25.0, "Leistung = U * I")

# Energiezaehler: 25 W ueber 4 s sind 25*4/3600000 kWh.
node8._t_energy = 0.0
node8.integrate_energy(4.0)
eq(round(node8.energy_kwh, 9), round(25.0 * 4.0 / 3600000.0, 9),
   "Energie ueber die tatsaechlich vergangene Zeit")

# Ein Aussetzer darf nicht als Riesenverbrauch durchgehen.
before = node8.energy_kwh
node8._t_energy = 0.0
node8.integrate_energy(3600.0)
eq(node8.energy_kwh, before, "Sprung ueber 5 s wird verworfen")

# Und ein Rueckwaertssprung erst recht nicht.
node8._t_energy = 100.0
node8.integrate_energy(50.0)
eq(node8.energy_kwh, before, "negativer Zeitsprung aendert nichts")

# ---- both: zwei Dienste ----
d9 = build_driver(service_class="both")
bring_up_node(d9)
eq(len(FakeService.registered), 2, "both: zwei Dienste")
names = sorted(x.name.split(".")[2] for x in FakeService.registered)
eq(names, ["dcload", "switch"], "both: switch und dcload")
# Nicht indizieren, ohne zu pruefen: fehlt einer der beiden Dienste,
# soll der Test das MELDEN und nicht mit einem IndexError abbrechen -
# sonst verdeckt der Absturz alle folgenden Pruefungen.
_sw = [x for x in FakeService.registered if ".switch." in x.name]
_dc = [x for x in FakeService.registered if ".dcload." in x.name]
check(_sw and _dc, "both: beide Dienste vorhanden")
sw = _sw[0] if _sw else FakeService("fehlt.switch.x")
dc = _dc[0] if _dc else FakeService("fehlt.dcload.x")
check("/SwitchableOutput/0/Dimming" in sw, "both: Kanaele am switch")
check("/SwitchableOutput/0/Dimming" not in dc, "both: keine Kanaele am dcload")
check("/Dc/0/Current" in dc, "both: DC-Pfade am dcload")
check("/Dc/0/Current" not in sw, "both: keine DC-Pfade am switch")
check(sw["/DeviceInstance"] != dc["/DeviceInstance"],
      "both: unterschiedliche DeviceInstance")

feed(d9, n2k.PGN_LOAD_MEASUREMENT, 14, meas_frame(0, 2000), prio=6)
eq(dc["/Dc/0/Current"], 2.0, "both: Strom landet am dcload")
eq(sw["/SwitchableOutput/0/Current"], 2.0, "both: und am Kanal des switch")

# ==========================================================================
section("Antwort auf ISO-Request")

d3 = build_driver()
req = n2k.PGN_ISO_ADDRESS_CLAIM.to_bytes(4, "little")[:3]
feed(d3, n2k.PGN_ISO_REQUEST, 225, req, prio=6, dst=255)
claims = [m for m in sent_messages(d3.iface.sock)
          if m[0] == n2k.PGN_ISO_ADDRESS_CLAIM]
eq(len(claims), 1, "auf den Request folgt unser Claim")
eq(int.from_bytes(claims[0][4][:8], "little"), d3.iface.name,
   "mit unserem NAME")

# ==========================================================================
section("Jeder Dienst braucht seine eigene D-Bus-Verbindung")

# VeDbusService exportiert den Pfad "/", SystemBus() ist ein Singleton,
# und ein Objektpfad ist pro Verbindung nur einmal zu haben. Teilen sich
# zwei Dienste eine Verbindung, kommt der zweite nie auf den Bus.

# Fall 1: --service-class both legt switch UND dcload an.
d = build_driver(service_class="both")
feed(d, n2k.PGN_ISO_ADDRESS_CLAIM, 14, CLAIM, prio=6)
feed(d, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0, 0, 2, 0, 0, 50, 0, 0]))
finish(d)

eq(len(FakeService.registered), 2, "both: switch und dcload angelegt")
klassen = sorted(svc.name.split(".")[2] for svc in FakeService.registered)
eq(klassen, ["dcload", "switch"], "beide Dienstklassen")
busse = [svc.bus for svc in FakeService.registered]
check(len(busse) == 2 and busse[0] is not busse[1],
      "auf ZWEI verschiedenen Verbindungen")
check(busse and all(b is not FakeBus.shared for b in busse),
      "keiner auf der geteilten Verbindung")
for b in busse:
    eq(sorted(b.paths), ["/"], "je Verbindung genau ein Wurzelobjekt")

# Fall 2: zwei Dimmerknoten am selben Bus - jeder bekommt einen Dienst.
NAME_2 = n2k.N2kInterface._build_name(123456, 2042)
d = build_driver()
feed(d, n2k.PGN_ISO_ADDRESS_CLAIM, 14, CLAIM, prio=6)
feed(d, n2k.PGN_ISO_ADDRESS_CLAIM, 21, NAME_2.to_bytes(8, "little"), prio=6)
feed(d, n2k.PGN_LOAD_CONTROLLER, 14, bytes([0, 0, 2, 0, 0, 50, 0, 0]))
feed(d, n2k.PGN_LOAD_CONTROLLER, 21, bytes([0, 0, 2, 0, 0, 30, 0, 0]))
finish(d)

eq(len(d.nodes), 2, "zwei Knoten erkannt")
eq(len(FakeService.registered), 2, "zwei Dienste angelegt")
check(all(svc.is_registered for svc in FakeService.registered),
      "und beide registriert")
eq(len({id(svc.bus) for svc in FakeService.registered}), 2,
   "auf zwei verschiedenen Verbindungen")

# Beim Abmelden muss die Verbindung mitgehen, sonst sammeln sich Sockets.
knoten = list(d.nodes.values())
bus_vorher = knoten[0].service.bus if knoten and knoten[0].service else None
if knoten:
    knoten[0].destroy()
check(bus_vorher is not None and bus_vorher.closed,
      "Verbindung wird beim Abmelden geschlossen")

# ==========================================================================
section("Hardware-Relais")
d = build_driver()
d.args.relay_channel = [(NODE_NAME, 0)]
feed(d, n2k.PGN_ISO_ADDRESS_CLAIM, 14, CLAIM, prio=6)
feed(d, n2k.PGN_LOAD_CONTROLLER, 14, bytes([255, 0, 0, 0, 0, 255, 0, 0]))
finish(d)
node = d.nodes[NODE_NAME]
svc = node.service
eq(svc["/SwitchableOutput/0/Settings/Type"], 1, "Relais ist Ein/Aus")
eq(svc["/SwitchableOutput/0/Settings/ValidTypes"], 2, "Relais bietet keinen Dimmer an")
d.iface.sock.sent = []
eq(svc.gui_write("/SwitchableOutput/0/State", 1), 0, "Relais einschalten")
fp = n2k.FastPacket()
payload = None
for m in sent_messages(d.iface.sock):
    if m[0] == n2k.PGN_GROUP_FUNCTION:
        payload = fp.feed(m[0], m[2], m[4]) or payload
check(payload is not None and payload[5] == 2, "Relaiskommando hat nur Kanal und State")
eq(svc.gui_write("/SwitchableOutput/0/Dimming", 50), 2, "Dimmwert fuer Relais abgelehnt")
eq(svc.gui_write("/SwitchableOutput/0/Settings/Type", 2), 2, "Relais kann kein PWM-Typ werden")
eq(drv.parse_relay_channel("C03C8C00FF400001:2"), (0xC03C8C00FF400001, 2), "NAME/Kanal Parser")

section("Firmware fault reset")
d = build_driver()
feed(d, n2k.PGN_ISO_ADDRESS_CLAIM, 14, CLAIM, prio=6)
feed(d, n2k.PGN_LOAD_CONTROLLER, 14, bytes([255, 0, 0, 0, 0, 50, 0, 0]))
finish(d)
node = d.nodes[NODE_NAME]
svc = node.service
path = "/SwitchableOutput/0/Settings/ResetFault"
eq(svc.gui_write(path, 1), 2, "Unknown device does not receive private reset")
node.product_name = "CAN LED Dimmer"
node.firmware = "0.2.0-dev"
d.iface.sock.sent = []
eq(svc.gui_write(path, 1), 0, "Reset accepted as pending")
eq(svc["/SwitchableOutput/0/ResetFaultResult"], None, "No optimistic success")
eq(svc["/SwitchableOutput/0/State"], 0, "Reset does not turn output on")
messages = sent_messages(d.iface.sock)
private = [m for m in messages if m[0] == 61184]
check(len(private) == 1, "One directed reset request")
request = private[0][4]
eq(request[3], 1, "Reset opcode")
reply = bytearray(request)
reply[3] = 0x81
reply[6] = 0
reply[7] = 0
wrong = bytearray(reply)
wrong[5] ^= 1
feed(d, 61184, 14, wrong, dst=d.iface.address)
eq(svc[path], 1, "Wrong token ignored")
feed(d, 61184, 14, reply, dst=255)
eq(svc[path], 1, "Broadcast reply ignored")
feed(d, 61184, 14, reply, dst=d.iface.address)
eq(svc[path], 0, "Confirmed reset action clears trigger")
eq(svc["/SwitchableOutput/0/ResetFaultResult"], 0, "Only reply confirms success")
eq(svc["/SwitchableOutput/0/Faults"], 0, "Confirmed fault bits")
eq(svc.gui_write(path, 1), 0, "Second explicit reset")
node.private_tick(node._private_pending[0][2] + 4.0)
eq(svc["/SwitchableOutput/0/ResetFaultResult"], -1, "Missing ACK gives timeout")
eq(svc[path], 0, "Timeout clears trigger")

# ==========================================================================
section("Kanalkonfiguration im Knoten (Op 4..7 auf 126720)")
node._cfg_pending.clear()


def fp_sent(pgn):
    """Gesendete Fast-Packet-Nachrichten einer PGN, zusammengesetzt."""
    fp = n2k.FastPacket()
    out = []
    for m in sent_messages(d.iface.sock):
        if m[0] == pgn:
            got = fp.feed(m[0], m[2], m[4], dst=m[3])
            if got:
                out.append(got)
    return out


def feed_fast(pgn, payload, seq):
    for f in n2k.fastpacket_frames(bytes(payload), seq):
        feed(d, pgn, 14, f, prio=6, dst=d.iface.address)


d.iface.sock.sent = []
node._cfg_poll_at = 0.0
node.private_tick(time.monotonic())
reqs = fp_sent(n2k.PGN_PROPRIETARY_FAST)
eq(sorted((r[3], r[4]) for r in reqs), [(4, 0), (6, 0), (8, 0), (10, 0)], "GET_CONFIG und GET_NAME je Kanal, GET_HW_TRIP, GET_START")
eq(svc.gui_write("/SwitchableOutput/0/Settings/Type", 1), 2, "Typ erst nach bekannter Konfiguration")
get = [r for r in reqs if r[3] == 4][0]
reply = bytearray(get[:6])
reply[3] = 0x84
reply += bytes([0, drv.CFG_ENABLED | drv.CFG_ON_OFF]) + struct.pack("<HHH", 500, 3000, 6000)
feed_fast(n2k.PGN_PROPRIETARY_FAST, reply, 1)
eq(svc["/SwitchableOutput/0/Settings/Type"], 1, "Ein/Aus aus dem Knoten")
# Einschalten eines Ein/Aus-Kanals: nur State, kein Duty-Feld (Knoten lehnt das ab)
d.iface.sock.sent = []
eq(svc.gui_write("/SwitchableOutput/0/State", 1), 0, "Ein/Aus-Kanal einschalten")
gf = fp_sent(n2k.PGN_GROUP_FUNCTION)[-1]
eq(gf[5], 2, "nur Kanal und State")
eq(svc.gui_write("/SwitchableOutput/0/Dimming", 40), 2, "Dimmen eines Ein/Aus-Kanals abgelehnt")
feed(d, n2k.PGN_LOAD_CONTROLLER, 14, bytes([255, 0, 0, 0, 0, 255, 0, 0]))
eq(svc["/SwitchableOutput/0/Settings/DimMode"], 0, "DimMode aus (Ein/Aus) aus dem Knoten")
eq(svc["/SwitchableOutput/0/Settings/ValidTypes"], 2, "nur Toggle gueltig: Typ nur als Text")
eq(svc["/SwitchableOutput/0/Settings/FuseRating"], 3.0, "Ausloesestrom aus dem Knoten")
eq(svc["/Settings/HardwareTripCurrent"], 6.0, "HW-Schwelle aus dem Knoten")
feed_fast(n2k.PGN_PROPRIETARY_FAST, reply, 2)
eq(len(node._cfg_pending), 3, "Antwort ohne passende Anfrage ignoriert (GET_HW_TRIP, GET_NAME, GET_START offen)")

# Im GUI auf Dimmer: SET_CONFIG ohne ON_OFF, Rest unveraendert
d.iface.sock.sent = []
eq(svc.gui_write("/SwitchableOutput/0/Settings/Type", 2), 0, "Typ geht an den Knoten")
setc = fp_sent(n2k.PGN_PROPRIETARY_FAST)[-1]
eq((setc[3], setc[4], len(setc)), (5, 0, 11), "SET_CONFIG Kanal 0")
eq(struct.unpack_from("<BHH", setc, 6), (drv.CFG_ENABLED, 500, 3000), "nur ON_OFF geloescht")
# Ausloesestrom: 0,5..9,5 A, die HW-Schwelle folgt im Knoten
eq(svc.gui_write("/SwitchableOutput/0/Settings/FuseRating", 9.6), 2, "ueber 9,5 A abgelehnt")
d.iface.sock.sent = []
eq(svc.gui_write("/SwitchableOutput/0/Settings/FuseRating", 6.5), 0, "6,5 A ueber der alten HW-Schwelle erlaubt")
d.iface.sock.sent = []
eq(svc.gui_write("/SwitchableOutput/0/Settings/DimMode", 1), 0, "DimMode linear")
setl = fp_sent(n2k.PGN_PROPRIETARY_FAST)[-1]
eq(setl[6] & (drv.CFG_LINEAR | drv.CFG_ON_OFF), drv.CFG_LINEAR, "LINEAR gesetzt, ON_OFF geloescht")
d.iface.sock.sent = []
eq(svc.gui_write("/SwitchableOutput/0/Settings/DimMode", 2), 0, "DimMode optisch")
eq(fp_sent(n2k.PGN_PROPRIETARY_FAST)[-1][6] & (drv.CFG_LINEAR | drv.CFG_ON_OFF), 0, "CIE: beide Bits geloescht")
d.iface.sock.sent = []
eq(svc.gui_write("/SwitchableOutput/0/Settings/DimMode", 0), 0, "DimMode aus")
eq(fp_sent(n2k.PGN_PROPRIETARY_FAST)[-1][6] & drv.CFG_ON_OFF, drv.CFG_ON_OFF, "aus: ON_OFF gesetzt")
eq(svc.gui_write("/SwitchableOutput/0/Settings/DimMode", 3), 2, "DimMode 3 abgelehnt")
d.iface.sock.sent = []
eq(svc.gui_write("/SwitchableOutput/0/Settings/FuseRating", 4), 0, "FuseRating 4 A")
eq(struct.unpack_from("<H", fp_sent(n2k.PGN_PROPRIETARY_FAST)[-1], 9)[0], 4000, "4000 mA gesendet")
# HW-Schwelle nur Anzeige
eq(svc.gui_write("/Settings/HardwareTripCurrent", 9.5), 1, "HW-Schwelle nicht schreibbar")

section("Startverhalten (Op 10/11, Settings/StartupState)")
eq(svc["/SwitchableOutput/0/Settings/StartupState"], None, "leer bis zur Antwort: im GUI unsichtbar")
eq(svc.gui_write("/SwitchableOutput/0/Settings/StartupState", 0), 2, "vor der Antwort abgelehnt")
gs = [r for r in reqs if r[3] == 10][0]
srep = bytearray(gs[:6]); srep[3] = 0x8A; srep += bytes([0, 0])
feed_fast(n2k.PGN_PROPRIETARY_FAST, srep, 7)
eq(svc["/SwitchableOutput/0/Settings/StartupState"], -1, "LAST -> aus dem Speicher (-1)")
d.iface.sock.sent = []
eq(svc.gui_write("/SwitchableOutput/0/Settings/StartupState", 0), 0, "Aus geht an den Knoten")
ss = fp_sent(n2k.PGN_PROPRIETARY_FAST)[-1]
eq((ss[3], ss[4], bytes(ss[6:])), (11, 0, bytes([1])), "SET_START alle aus")
eq(svc.gui_write("/SwitchableOutput/0/Settings/StartupState", 1), 2, "Ein gibt es im Knoten nicht")
sr = bytearray(ss[:6]); sr[3] = 0x8B; sr += bytes([0, 1])
feed_fast(n2k.PGN_PROPRIETARY_FAST, sr, 8)
eq(svc["/SwitchableOutput/0/Settings/StartupState"], 0, "Knoten meldet alle aus")

section("Kanalnamen im Knoten (Op 8/9)")
node._settings["name_0"] = "Alter Name lang"   # passt nicht (15 Byte)
gn = [r for r in reqs if r[3] == 8][0]
nrep = bytearray(gn[:6]); nrep[3] = 0x88; nrep += bytes([0]) + "Salon".encode()
feed_fast(n2k.PGN_PROPRIETARY_FAST, nrep, 4)
eq(svc["/SwitchableOutput/0/Settings/CustomName"], "Salon", "Name aus dem Knoten")
eq(node._settings.get("name_0"), "Salon", "am GX mitgespeichert")
d.iface.sock.sent = []
eq(svc.gui_write("/SwitchableOutput/0/Settings/CustomName", "Kabine ach"), 0, "10 Byte gehen in den Knoten")
sn = fp_sent(n2k.PGN_PROPRIETARY_FAST)[-1]
eq((sn[3], sn[4], bytes(sn[6:])), (9, 0, b"Kabine ach"), "SET_NAME Kanal 0")
eq(svc.gui_write("/SwitchableOutput/0/Settings/CustomName", "Kabine achtern"), 2, "11+ Byte abgelehnt")
eq(svc.gui_write("/SwitchableOutput/0/Settings/CustomName", "B\u00fcro Ost"), 0, "Umlaut: 10 Byte UTF-8")
eq(svc.gui_write("/SwitchableOutput/0/Settings/CustomName", "B\u00fcro Osten"), 2, "Umlaut: 11 Byte abgelehnt")
eq(svc.gui_write("/SwitchableOutput/0/Settings/CustomName", "a\nb"), 2, "Steuerzeichen abgelehnt")
eq(svc.gui_write("/SwitchableOutput/0/Settings/CustomName", ""), 0, "leerer Name loescht")
# Knoten ohne Namen, GX mit passendem Namen: einmal in den Knoten schreiben
node._node_names.clear(); node._settings["name_0"] = "Deck"
d.iface.sock.sent = []
node._send_config(drv.OP_GET_NAME, 0)
g2 = fp_sent(n2k.PGN_PROPRIETARY_FAST)[-1]
e = bytearray(g2[:6]); e[3] = 0x88; e += bytes([0])
d.iface.sock.sent = []
feed_fast(n2k.PGN_PROPRIETARY_FAST, e, 5)
push = fp_sent(n2k.PGN_PROPRIETARY_FAST)
eq([(m[3], bytes(m[6:])) for m in push], [(9, b"Deck")], "GX-Name in den leeren Knoten")
# Aeltere Firmware ohne Op 8: Name bleibt am GX
node._node_names.clear()
node._send_config(drv.OP_GET_NAME, 0)
g3 = fp_sent(n2k.PGN_PROPRIETARY_FAST)[-1]
o = bytearray(g3[:6]); o[3] = 0x88; o += bytes([1])
feed_fast(n2k.PGN_PROPRIETARY_FAST, o, 6)
check(0 not in node._node_names, "INVALID: kein Knotenname")
eq(svc.gui_write("/SwitchableOutput/0/Settings/CustomName", "Ein viel zu langer Name"), 0, "dann beliebig lang am GX")

section("HW-Schwelle als Eintrag in den Geraeteeinstellungen")
d = build_driver()
feed(d, n2k.PGN_ISO_ADDRESS_CLAIM, 14, CLAIM, prio=6)
feed(d, n2k.PGN_LOAD_CONTROLLER, 14, bytes([255, 0, 0, 0, 0, 50, 0, 0]))
node = d.nodes[NODE_NAME]
node.product_name = "CAN LED Dimmer"
node.firmware = "0.2.0"
finish(d)
svc = node.service
hp = "/SwitchableOutput/hwtrip/"
check("hwtrip" in svc.channel_paths_at_register, "Eintrag schon beim Registrieren da")
eq(svc[hp + "State"], None, "kein State: nicht in der Schalteransicht")
eq(svc[hp + "Settings/ValidTypes"], 0, "keine Typauswahl")
eq(svc[hp + "Settings/Adjustable"], 0, "gui-v2: nicht einstellbar")
node._apply_hw_trip(6000)
eq(svc[hp + "Settings/FuseRating"], 6.0, "HW-Schwelle als Fuse rating")
eq(svc.gui_write(hp + "Settings/FuseRating", 8), 1, "nur Anzeige")
eq(sorted(node.channels), [0], "kein Kanal fuer den Pseudo-Ausgang")

section("Ausgeloester Kanal (127501 Error -> Status Tripped)")
feed(d, n2k.PGN_BINARY_STATUS, 14, bytes([0, 0b11111110, 255, 255, 255, 255, 255, 255]))
eq(svc["/SwitchableOutput/0/Status"], drv.STATUS_TRIPPED, "Fehler -> Tripped (0x02)")
feed(d, n2k.PGN_LOAD_CONTROLLER, 14, bytes([255, 0, 0, 0, 0, 50, 0, 0]))
eq(svc["/SwitchableOutput/0/Status"], drv.STATUS_TRIPPED, "bleibt Tripped trotz 127500 aus")
feed(d, n2k.PGN_BINARY_STATUS, 14, bytes([0, 0b11111100, 255, 255, 255, 255, 255, 255]))
eq(svc["/SwitchableOutput/0/Status"], drv.STATUS_OFF, "zurueckgesetzt -> aus")
feed(d, n2k.PGN_BINARY_STATUS, 14, bytes([0, 0b11111101, 255, 255, 255, 255, 255, 255]))
feed(d, n2k.PGN_LOAD_CONTROLLER, 14, bytes([255, 0, 2, 0, 0, 50, 0, 0]))
eq(svc["/SwitchableOutput/0/Status"], drv.STATUS_ON, "eingeschaltet -> On")

print("\n" + "-" * 40)
print("%d Pruefungen, %d Fehler" % (checks, fails))
sys.exit(1 if fails else 0)
