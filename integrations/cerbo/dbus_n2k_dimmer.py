#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dbus-n2k-dimmer — bringt NMEA-2000-Lastregler (PGN 127500) als
com.victronenergy.switch auf den D-Bus eines GX-Geraets.

Warum es diesen Treiber ueberhaupt gibt: Venus OS erkennt am
NMEA-2000-Eingang nur eine feste Liste von Geraeten, und Dimmer sind bis
auf ein paar per Victron-Product-ID fest verdrahtete Fremdgeraete nicht
darunter. Ein eigener D-Bus-Dienst ist der offene Weg - er haengt an
keiner Zulassung und an keiner Hersteller-ID.

Ablauf:
  1. Eigene Adresse auf dem CAN-Bus beanspruchen (ISO Address Claim).
  2. Mithoeren, wer PGN 127500 sendet. Jeder Sender wird zu einem
     eigenen com.victronenergy.switch-Dienst, jede Connection ID zu
     einem SwitchableOutput.
  3. Namen und Modell aus 60928 / 126996 / 126998 nachziehen.
  4. Schreibt der Benutzer im GUI State oder Dimming, geht eine
     126208 Command Group Function an den Knoten. Der Ist-Zustand kommt
     ausschliesslich aus dessen 127500-Antwort zurueck - das GUI zeigt
     also immer, was das Geraet wirklich tut, nicht was wir wollten.

Zwei Oberflaechen, zwei Welten:

  * Die neue Oberflaeche (gui-v2) kennt com.victronenergy.switch und
    zeigt die Kanaele im Switch-Panel.
  * Die klassische Oberflaeche (gui-v1) baut ihre Geraeteliste aus einer
    Aufzaehlung im kompilierten Binary. com.victronenergy.switch steht
    nicht darin, und daran laesst sich von aussen nichts aendern - auch
    nicht mit eigenen QML-Dateien, weil ein unbekannter Dienstname gar
    nicht erst bis ins QML durchkommt.
    Was gui-v1 dagegen kennt, ist com.victronenergy.dcload.

Darum ist die Dienstklasse einstellbar, siehe --service-class.

Getestet gegen STM32-Knoten mit der Bibliothek NMEA2000-STM32.
"""

import argparse
import logging
import os
import struct
import sys
import time

# velib_python. Erst die mitgelieferte Kopie, dann die des Systems -
# so laeuft der Treiber auch, wenn Victron dbus-systemcalc-py umbaut.
_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(_HERE, "ext", "velib_python"),
           "/opt/victronenergy/dbus-systemcalc-py/ext/velib_python"):
    if os.path.isdir(_p):
        sys.path.insert(1, _p)

from dbus.mainloop.glib import DBusGMainLoop           # noqa: E402
from gi.repository import GLib                          # noqa: E402
import dbus                                             # noqa: E402

from vedbus import VeDbusService                        # noqa: E402
from settingsdevice import SettingsDevice               # noqa: E402

import n2k_can as n2k                                   # noqa: E402

log = logging.getLogger("dbus-n2k-dimmer")

VERSION = "1.13"

# 0xC069 ist die Product ID, die Venus OS fuer virtuelle Switch-Geraete
# benutzt (Node-RED virtual device table). Fuer einen Fremdtreiber ohne
# eigene Victron-ID ist das der richtige Platzhalter.
PRODUCT_ID = 0xC069

# /State auf Modulebene, Werte sind um 0x100 versetzt.
MODULE_STATE_CONNECTED = 0x100

# /SwitchableOutput/x/Status ist ein Bitfeld.
STATUS_OFF = 0x00
STATUS_ON  = 0x09          # Powered | Output fault | Active, so wie Victron
STATUS_TRIPPED = 0x02      # gui-v2 zeigt den Kanal rot mit "Tripped"

# Settings/Type ist eine Aufzaehlung, Settings/ValidTypes das dazu
# passende Bitfeld (1 << type). Die Oberflaeche bietet dem Benutzer genau
# die Typen an, deren Bit gesetzt ist - und die Bibliothek weist einen
# Wechsel auf einen Typ ohne Bit ab.
OUTPUT_TYPE_TOGGLE   = 1        # einfacher Ein/Aus-Schalter
OUTPUT_TYPE_DIMMABLE = 2        # Regler
VALID_TYPES = (1 << OUTPUT_TYPE_TOGGLE) | (1 << OUTPUT_TYPE_DIMMABLE)

# Ein Knoten gilt als weg, wenn er so lange kein 127500 mehr geschickt
# hat. Der Referenzknoten sendet alle 4 s, der Maretron CLMD16 alle 1,5 s.
NODE_TIMEOUT = 30.0
NAME_POLL_SECONDS = 30.0   # 126998 nachfragen, Name kann sich am Knoten aendern
CONFIG_POLL_SECONDS = 30.0 # Kanalkonfiguration nachfragen (Schema 1, Op 4/6)

# Kanalkonfiguration im Knoten (CAN LED Dimmer, Schema 1 auf 126720, siehe
# docs/CAN_INTEGRATION.md der Firmware). Gleiche Bits wie BLE GET_CONFIG.
CFG_ENABLED, CFG_BOOT_MAX, CFG_LINEAR, CFG_ON_OFF = 1, 2, 4, 8
OP_GET_CONFIG, OP_SET_CONFIG, OP_GET_HW_TRIP, OP_SET_HW_TRIP = 4, 5, 6, 7
# Ab Firmware mit Kanalnamen im EEPROM: Name je Kanal (bis 10 Byte, UTF-8,
# keine Steuerzeichen) und Startverhalten aller Kanaele. Die HW-Schwelle ist
# dort nur noch Anzeige (hoechster Kanalwert + 1 A), SET_HW_TRIP lehnt ab.
OP_GET_NAME, OP_SET_NAME, OP_GET_START, OP_SET_START = 8, 9, 10, 11
CHANNEL_OPS = (OP_GET_CONFIG, OP_SET_CONFIG, OP_GET_NAME, OP_SET_NAME)
NODE_NAME_MAX = 10
# Standardpfad Settings/StartupState (gui-v2 "Startup switch state"):
# -1 aus dem Speicher, 0 aus, 1 ein. Der Knoten kennt nur "letzter Wert"
# (-1) oder "alle aus" (0), und zwar fuer alle Kanaele gemeinsam.
STARTUP_RESTORE, STARTUP_OFF = -1, 0
STARTUP_TEXT = {-1: "Letzter Wert (alle Kanaele)", 0: "Aus (alle Kanaele)"}


def _node_name_bytes(value):
    """Kanalname fuer den Knoten, None wenn er nicht passt."""
    try:
        raw = str(value).encode("utf-8")
    except (TypeError, ValueError, UnicodeError):
        return None
    if len(raw) > NODE_NAME_MAX or any(b < 0x20 or b == 0x7F for b in raw):
        return None
    return raw


def _amps_text(_path, value):
    """Text fuer Stromwerte; SetValue kann auch Strings oder ints liefern."""
    try:
        return "%.1f A" % float(value)
    except (TypeError, ValueError):
        return "-"


HW_TRIP_OUTPUT = "hwtrip"  # Pseudo-Ausgang fuer die HW-Schwelle
DIM_MODE_OFF, DIM_MODE_LINEAR, DIM_MODE_OPTICAL = 0, 1, 2
DIM_MODE_TEXT = {0: "Ein/Aus", 1: "linear", 2: "CIE 1931"}
TRIP_MIN_MA, TRIP_MAX_MA, HW_TRIP_MIN_MA, HW_TRIP_MAX_MA = 500, 9500, 2500, 9500

# Bevor der Dienst auf den D-Bus geht, hoeren wir erst so lange zu und
# sammeln alle Kanaele ein.
#
# Das ist keine Bequemlichkeit, sondern noetig: die Oberflaeche liest die
# Liste der SwitchableOutputs beim Registrieren des Dienstes. Kanaele, die
# erst danach dazukommen, stehen zwar auf dem D-Bus, tauchen im GUI aber
# nicht mehr auf - man bekommt dann genau den einen Kanal zu sehen, der
# zufaellig als erster gemeldet hat.
#
# Die Knoten melden je Kanal reihum: 4 s Zyklus bei drei Kanaelen heisst
# alle 1,33 s einer. 8 s decken auch einen Knoten mit sechs Kanaelen ab.
DISCOVERY_SECONDS = 8.0

# /Settings/MonitorMode einer dcload: 1 = Generic load.
DCLOAD_MONITOR_MODE = 1

# Wie oft der Energiezaehler in die GX-Einstellungen geschrieben wird.
# Jede Sekunde waere unnoetiger Verschleiss auf der SD-Karte.
ENERGY_SAVE_SECONDS = 60.0


def service_bus(system=True):
    """Eine EIGENE D-Bus-Verbindung fuer genau einen Dienst.

    Der Grund ist unscheinbar und kostet einen ganzen Knoten:

      * dbus.SystemBus() und dbus.SessionBus() sind Singletons. Jeder
        Aufruf liefert dieselbe Verbindung.
      * VeDbusService exportiert in seinem Konstruktor bedingungslos ein
        Objekt auf dem Pfad "/" (VeDbusRootExport in vedbus.py).
      * Pro Verbindung darf ein Objektpfad nur einmal vergeben sein.

    Jeder Dienst ausser dem ersten scheitert deshalb mit "Can't register
    the object-path handler for '/': there is already a handler". Das
    betrifft hier ZWEI Faelle, und beide sehen aus wie etwas anderes:

      * --service-class both legt switch UND dcload an; der zweite
        kommt nie auf den Bus.
      * Zwei Dimmerknoten am selben Bus - jeder bekommt einen eigenen
        Dienst, also faellt der zweite Knoten aus.

    Mit nur einem Knoten und service-class=switch faellt gar nichts auf.

    velib_python macht es in dbusmonitor.py genauso: eine eigene
    BusConnection statt des geteilten Singletons.

    Fuer localsettings gilt das nicht - SettingsDevice liest nur und
    exportiert nichts. Das darf auf der gemeinsamen Verbindung bleiben.
    """
    return dbus.bus.BusConnection(
        dbus.bus.BusConnection.TYPE_SYSTEM if system
        else dbus.bus.BusConnection.TYPE_SESSION)


def close_bus(bus):
    if bus is None:
        return
    try:
        bus.close()
    except Exception as e:
        log.debug("Verbindung liess sich nicht schliessen: %s", e)


# ==========================================================================
class DimmerNode(object):
    """Ein NMEA-2000-Knoten = ein com.victronenergy.switch-Dienst."""

    def __init__(self, bus, iface, src, name64, args):
        self.bus = bus
        self.iface = iface
        self.src = src                  # aendert sich, wenn der Knoten umzieht
        self.name64 = name64            # der 64-Bit-NAME, der bleibt
        self.args = args
        self.channels = {}              # connection id -> {state, duty}
        self.last_report = {}           # connection id -> letzte 127500-Meldung
        self.last_seen = time.monotonic()
        self.service = None
        self.discovered_at = time.monotonic()
        self._private_pending = {}
        self._private_seq = 0
        self._private_poll_at = 0.0
        self._name_poll_at = time.monotonic()  # 126998 kam schon beim Sammeln
        self._config = {}               # connection id -> {flags, low, trip, hw} aus dem Knoten
        self._hw_trip = None            # Hardware-Ausloesestrom in mA
        self._cfg_pending = {}          # (op, cid) -> (seq, gesendet)
        self._node_names = {}           # connection id -> Name im Knoten (nur Firmware mit Op 8/9)
        self._start_state = None        # STARTUP_RESTORE/STARTUP_OFF aus dem Knoten (Op 10)
        self._cfg_poll_at = 0.0
        self._pending = {}              # was wir gerade befohlen haben
        self.product_name = "NMEA 2000 Dimmer"
        self.firmware = "?"
        self.serial = "%06X" % (name64 & 0x1FFFFF)
        self.custom_name = ""
        self._settings = None
        self._skeys = {}                # D-Bus-Pfad -> Schluessel in _settings
        self._dim_before_toggle = {}    # Dimmwert vor dem Wechsel auf Ein/Aus

        # Dienstklasse. In gui-v1 taucht nur eine dcload in der
        # Geraeteliste auf, in gui-v2 nur ein switch im Switch-Panel.
        self.main_class = "dcload" if args.service_class == "dcload" else "switch"
        self._dc_on_main = (self.main_class == "dcload")
        self._want_extra_dc = (args.service_class == "both")
        self.dc_service = None          # zweiter Dienst, nur bei "both"
        self._svc_bus = None            # eigene Verbindungen, siehe service_bus
        self._dc_bus = None
        self._failures = 0

        self.voltage = None
        self.current = {}               # connection id -> A
        self.energy_kwh = 0.0
        self._t_energy = time.monotonic()
        self._t_energy_saved = time.monotonic()

    # -- Aufbau ----------------------------------------------------------
    def _build_settings(self, channel_ids):
        """DeviceInstance und die Kanaleinstellungen bei localsettings anmelden.

        Alles, was der Benutzer im GUI einstellt - Typ, Name, Gruppe -,
        gehoert dorthin und nicht in eine eigene Datei. Nur so ueberlebt es
        einen Neustart und taucht auch in einem Backup des GX auf.

        Der Schluessel muss ueber Neustarts stabil sein, sonst wandert das
        Geraet in VRM. Der 64-Bit-NAME ist genau dafuer gemacht - die
        Quelladresse waere es nicht.
        """
        devid = "n2kdimmer_%016X" % self.name64
        base = "/Settings/Devices/%s/" % devid
        supported = {
            "instance": [base + "ClassAndVrmInstance",
                         "%s:%d" % (self.main_class, self.args.base_instance),
                         "", ""],
            "energy": [base + "EnergyIn", 0.0, 0, 1000000],
        }
        if self._want_extra_dc:
            supported["dc_instance"] = [
                base + "dc/ClassAndVrmInstance",
                "dcload:%d" % (self.args.base_instance + 1), "", ""]
        for cid in channel_ids:
            supported["type_%d" % cid] = [
                base + "%d/Type" % cid, OUTPUT_TYPE_DIMMABLE, 0, 13]
            supported["name_%d" % cid] = [
                base + "%d/CustomName" % cid, "", "", ""]
            supported["group_%d" % cid] = [
                base + "%d/Group" % cid, self.args.group, "", ""]
            supported["show_%d" % cid] = [
                base + "%d/ShowUIControl" % cid, 1, 0, 6]

        try:
            self._settings = SettingsDevice(self.bus, supported,
                                            lambda *a: None, timeout=10)
            self.energy_kwh = float(self._settings["energy"])
            return int(self._settings["instance"].split(":")[-1])
        except Exception:
            log.exception("localsettings nicht erreichbar, nehme %d - "
                          "Einstellungen ueberleben keinen Neustart",
                          self.args.base_instance)
            self._settings = None
            return self.args.base_instance

    def _setting(self, key, default):
        if self._settings is None:
            return default
        try:
            return self._settings[key]
        except Exception:
            return default

    def _store(self, key, value):
        if self._settings is None:
            return
        try:
            self._settings[key] = value
        except Exception:
            log.exception("konnte %s nicht speichern", key)

    def _add_common(self, s, instance, connection):
        s.add_path("/Mgmt/ProcessName", "dbus-n2k-dimmer")
        s.add_path("/Mgmt/ProcessVersion", VERSION)
        s.add_path("/Mgmt/Connection", connection)
        s.add_path("/DeviceInstance", instance)
        s.add_path("/ProductId", PRODUCT_ID)
        s.add_path("/ProductName", self.product_name)
        s.add_path("/FirmwareVersion", self.firmware)
        s.add_path("/HardwareVersion", 0)
        s.add_path("/Serial", self.serial)
        s.add_path("/Connected", 1)

    def _add_dc_paths(self, s):
        """Die Pfade, an denen gui-v1 einen DC-Verbraucher erkennt.

        Reine Anzeige - eine dcload hat in der Victron-API keine
        schreibbaren Pfade. Bedienen laesst sich der Dimmer nur ueber die
        SwitchableOutputs, und die rendert nur gui-v2.
        """
        s.add_path("/Dc/0/Voltage", None,
                   gettextcallback=lambda _p, v: "%.2f V" % v)
        s.add_path("/Dc/0/Current", None,
                   gettextcallback=lambda _p, v: "%.2f A" % v)
        s.add_path("/Dc/0/Power", None,
                   gettextcallback=lambda _p, v: "%.1f W" % v)
        s.add_path("/History/EnergyIn", self.energy_kwh,
                   gettextcallback=lambda _p, v: "%.3f kWh" % v)
        s.add_path("/Settings/MonitorMode", DCLOAD_MONITOR_MODE)

    def create_service(self, instance):
        svc_name = "com.victronenergy.%s.n2k_%s_%016X" % (
            self.main_class, self.args.channel, self.name64)

        # register=False: /DeviceInstance muss stehen, bevor der Dienst
        # auf dem Bus auftaucht - sonst sieht Venus ein halbes Geraet.
        conn = "NMEA 2000 (%s), Adresse %d" % (self.args.channel, self.src)
        # Eigene Verbindung je Dienst, siehe service_bus().
        svc_bus = service_bus(self.args.system_bus)
        try:
            s = VeDbusService(svc_name, bus=svc_bus, register=False)
        except Exception:
            close_bus(svc_bus)
            raise
        self._svc_bus = svc_bus
        self._add_common(s, instance, conn)
        s.add_path("/CustomName", self.custom_name, writeable=True,
                   onchangecallback=self._on_custom_name)
        # Nur Anzeige: der Knoten rechnet die Schwelle selbst aus.
        s.add_path("/Settings/HardwareTripCurrent", None,
                   gettextcallback=_amps_text)
        if self._private_supported():
            # Die HW-Schwelle als eigener Eintrag in der Kanalliste der
            # Geraeteeinstellungen: ohne /State erscheint er nicht in der
            # Schalteransicht, ohne ValidTypes ohne Typauswahl, und gui-v2
            # zeigt dort das Standardfeld "Fuse rating".
            hp = "/SwitchableOutput/%s/" % HW_TRIP_OUTPUT
            s.add_path(hp + "Name", "HW-Schwelle (max. Kanal + 1 A)")
            s.add_path(hp + "Settings/ValidTypes", 0)
            s.add_path(hp + "Settings/FuseRating", None,
                       gettextcallback=_amps_text)
            s.add_path(hp + "Settings/Adjustable", 0)  # gui-v2: nur Anzeige
        s.add_path("/State", MODULE_STATE_CONNECTED)
        if self._dc_on_main:
            self._add_dc_paths(s)
        self.service = s
        log.info("Dienst %s angelegt, DeviceInstance %d", svc_name, instance)

        if self._want_extra_dc:
            dc_inst = self.args.base_instance + 1
            try:
                dc_inst = int(self._settings["dc_instance"].split(":")[-1])
            except Exception:
                pass
            dc_name = "com.victronenergy.dcload.n2k_%s_%016X" % (
                self.args.channel, self.name64)
            dc_bus = service_bus(self.args.system_bus)
            try:
                dc = VeDbusService(dc_name, bus=dc_bus, register=False)
            except Exception:
                close_bus(dc_bus)
                raise
            self._dc_bus = dc_bus
            self._add_common(dc, dc_inst, conn)
            dc.add_path("/CustomName", self.custom_name or self.product_name,
                        writeable=True, onchangecallback=lambda p, v: True)
            self._add_dc_paths(dc)
            self.dc_service = dc
            log.info("Dienst %s angelegt, DeviceInstance %d", dc_name, dc_inst)

    def register(self):
        if self.service is not None:
            self.service.register()
        if self.dc_service is not None:
            self.dc_service.register()

    def _dc_targets(self):
        """Die Dienste, die DC-Pfade tragen."""
        out = []
        if self._dc_on_main and self.service is not None:
            out.append(self.service)
        if self.dc_service is not None:
            out.append(self.dc_service)
        return out

    # -- Kanaele ---------------------------------------------------------
    def _is_relay(self, cid):
        # Explicit hardware capability: N/A PWM alone is not proof of a relay.
        return (self.name64, cid) in getattr(self.args, "relay_channel", [])

    def ensure_channel(self, cid):
        if cid in self.channels:
            return
        p = "/SwitchableOutput/%d/" % cid
        s = self.service

        ctype = int(self._setting("type_%d" % cid, OUTPUT_TYPE_DIMMABLE))
        if self._is_relay(cid):
            ctype = OUTPUT_TYPE_TOGGLE
        if not (1 << ctype) & VALID_TYPES:
            ctype = OUTPUT_TYPE_DIMMABLE

        s.add_path(p + "Name", "Kanal %d" % (cid + 1))
        s.add_path(p + "Status", STATUS_OFF,
                   gettextcallback=lambda _p, v: "Tripped" if v == STATUS_TRIPPED else "On" if v else "Off")
        s.add_path(p + "State", 0, writeable=True, valuetype=int,
                   onchangecallback=self._on_write)
        s.add_path(p + "Dimming", 0, writeable=True, valuetype=int,
                   gettextcallback=lambda _p, v: "%d%%" % v,
                   onchangecallback=self._on_write)

        # Firmware-specific actions: not automatically rendered by the stock GX GUI.
        s.add_path(p + "Settings/ResetFault", 0, writeable=True, valuetype=int,
                   onchangecallback=self._on_reset_fault)
        s.add_path(p + "ResetFaultResult", None)
        s.add_path(p + "Faults", None)

        # Messwerte. Solange nichts hereinkommt, bleiben sie leer statt
        # eine Null anzuzeigen, die es so nicht gibt.
        s.add_path(p + "Current", None,
                   gettextcallback=lambda _p, v: "%.2f A" % v)
        s.add_path(p + "Voltage", None,
                   gettextcallback=lambda _p, v: "%.2f V" % v)

        s.add_path(p + "Settings/Group",
                   self._setting("group_%d" % cid, self.args.group),
                   writeable=True, onchangecallback=self._on_setting)
        s.add_path(p + "Settings/CustomName",
                   self._setting("name_%d" % cid, ""),
                   writeable=True, onchangecallback=self._on_setting)
        s.add_path(p + "Settings/ShowUIControl",
                   int(self._setting("show_%d" % cid, 1)),
                   writeable=True, valuetype=int,
                   onchangecallback=self._on_setting)
        s.add_path(p + "Settings/Type", ctype, writeable=True,
                   valuetype=int, onchangecallback=self._on_type)
        s.add_path(p + "Settings/ValidTypes",
                   (1 << OUTPUT_TYPE_TOGGLE) if self._is_relay(cid) else VALID_TYPES)
        # Nur bei Knoten mit Konfiguration ueber CAN (CAN LED Dimmer 0.2):
        # Werte kommen aus dem Knoten, Schreiben geht in den Knoten. Beides
        # sind Standardpfade, die gui-v2 (ab 1.3) auf der Kanalseite zeigt:
        # DimMode 0 aus (Ein/Aus), 1 linear, 2 optisch (CIE 1931);
        # FuseRating in A (gui-v2 zeigt nur ganze Ampere).
        s.add_path(p + "Settings/DimMode", None, writeable=True,
                   gettextcallback=lambda _p, v: DIM_MODE_TEXT.get(v, "-"),
                   onchangecallback=self._on_config_write)
        s.add_path(p + "Settings/FuseRating", None, writeable=True,
                   gettextcallback=_amps_text,
                   onchangecallback=self._on_config_write)
        # Startverhalten: gilt im Knoten fuer alle Kanaele; leer (unsichtbar),
        # bis der Knoten Op 10 beantwortet hat.
        s.add_path(p + "Settings/StartupState", self._start_state, writeable=True,
                   gettextcallback=lambda _p, v: STARTUP_TEXT.get(v, "-"),
                   onchangecallback=self._on_start_write)
        s.add_path(p + "Settings/DimmingMin", 0)
        s.add_path(p + "Settings/DimmingMax", 100)
        s.add_path(p + "Settings/StepSize", 1)

        self._skeys[p + "Settings/Group"] = "group_%d" % cid
        self._skeys[p + "Settings/CustomName"] = "name_%d" % cid
        self._skeys[p + "Settings/ShowUIControl"] = "show_%d" % cid
        self._skeys[p + "Settings/Type"] = "type_%d" % cid

        self.channels[cid] = {"state": 0, "duty": 0, "type": ctype}
        log.info("Adresse %d: Kanal %d angelegt (%s)", self.src, cid,
                 "Ein/Aus" if ctype == OUTPUT_TYPE_TOGGLE else "Dimmer")

    # -- vom Bus ---------------------------------------------------------
    def on_load_report(self, d):
        self.last_seen = time.monotonic()
        cid = d["connection"]
        self.last_report[cid] = d

        if self.service is None:
            return                      # noch am Sammeln, siehe finish_discovery

        if cid not in self.channels:
            # Ein Kanal, den wir beim Registrieren noch nicht kannten. Im
            # GUI wuerde er nicht auftauchen, also den Dienst neu aufbauen.
            log.info("Adresse %d meldet neuen Kanal %d, Dienst wird neu "
                     "aufgebaut", self.src, cid)
            self.rebuild()
            return

        self._apply(cid, d)

    def _apply(self, cid, d):
        state = 1 if d["state"] == n2k.LOAD_STATE_ON else 0
        duty = min(100, d["duty"])
        p = "/SwitchableOutput/%d/" % cid

        # Der Knoten hat das letzte Wort. Wenn er meldet, was wir befohlen
        # haben, ist der Befehl erledigt; meldet er etwas anderes, gilt
        # trotzdem seine Meldung - nur so bleibt das GUI ehrlich.
        self._pending.pop(cid, None)

        # Mit dem D-Bus-Wert vergleichen, nicht nur mit dem Cache: ein
        # GUI-Schreibzugriff setzt den D-Bus-Wert sofort. Lehnt der Knoten
        # ab und meldet unveraendert, muss der Wert trotzdem zurueck.
        ch = self.channels[cid]
        if ch["state"] != state or self.service[p + "State"] != state:
            ch["state"] = state
            self.service[p + "State"] = state
            self.service[p + "Status"] = self._status(cid)
        if ch["duty"] != duty or self.service[p + "Dimming"] != duty:
            ch["duty"] = duty
            self.service[p + "Dimming"] = duty

    def _status(self, cid):
        ch = self.channels[cid]
        if ch.get("tripped"):
            return STATUS_TRIPPED
        return STATUS_ON if ch["state"] else STATUS_OFF

    def on_binary_status(self, d):
        """127501 des Knotens: Fehler (2) heisst ausgeloest, bis er zurueckgesetzt ist.

        Der CAN LED Dimmer setzt den Fehler beim ersten Einschaltversuch zurueck,
        erst der zweite schaltet ein (wie ein Sicherungsautomat)."""
        if self.service is None or not self._private_supported():
            return
        for cid in self.channels:
            if cid >= len(d["states"]) or d["states"][cid] == 3:
                continue
            tripped = d["states"][cid] == 2
            ch = self.channels[cid]
            if ch.get("tripped") != tripped:
                ch["tripped"] = tripped
                if tripped:
                    log.info("Adresse %d: Kanal %d ausgeloest", self.src, cid)
            p = "/SwitchableOutput/%d/Status" % cid
            if self.service[p] != self._status(cid):
                self.service[p] = self._status(cid)

    @property
    def discovering(self):
        return self.service is None

    def discovery_done(self):
        return bool(self.last_report) and \
            time.monotonic() - self.discovered_at >= DISCOVERY_SECONDS

    def finish_discovery(self):
        """Dienst mit allen gesammelten Kanaelen anlegen und registrieren.

        Erst alle Pfade, dann genau ein register() - danach wird an der
        Kanalliste nichts mehr geaendert.
        """
        try:
            instance = self._build_settings(sorted(self.last_report))
            self.create_service(instance)
            for cid in sorted(self.last_report):
                self.ensure_channel(cid)
                self._apply(cid, self.last_report[cid])
            self.register()
        except Exception:
            # Nicht halb angelegt stehen lassen: waere self.service
            # gesetzt, gaelte der Knoten als fertig (discovering prueft
            # genau das) und der Treiber versuchte es nie wieder - der
            # Dimmer waere dauerhaft weg, ohne dass etwas fehlt.
            self._failures += 1
            delay = min(300.0, 15.0 * self._failures)
            self.destroy()
            self.channels = {}
            self._skeys = {}
            self.discovered_at = time.monotonic() + delay - DISCOVERY_SECONDS
            log.exception("Dienst fuer Knoten %016X liess sich nicht anlegen "
                          "(Versuch %d), neuer Versuch in %.0f s",
                          self.name64, self._failures, delay)
            return

        self._failures = 0
        log.info("Adresse %d: %d Kanaele veroeffentlicht (%s)",
                 self.src, len(self.channels),
                 ", ".join(str(c) for c in sorted(self.channels)))

    def rebuild(self):
        """Dienst verwerfen und mit der vollstaendigen Kanalliste neu
        aufbauen. Passiert nur, wenn ein Kanal spaeter als das
        Sammelfenster auftaucht."""
        self.destroy()
        self.channels = {}
        self._skeys = {}
        self.discovered_at = 0.0        # sofort wieder registrieren
        self.finish_discovery()

    def on_measurement(self, d):
        """Strom und Spannung aus dem herstellereigenen Frame."""
        self.last_seen = time.monotonic()
        cid = d["connection"]
        if self.service is None or cid not in self.channels:
            return
        p = "/SwitchableOutput/%d/" % cid
        if d["current"] is not None:
            self.service[p + "Current"] = d["current"]
            self.current[cid] = d["current"]
        if d["voltage"] is not None:
            self.service[p + "Voltage"] = d["voltage"]
            self.voltage = d["voltage"]
        self._update_dc()

    def _update_dc(self):
        """Kanalstroeme zur DC-Summe zusammenfassen."""
        targets = self._dc_targets()
        if not targets:
            return
        total = sum(self.current.values()) if self.current else None
        power = None
        if total is not None and self.voltage is not None:
            power = total * self.voltage
        for s in targets:
            s["/Dc/0/Voltage"] = self.voltage
            s["/Dc/0/Current"] = total
            s["/Dc/0/Power"] = power

    def integrate_energy(self, now):
        """Verbrauchte Energie mitzaehlen, in kWh.

        Rechteckintegration ueber die tatsaechlich vergangene Zeit - der
        Tick laeuft nicht garantiert puenktlich, und ein fest
        angenommenes Intervall wuerde sich ueber Stunden aufsummieren.
        """
        dt = now - self._t_energy
        self._t_energy = now
        if dt <= 0 or dt > 5.0:          # nach einem Aussetzer nicht raten
            return
        if not self._dc_targets() or self.voltage is None or not self.current:
            return
        power = sum(self.current.values()) * self.voltage
        self.energy_kwh += power * dt / 3600000.0
        for s in self._dc_targets():
            s["/History/EnergyIn"] = round(self.energy_kwh, 4)
        if now - self._t_energy_saved >= ENERGY_SAVE_SECONDS:
            self._t_energy_saved = now
            self._store("energy", round(self.energy_kwh, 4))

    def on_product_information(self, d):
        self.product_name = d.get("model_id") or self.product_name
        self.firmware = d.get("sw_version") or self.firmware
        self.serial = d.get("serial") or self.serial
        for s in (self.service, self.dc_service):
            if s is None:
                continue
            s["/ProductName"] = self.product_name
            s["/FirmwareVersion"] = self.firmware
            s["/Serial"] = self.serial

    def on_configuration_info(self, fields):
        """Installation Description #1 ist am GX der 'Custom Name'.

        Der Knoten fuehrt den Namen: er gilt dort auch fuer BLE und fuer
        jedes andere Geraet am Bus. Das GUI zeigt also immer seinen Namen;
        was im GUI eingetippt wird, geht per 126208 in den Knoten und kommt
        ueber diese Meldung zurueck (oder eben nicht, wenn er ablehnt).
        Ein leerer Name im Knoten ueberschreibt einen vorhandenen nicht.
        """
        if not fields or not fields[0]:
            return
        if self.service is None:
            self.custom_name = fields[0]
            return
        if self.service["/CustomName"] != fields[0]:
            self.service["/CustomName"] = fields[0]

    def set_address(self, src):
        if src == self.src:
            return
        log.info("Knoten %016X ist von Adresse %d nach %d gewandert",
                 self.name64, self.src, src)
        self.src = src
        if self.service is not None:
            self.service["/Mgmt/Connection"] = "NMEA 2000 (%s), Adresse %d" % (
                self.args.channel, src)

    # -- vom GUI ---------------------------------------------------------
    def _on_write(self, path, value):
        """State oder Dimming wurde geschrieben."""
        parts = path.strip("/").split("/")
        try:
            cid = int(parts[1])
        except (IndexError, ValueError):
            return False
        what = parts[2]

        ch = self.channels.get(cid)
        toggle = ch is not None and ch.get("type") == OUTPUT_TYPE_TOGGLE

        if what == "State":
            on = bool(int(value))
            state = n2k.LOAD_STATE_ON if on else n2k.LOAD_STATE_OFF
            # Als reiner Ein/Aus-Schalter soll "ein" auch volle Helligkeit
            # heissen. Sonst schaltet man ein und es passiert fast nichts,
            # weil der Kanal noch auf 5 % steht.
            # Relais und Ein/Aus-Kanaele des Knotens schalten selbst auf
            # 100 %: dort nehmen sie kein Duty-Feld an (127500 nicht dimmbar).
            duty = 100 if (toggle and on and not self._is_relay(cid)
                           and not self._node_on_off(cid)) else None
            ok = self._send_command(cid, state=state, duty=duty)
        elif what == "Dimming":
            if self._is_relay(cid) or self._node_on_off(cid):
                return False
            duty = max(0, min(100, int(value)))
            # Ein Zug am Regler soll den Kanal auch einschalten. Sonst
            # schiebt man an einem dunklen Kanal und nichts passiert.
            state = n2k.LOAD_STATE_ON if duty > 0 else None
            ok = self._send_command(cid, state=state, duty=duty)
        else:
            return False

        if ok:
            self._pending[cid] = time.monotonic()
        return ok

    def _send_command(self, cid, state=None, duty=None):
        if not self.iface.claimed:
            log.warning("noch keine eigene Busadresse, Befehl verworfen")
            return False
        payload = n2k.encode_command_127500(cid, state=state, duty=duty)
        ok = self.iface.send(n2k.PGN_GROUP_FUNCTION, payload,
                             priority=3, dst=self.src)
        log.debug("-> Adresse %d, Kanal %d: state=%s duty=%s (%s)",
                  self.src, cid, state, duty, "ok" if ok else "Fehler")
        return ok

    def _private_supported(self):
        return self.product_name == "CAN LED Dimmer" and self.firmware.startswith("0.2.")

    def _send_private(self, cid, op):
        if not self._private_supported() or not self.iface.claimed or cid not in self.channels:
            return False
        self._private_seq = (self._private_seq + 1) & 255
        vendor = ((self.name64 >> 21) & 2047) | 0x1800 | (((self.name64 >> 60) & 7) << 13)
        payload = vendor.to_bytes(2, "little") + bytes([1, op, cid, self._private_seq, 0, 0])
        if not self.iface.send(61184, payload, priority=6, dst=self.src):
            return False
        self._private_pending[cid] = (op, self._private_seq, time.monotonic())
        return True

    # -- Kanalkonfiguration im Knoten (Schema 1, Op 4..7 auf 126720) --------
    def _vendor(self):
        return ((self.name64 >> 21) & 2047) | 0x1800 | (((self.name64 >> 60) & 7) << 13)

    def _send_config(self, op, cid, args=b""):
        if not self._private_supported() or not self.iface.claimed:
            return False
        self._private_seq = (self._private_seq + 1) & 255
        payload = self._vendor().to_bytes(2, "little") + \
            bytes([1, op, cid, self._private_seq]) + bytes(args)
        if not self.iface.send(n2k.PGN_PROPRIETARY_FAST, payload, priority=6, dst=self.src):
            return False
        self._cfg_pending[(op, cid if op in CHANNEL_OPS else 0)] = (self._private_seq, time.monotonic())
        return True

    def _node_on_off(self, cid):
        """Kanal ist im Knoten als Ein/Aus konfiguriert (Op 4)."""
        cfg = self._config.get(cid)
        return cfg is not None and bool(cfg["flags"] & CFG_ON_OFF)

    def _send_set_config(self, cid, flags, low, trip):
        return self._send_config(OP_SET_CONFIG, cid, struct.pack("<BHH", flags, low, trip))

    def _on_config_write(self, path, value):
        try:
            cid = int(path.strip("/").split("/")[1])
        except (IndexError, ValueError):
            return False
        cfg = self._config.get(cid)
        if cfg is None or value is None:
            return False
        flags, trip = cfg["flags"], cfg["trip"]
        try:
            if path.endswith("/DimMode"):
                mode = int(value)
                if mode == DIM_MODE_OFF:
                    flags |= CFG_ON_OFF  # LINEAR bleibt fuer spaeter gespeichert
                elif mode == DIM_MODE_LINEAR:
                    flags = (flags & ~CFG_ON_OFF) | CFG_LINEAR
                elif mode == DIM_MODE_OPTICAL:
                    flags &= ~(CFG_ON_OFF | CFG_LINEAR)
                else:
                    return False
            else:
                trip = int(round(float(value) * 10)) * 100
                if not TRIP_MIN_MA <= trip <= TRIP_MAX_MA:
                    return False
        except (TypeError, ValueError):
            return False
        return self._send_set_config(cid, flags, cfg["low"], trip)

    def _on_node_name_write(self, path, value):
        """Kanalname geht in den Knoten (Op 9); mehr als 10 Byte lehnt er ab."""
        cid = int(path.strip("/").split("/")[1])
        raw = _node_name_bytes("" if value is None else value)
        if raw is None or cid not in self._node_names:
            return False
        if not self._send_config(OP_SET_NAME, cid, raw):
            return False
        self._store("name_%d" % cid, raw.decode("utf-8"))
        return True

    def _on_start_write(self, path, value):
        """Startverhalten an den Knoten (Op 11); "ein" kennt er nicht."""
        try:
            v = int(value)
        except (TypeError, ValueError):
            return False
        if self._start_state is None or v not in (STARTUP_RESTORE, STARTUP_OFF):
            return False
        return self._send_config(OP_SET_START, 0, bytes([1 if v == STARTUP_OFF else 0]))

    def _apply_start(self, start_off):
        self._start_state = STARTUP_OFF if start_off else STARTUP_RESTORE
        if self.service is None:
            return
        for cid in self.channels:
            p = "/SwitchableOutput/%d/Settings/StartupState" % cid
            if self.service[p] != self._start_state:
                self.service[p] = self._start_state

    def _apply_node_name(self, cid, raw):
        name = bytes(raw).decode("utf-8", "replace")
        local = self._setting("name_%d" % cid, "") or ""
        first = cid not in self._node_names
        self._node_names[cid] = name
        if not name and local and first and _node_name_bytes(local) is not None:
            # Knoten noch ohne Namen (neue Firmware, Werksreset): den bisher
            # nur am GX gespeicherten Namen einmal in den Knoten schreiben.
            self._send_config(OP_SET_NAME, cid, _node_name_bytes(local))
            return
        if self.service is None or cid not in self.channels:
            return
        p = "/SwitchableOutput/%d/Settings/CustomName" % cid
        if self.service[p] != name:
            self.service[p] = name
            self._store("name_%d" % cid, name)

    def on_config_reply(self, payload):
        """Antwort auf Op 4..7: Werte des Knotens ins GUI, auch nach Ablehnung."""
        if len(payload) < 7 or not self._private_supported():
            return
        if int.from_bytes(payload[:2], "little") != self._vendor() or payload[2] != 1:
            return
        op, cid = payload[3] & 0x7F, payload[4]
        key = (op, cid if op in CHANNEL_OPS else 0)
        pending = self._cfg_pending.get(key)
        if not payload[3] & 0x80 or not pending or payload[5] != pending[0]:
            return
        self._cfg_pending.pop(key)
        if payload[6] != 0:
            log.info("Adresse %d: Konfiguration Op %d Kanal %d abgelehnt (%d)",
                     self.src, op, cid, payload[6])
        if op <= OP_SET_CONFIG and len(payload) >= 14:
            flags, low, trip, hw = struct.unpack_from("<BHHH", payload, 7)
            self._config[cid] = {"flags": flags, "low": low, "trip": trip, "hw": hw}
            self._apply_hw_trip(hw)
            if self.service is None or cid not in self.channels:
                return
            p = "/SwitchableOutput/%d/" % cid
            ctype = OUTPUT_TYPE_TOGGLE if flags & CFG_ON_OFF else OUTPUT_TYPE_DIMMABLE
            if self._is_relay(cid):
                ctype = OUTPUT_TYPE_TOGGLE
            self.channels[cid]["type"] = ctype
            if self.service[p + "Settings/Type"] != ctype:
                self.service[p + "Settings/Type"] = ctype
            # Ein Feld statt zwei: DimMode waehlt Ein/Aus, linear oder CIE,
            # Type folgt daraus. Mit nur einem gueltigen Typ zeigt gui-v2 den
            # Typ als Text und bietet keine Auswahl an.
            self.service[p + "Settings/ValidTypes"] = 1 << ctype
            self.service[p + "Settings/DimMode"] = DIM_MODE_OFF if flags & CFG_ON_OFF else \
                DIM_MODE_LINEAR if flags & CFG_LINEAR else DIM_MODE_OPTICAL
            self.service[p + "Settings/FuseRating"] = trip / 1000.0
        elif op in (OP_GET_HW_TRIP, OP_SET_HW_TRIP) and len(payload) >= 9:
            self._apply_hw_trip(struct.unpack_from("<H", payload, 7)[0])
        elif op in (OP_GET_NAME, OP_SET_NAME) and cid < 4 and len(payload) <= 7 + NODE_NAME_MAX:
            # Aeltere Firmware kennt Op 8 nicht (INVALID): dann bleibt der
            # Name wie bisher nur am GX.
            if payload[6] == 0 or cid in self._node_names:
                self._apply_node_name(cid, payload[7:])
        elif op in (OP_GET_START, OP_SET_START) and len(payload) >= 8 and \
                (payload[6] == 0 or self._start_state is not None) and payload[7] <= 1:
            self._apply_start(payload[7])

    def _apply_hw_trip(self, ma):
        self._hw_trip = ma
        if self.service is not None:
            self.service["/Settings/HardwareTripCurrent"] = ma / 1000.0
            hp = "/SwitchableOutput/%s/Settings/FuseRating" % HW_TRIP_OUTPUT
            if hp in self.service:
                self.service[hp] = ma / 1000.0

    def _config_tick(self, now):
        for key, (seq, started) in list(self._cfg_pending.items()):
            if now - started >= 3.0:
                self._cfg_pending.pop(key)
                # Abgelehnt oder verloren: Anzeige wieder auf den Stand des Knotens.
                self._cfg_poll_at = 0.0
        if not self._private_supported() or not self.iface.claimed or \
                now - self._cfg_poll_at < CONFIG_POLL_SECONDS:
            return
        self._cfg_poll_at = now
        for cid in sorted(self.channels):
            self._send_config(OP_GET_CONFIG, cid)
            self._send_config(OP_GET_NAME, cid)
        self._send_config(OP_GET_HW_TRIP, 0)
        self._send_config(OP_GET_START, 0)

    def _on_reset_fault(self, path, value):
        try:
            cid = int(path.split("/")[2])
            if int(value) != 1 or cid not in self.channels:
                return False
        except (ValueError, TypeError, IndexError):
            return False
        pending = self._private_pending.get(cid)
        if pending and pending[0] == 1:
            return False
        if not self._send_private(cid, 1):
            return False
        self.service["/SwitchableOutput/%d/ResetFaultResult" % cid] = None
        return True  # Pending action, not an assertion that the fault was cleared.

    def on_private_reply(self, payload):
        if len(payload) != 8 or not self._private_supported():
            return
        vendor = ((self.name64 >> 21) & 2047) | 0x1800 | (((self.name64 >> 60) & 7) << 13)
        if int.from_bytes(payload[:2], "little") != vendor or payload[2] != 1:
            return
        cid = payload[4]
        pending = self._private_pending.get(cid)
        if not pending or payload[3] != (pending[0] | 128) or payload[5] != pending[1] or payload[6] > 4:
            return
        self._private_pending.pop(cid)
        if self.service is None or cid not in self.channels:
            return
        p = "/SwitchableOutput/%d/" % cid
        self.service[p + "Faults"] = payload[7]
        if pending[0] == 1:
            self.service[p + "Settings/ResetFault"] = 0
            self.service[p + "ResetFaultResult"] = payload[6]

    def private_tick(self, now):
        if self.service is None:
            return
        for cid, (op, seq, started) in list(self._private_pending.items()):
            if now - started >= 3.0:
                self._private_pending.pop(cid)
                p = "/SwitchableOutput/%d/" % cid
                self.service[p + "Faults"] = None
                if op == 1:
                    self.service[p + "Settings/ResetFault"] = 0
                    self.service[p + "ResetFaultResult"] = -1
        self._config_tick(now)
        # Der Name kann sich auch am Knoten aendern (BLE-App, anderes
        # Geraet am Bus). 126998 sendet er nur auf Anfrage, also nachfragen.
        if self.iface.claimed and now - self._name_poll_at >= NAME_POLL_SECONDS:
            self._name_poll_at = now
            self.iface.send(n2k.PGN_ISO_REQUEST,
                            n2k.PGN_CONFIGURATION_INFO.to_bytes(4, "little")[:3],
                            priority=6, dst=self.src)
        if self._private_supported() and now - self._private_poll_at >= 2.0:
            self._private_poll_at = now
            for cid in self.channels:
                if cid not in self._private_pending:
                    self._send_private(cid, 3)

    def _on_setting(self, path, value):
        """Reine GX-Einstellung: nicht zum Knoten schicken, aber merken.

        Ausnahme: Kanalnamen eines Knotens, der sie selbst speichert."""
        if path.endswith("/Settings/CustomName") and self._private_supported() and \
                int(path.strip("/").split("/")[1]) in self._node_names:
            return self._on_node_name_write(path, value)
        key = self._skeys.get(path)
        if key:
            self._store(key, value)
        return True

    def _on_type(self, path, value):
        """Umschalten zwischen Regler und Ein/Aus-Schalter.

        Beim Wechsel auf Ein/Aus merken wir uns den Dimmwert und geben ihn
        beim Zurueckwechseln wieder her - sonst waere ein kurzer Blick auf
        den Schaltbetrieb genug, um die eingestellte Helligkeit zu
        verlieren.
        """
        ctype = int(value)
        if not (1 << ctype) & VALID_TYPES:
            log.info("Typ %d wird nicht unterstuetzt", ctype)
            return False

        try:
            cid = int(path.strip("/").split("/")[1])
        except (IndexError, ValueError):
            return False
        ch = self.channels.get(cid)
        if ch is None:
            return False

        if self._is_relay(cid) and ctype != OUTPUT_TYPE_TOGGLE:
            return False

        # Knoten mit eigener Kanalfunktion: dort umschalten, die Antwort
        # setzt Typ und Anzeige. Die Firmware behaelt LAST selbst.
        if self._private_supported():
            cfg = self._config.get(cid)
            if cfg is None:
                return False
            flags = cfg["flags"] | CFG_ON_OFF if ctype == OUTPUT_TYPE_TOGGLE \
                else cfg["flags"] & ~CFG_ON_OFF
            return self._send_set_config(cid, flags, cfg["low"], cfg["trip"])

        before = ch.get("type")
        ch["type"] = ctype
        self._store("type_%d" % cid, ctype)
        log.info("Adresse %d, Kanal %d: Typ %s -> %s", self.src, cid,
                 "Ein/Aus" if before == OUTPUT_TYPE_TOGGLE else "Dimmer",
                 "Ein/Aus" if ctype == OUTPUT_TYPE_TOGGLE else "Dimmer")

        if ctype == OUTPUT_TYPE_TOGGLE and before != OUTPUT_TYPE_TOGGLE:
            self._dim_before_toggle[cid] = ch["duty"]
            if ch["state"]:
                self._send_command(cid, duty=100)
        elif ctype == OUTPUT_TYPE_DIMMABLE and before == OUTPUT_TYPE_TOGGLE:
            old_duty = self._dim_before_toggle.pop(cid, None)
            if old_duty is not None and ch["state"]:
                self._send_command(cid, duty=old_duty)
        return True

    def _on_custom_name(self, path, value):
        """Namen bis in den Knoten durchschreiben (126208 -> 126998).

        Hinweis aus der Praxis: manche Knoten weisen einen leeren Namen
        ab, weil ein leeres Feld am GX nicht mehr editierbar ist.
        """
        if not self.args.write_name or not value:
            return True
        # Antwort des Knotens bald nachfragen: so steht nach einer
        # Ablehnung wieder sein Name im GUI.
        self._name_poll_at = time.monotonic() - NAME_POLL_SECONDS + 1.0
        text = str(value).encode("ascii", "replace")[:70]
        payload = bytearray([0x01])
        payload += n2k.PGN_CONFIGURATION_INFO.to_bytes(4, "little")[:3]
        payload += bytes([0xF8, 0x01, 0x01, len(text) + 2, 0x01]) + text
        self.iface.send(n2k.PGN_GROUP_FUNCTION, bytes(payload),
                        priority=3, dst=self.src)
        return True

    # -- Abbau -----------------------------------------------------------
    def destroy(self):
        """Dienst vom D-Bus nehmen.

        velib_python hat je nach Alter unterschiedliche Wege dafuer. Wir
        probieren sie der Reihe nach - schlaegt alles fehl, bleibt der Name
        belegt, und das faellt beim naechsten Registrieren laut auf statt
        still.
        """
        if self.service is None and self.dc_service is None:
            return
        for svc in (self.service, self.dc_service):
            if svc is None:
                continue
            for meth in ("unregister", "__del__"):
                fn = getattr(svc, meth, None)
                if fn is None:
                    continue
                try:
                    fn()
                    break
                except Exception as e:
                    log.debug("%s() ging nicht: %s", meth, e)
        self._store("energy", round(self.energy_kwh, 4))
        self.service = None
        self.dc_service = None
        self._private_pending.clear()
        # Verbindungen mit schliessen, sonst sammeln sich Sockets an,
        # solange Knoten kommen und gehen.
        close_bus(self._svc_bus)
        close_bus(self._dc_bus)
        self._svc_bus = None
        self._dc_bus = None
        log.info("Knoten %016X abgemeldet", self.name64)


# ==========================================================================
class Driver(object):
    def __init__(self, args):
        self.args = args
        self.bus = dbus.SystemBus() if args.system_bus else dbus.SessionBus()
        self.nodes = {}                 # NAME -> DimmerNode
        self.addr2name = {}             # Quelladresse -> NAME
        self.pending_info = {}

        self.iface = n2k.N2kInterface(channel=args.channel,
                                      preferred_address=args.address)
        self.iface.add_handler(self.on_message)
        self.iface.start()

        GLib.io_add_watch(self.iface.fileno(), GLib.PRIORITY_DEFAULT,
                          GLib.IO_IN, self._on_can_readable)
        GLib.timeout_add(200, self._tick)
        GLib.timeout_add_seconds(10, self._scan)

    # -- Ereignisse ------------------------------------------------------
    def _on_can_readable(self, fd, condition):
        try:
            self.iface.read_ready()
        except Exception:
            log.exception("Fehler beim CAN-Lesen")
        return True

    def _tick(self):
        try:
            self.iface.tick()
        except Exception:
            log.exception("Fehler in der CAN-Schicht")

        now = time.monotonic()

        # Jeder Knoten in seinem eigenen try. Lag die Schleife in einem
        # gemeinsamen, brach ein einziger werfender Knoten den ganzen
        # Durchlauf ab - alle dahinter kamen nie an die Reihe.
        for node in list(self.nodes.values()):
            try:
                # Sammelfenster abgelaufen -> Dienst mit allen Kanaelen
                if node.discovering and node.discovery_done():
                    node.finish_discovery()
                elif not node.discovering:
                    node.integrate_energy(now)
                    node.private_tick(now)
            except Exception:
                log.exception("Fehler bei Knoten %016X", node.name64)

        for name64 in [k for k, v in self.nodes.items()
                       if now - v.last_seen > NODE_TIMEOUT]:
            try:
                self.nodes.pop(name64).destroy()
                self.addr2name = {a: n for a, n in self.addr2name.items()
                                  if n != name64}
            except Exception:
                log.exception("Fehler beim Abmelden von %016X", name64)
        return True

    def _scan(self):
        """Wer ist da? Ein globaler Request auf 60928 holt alle Knoten aus
        der Reserve, auch die, die gerade nichts zu melden haben."""
        if self.iface.claimed:
            self.iface.send(n2k.PGN_ISO_REQUEST,
                            n2k.PGN_ISO_ADDRESS_CLAIM.to_bytes(4, "little")[:3],
                            priority=6, dst=n2k.ADDR_GLOBAL)
        return True

    def _request(self, pgn, dst):
        self.iface.send(n2k.PGN_ISO_REQUEST, pgn.to_bytes(4, "little")[:3],
                        priority=6, dst=dst)

    # -- Busverkehr ------------------------------------------------------
    def on_message(self, pgn, src, dst, priority, payload):
        if src == self.iface.address:
            return

        if pgn == n2k.PGN_ISO_ADDRESS_CLAIM:
            d = n2k.decode_address_claim(payload)
            if d:
                self.addr2name[src] = d["name"]
                node = self.nodes.get(d["name"])
                if node:
                    node.set_address(src)
            return

        name64 = self.addr2name.get(src)

        if pgn == n2k.PGN_BINARY_STATUS:
            node = self.nodes.get(name64) if name64 is not None else None
            d = n2k.decode_binary_status(payload)
            if node is not None and d:
                node.on_binary_status(d)
            return

        if pgn == n2k.PGN_LOAD_CONTROLLER:
            d = n2k.decode_load_controller(payload)
            if not d:
                return
            if name64 is None:
                # Wir kennen den Absender noch nicht - erst den NAME holen,
                # der ist unser stabiler Schluessel.
                self._request(n2k.PGN_ISO_ADDRESS_CLAIM, src)
                return
            node = self.nodes.get(name64)
            if node is None:
                if self.args.only and src not in self.args.only:
                    return
                node = DimmerNode(self.bus, self.iface, src, name64, self.args)
                self.nodes[name64] = node
                log.info("Adresse %d gefunden, sammle %.0f s lang die "
                         "Kanaele ein", src, DISCOVERY_SECONDS)
                # Waehrend des Sammelns kommen auch Name und Modell rein,
                # dann steht beim Registrieren schon alles richtig da.
                self._request(n2k.PGN_PRODUCT_INFORMATION, src)
                self._request(n2k.PGN_CONFIGURATION_INFO, src)
            else:
                node.set_address(src)
            node.on_load_report(d)
            return

        if name64 is None or name64 not in self.nodes:
            return
        node = self.nodes[name64]

        if pgn == 61184:
            if dst == self.iface.address:
                node.on_private_reply(payload)
        elif pgn == n2k.PGN_PROPRIETARY_FAST:
            if dst == self.iface.address:
                node.on_config_reply(payload)
        elif pgn == n2k.PGN_LOAD_MEASUREMENT:
            d = n2k.decode_load_measurement(payload)
            if d:
                node.on_measurement(d)
        elif pgn == n2k.PGN_PRODUCT_INFORMATION:
            d = n2k.decode_product_information(payload)
            if d:
                node.on_product_information(d)
        elif pgn == n2k.PGN_CONFIGURATION_INFO:
            node.on_configuration_info(n2k.decode_configuration_info(payload))


# ==========================================================================
def parse_relay_channel(value):
    try:
        name, channel = value.split(":")
        result = (int(name, 16), int(channel))
        if not (0 <= result[0] < 2**64 and 0 <= result[1] < 28):
            raise ValueError()
        return result
    except ValueError:
        raise argparse.ArgumentTypeError("expected 64-bit NAME in hex:channel (0..27)")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--channel", default="can0",
                   help="SocketCAN-Schnittstelle (default: can0)")
    p.add_argument("--address", type=int, default=200,
                   help="Wunschadresse des Treibers auf dem Bus (default: 200)")
    p.add_argument("--base-instance", type=int, default=50,
                   help="Start-DeviceInstance, wenn localsettings noch keine "
                        "vergeben hat (default: 50)")
    p.add_argument("--service-class", choices=["switch", "dcload", "both"],
                   default="switch",
                   help="switch: nur Switch-Panel der neuen Oberflaeche. "
                        "dcload: ein einziger Dienst, der zusaetzlich in der "
                        "Geraeteliste der klassischen Oberflaeche steht. "
                        "both: zwei Dienste, sicherste Variante.")
    p.add_argument("--group", default="NMEA 2000",
                   help="Gruppenname; gleiche Gruppe = eine Karte im GUI")
    p.add_argument("--relay-channel", type=parse_relay_channel, action="append", default=[],
                   help="Hardware-Relais als NAME_HEX:KANAL markieren; mehrfach angebbar")
    p.add_argument("--only", type=int, action="append",
                   help="nur diese Quelladressen bedienen, mehrfach angebbar")
    p.add_argument("--write-name", action="store_true", default=True,
                   help="/CustomName per 126208 in den Knoten schreiben "
                        "(Installation Description #1); Standard")
    p.add_argument("--no-write-name", dest="write_name", action="store_false",
                   help="im GUI geaenderte Namen nicht in den Knoten schreiben")
    p.add_argument("--session-bus", dest="system_bus", action="store_false",
                   help="zum Testen auf dem Session-Bus laufen")
    p.add_argument("-d", "--debug", action="store_true")
    p.set_defaults(system_bus=True)
    args = p.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s")

    DBusGMainLoop(set_as_default=True)
    Driver(args)
    log.info("dbus-n2k-dimmer %s laeuft auf %s", VERSION, args.channel)
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()
