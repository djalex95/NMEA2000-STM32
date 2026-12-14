#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NMEA-2000-Schicht fuer den Venus-OS-Treiber.

Bewusst ohne python-can: Venus OS bringt python-can nicht mit, aber der
Kernel kann SocketCAN und Python spricht AF_CAN von Haus aus. Das hier
ist also reines stdlib.

Was drin ist:
  * 29-Bit-CAN-ID kodieren/dekodieren (ISO 11783 / J1939)
  * Fast Packet senden und empfangen
  * ISO Address Claim, damit der Treiber eine eigene, gueltige
    Quelladresse auf dem Bus hat - ohne die darf er keine adressierten
    Nachrichten schicken
  * PGN 127500 dekodieren, PGN 126208 Command auf 127500 kodieren

WICHTIG: Die PGN-Feldlayouts stammen aus der offenen Canboat-Datenbank,
nicht aus der lizenzierten NMEA-2000-Spezifikation.
"""

import errno
import logging
import os
import socket
import struct
import time

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------
# Konstanten
# --------------------------------------------------------------------------
ADDR_GLOBAL = 0xFF
ADDR_NULL   = 0xFE

PGN_ISO_ACK             = 59392
PGN_ISO_REQUEST         = 59904
PGN_ISO_ADDRESS_CLAIM   = 60928
PGN_GROUP_FUNCTION      = 126208
PGN_PGN_LIST            = 126464
PGN_HEARTBEAT           = 126993
PGN_PRODUCT_INFORMATION = 126996
PGN_CONFIGURATION_INFO  = 126998
PGN_LOAD_CONTROLLER     = 127500
PGN_BINARY_STATUS       = 127501   # Binary Switch Bank Status: 2 Bit je Kanal, 2 = Error
# Herstellereigenes Single Frame dieses Projekts (siehe n2k_config.h der
# Firmware). Fuer "Strom je Schaltausgang" gibt es keine passende
# Standard-PGN - 127500 hat kein Stromfeld, 127506/127751 messen einen
# DC-Zweig statt eines einzelnen Kanals.
PGN_LOAD_MEASUREMENT    = 65280
PGN_PROPRIETARY_FAST    = 126720   # adressiert, immer Fast Packet
OWN_MANUFACTURER_CODE   = 2042

FASTPACKET_PGNS = {
    PGN_GROUP_FUNCTION, PGN_PGN_LIST,
    PGN_PRODUCT_INFORMATION, PGN_CONFIGURATION_INFO, PGN_PROPRIETARY_FAST,
    130330, 130561, 130562, 130563, 130564, 130565, 130566,
}

# PGN 127500, Byte 2
LOAD_STATE_OFF  = 0
LOAD_STATE_ON   = 2

# 126208 Command, Feldindizes von 127500 (1-basiert)
LOAD_FIELD_CONNECTION = 2
LOAD_FIELD_STATE      = 3
LOAD_FIELD_DUTY       = 6

# SocketCAN
CAN_RAW      = 1
CAN_EFF_FLAG = 0x80000000
CAN_EFF_MASK = 0x1FFFFFFF
CAN_FRAME_FMT = "=IB3x8s"


# --------------------------------------------------------------------------
# CAN-ID
# --------------------------------------------------------------------------
def pgn_is_pdu1(pgn):
    """PDU1 = adressierbar. PF < 240."""
    return ((pgn >> 8) & 0xFF) < 240


def encode_id(pgn, priority, src, dst=ADDR_GLOBAL):
    pf = (pgn >> 8) & 0xFF
    if pf < 240:                       # PDU1: PS ist die Zieladresse
        pgn_field = (pgn & 0x1FF00) | (dst & 0xFF)
    else:                              # PDU2: reiner Broadcast
        pgn_field = pgn & 0x3FFFF
    return ((priority & 0x07) << 26) | ((pgn_field & 0x3FFFF) << 8) | (src & 0xFF)


def decode_id(cid):
    src = cid & 0xFF
    pri = (cid >> 26) & 0x07
    pf  = (cid >> 16) & 0xFF
    ps  = (cid >> 8) & 0xFF
    dp  = (cid >> 24) & 0x03
    if pf < 240:
        return ((dp << 16) | (pf << 8)), pri, src, ps
    return ((dp << 16) | (pf << 8) | ps), pri, src, ADDR_GLOBAL


# --------------------------------------------------------------------------
# Fast Packet
# --------------------------------------------------------------------------
class FastPacket(object):
    """Setzt Fast-Packet-Nachrichten wieder zusammen.

    Ein Slot je (PGN, Quelle, Ziel, Sequenz). Bricht ab, sobald der Framezaehler nicht
    lueckenlos hochzaehlt - lieber nichts liefern als Bruchstuecke.
    """

    TIMEOUT = 0.75

    def __init__(self):
        self.slots = {}

    def feed(self, pgn, src, data, now=None, dst=ADDR_GLOBAL):
        if not data or len(data) > 8:
            return None
        now = now if now is not None else time.monotonic()
        self.expire(now)
        b0 = data[0]
        key = (pgn, src, dst, b0 >> 5)

        if (b0 & 0x1F) == 0:
            if len(data) < 2:
                return None
            total = data[1]
            self.slots.pop(key, None)
            if not 1 <= total <= 223 or len(data) < 2 + min(6, total):
                return None
            buf = bytearray(data[2:2 + total])
            if len(buf) >= total:
                self.slots.pop(key, None)
                return bytes(buf[:total])
            if len(self.slots) >= 64:
                return None
            self.slots[key] = [total, buf, b0, now]
            return None

        slot = self.slots.get(key)
        if slot is None:
            return None
        total, buf, last, t0 = slot
        if now - t0 > self.TIMEOUT or ((last + 1) & 0xFF) != b0:
            del self.slots[key]
            return None
        need = total - len(buf)
        if len(data) < 1 + min(7, need):
            del self.slots[key]
            return None
        buf += data[1:1 + min(7, need)]
        slot[2] = b0
        slot[3] = now
        if len(buf) >= total:
            del self.slots[key]
            return bytes(buf[:total])
        return None

    def expire(self, now=None):
        now = now if now is not None else time.monotonic()
        for key in [k for k, v in self.slots.items() if now - v[3] > self.TIMEOUT]:
            del self.slots[key]


def fastpacket_frames(payload, seq):
    """Zerlegt eine Nutzlast in 8-Byte-CAN-Frames."""
    if not 1 <= len(payload) <= 223:
        raise ValueError("Fast Packet payload must contain 1..223 bytes")
    out = []
    seq = (seq & 0x07) << 5
    first = bytes([seq, len(payload)]) + payload[:6]
    out.append(first.ljust(8, b"\xff"))
    off, idx = 6, 1
    while off < len(payload):
        chunk = payload[off:off + 7]
        out.append((bytes([seq | idx]) + chunk).ljust(8, b"\xff"))
        off += 7
        idx += 1
    return out


# --------------------------------------------------------------------------
# PGN-Codecs
# --------------------------------------------------------------------------
def decode_load_controller(p):
    """PGN 127500, 8 Byte.

    Byte 0 Sequence ID | 1 Connection ID | 2 State | 3 Status
    Byte 4 Operational Status | 5 PWM Duty in Prozent | 6 TimeON | 7 TimeOFF
    """
    if len(p) < 8:
        return None
    return {
        "connection": p[1],
        "state": p[2],
        "status": p[3],
        "duty": p[5],
    }


def decode_binary_status(p):
    """PGN 127501: Bank-Instanz und Zustand je Anzeiger (0 aus, 1 ein, 2 Fehler, 3 n/a)."""
    if len(p) < 2:
        return None
    states = []
    for byte in p[1:8]:
        for k in range(4):
            states.append((byte >> (2 * k)) & 3)
    return {"instance": p[0], "states": states}


def encode_command_127500(connection, state=None, duty=None):
    """126208 Command Group Function auf 127500.

    Byte 4: Low-Nibble = Priority Setting. 8 = unveraendert lassen.
    Der Cerbo schickt hier 0xFF, wir 0xF8 - beides akzeptiert der Knoten.
    """
    params = [(LOAD_FIELD_CONNECTION, connection & 0xFF)]
    if state is not None:
        params.append((LOAD_FIELD_STATE, state & 0xFF))
    if duty is not None:
        params.append((LOAD_FIELD_DUTY, max(0, min(100, int(duty)))))

    out = bytearray([0x01])
    out += struct.pack("<I", PGN_LOAD_CONTROLLER)[:3]
    out.append(0xF8)
    out.append(len(params))
    for idx, val in params:
        out.append(idx)
        out.append(val)
    return bytes(out)


def decode_load_measurement(p, expect_mfr=OWN_MANUFACTURER_CODE):
    """PGN 65280, herstellereigen.

    Byte 0..1  Manufacturer Code (11 Bit) | Reserved (2) | Industry (3)
    Byte 2     Connection ID
    Byte 3..4  Strom in mA, uint16 LE, 0xFFFF = nicht verfuegbar
    Byte 5..6  Spannung in 10 mV, uint16 LE, 0xFFFF = nicht verfuegbar

    Gibt None zurueck, wenn der Manufacturer Code nicht passt - im selben
    PGN-Bereich senden andere Hersteller voellig anderes.
    """
    if len(p) < 8:
        return None
    hdr = p[0] | (p[1] << 8)
    if (hdr & 0x7FF) != expect_mfr:
        return None
    ma = p[3] | (p[4] << 8)
    mv = p[5] | (p[6] << 8)
    return {
        "connection": p[2],
        "current": None if ma == 0xFFFF else ma / 1000.0,
        "voltage": None if mv == 0xFFFF else mv / 100.0,
    }


def decode_address_claim(p):
    if len(p) < 8:
        return None
    v = int.from_bytes(p[:8], "little")
    return {
        "name": v,
        "unique": v & 0x1FFFFF,
        "mfr": (v >> 21) & 0x7FF,
        "function": (v >> 40) & 0xFF,
        "cls": (v >> 49) & 0x7F,
        "industry": (v >> 60) & 0x07,
    }


def _str_lau(p, o):
    """STRING_LAU: [Laenge inkl. sich selbst und Typbyte][Typ][Zeichen]."""
    if o + 2 > len(p):
        return None, o
    ln = p[o]
    if ln < 2 or o + ln > len(p):
        return None, o
    raw = p[o + 2:o + ln]
    if p[o + 1] == 0:                       # UCS-2
        return raw[::2].decode("latin-1", "replace").strip("\x00"), o + ln
    return raw.decode("latin-1", "replace").strip("\x00"), o + ln


def decode_product_information(p):
    if len(p) < 10:
        return None
    d = {"n2k_version": struct.unpack_from("<H", p, 0)[0],
         "product_code": struct.unpack_from("<H", p, 2)[0]}
    # 4 Felder a 32 Byte, mit 0xFF, 0x00 oder Leerzeichen aufgefuellt (NUL killt den D-Bus)
    fields = []
    for i in range(4):
        o = 4 + i * 32
        raw = p[o:o + 32]
        fields.append(raw.split(b"\xff")[0].split(b"\x00")[0].decode("latin-1", "replace").strip())
    d["model_id"], d["sw_version"], d["model_version"], d["serial"] = fields
    return d


def decode_configuration_info(p):
    out, o = [], 0
    for _ in range(3):
        txt, o2 = _str_lau(p, o)
        if txt is None:
            break
        out.append(txt)
        o = o2
    return out


# --------------------------------------------------------------------------
# Knoten auf dem Bus
# --------------------------------------------------------------------------
class N2kInterface(object):
    """Eigene Adresse auf dem Bus, RX-Verteilung, TX mit Fast Packet.

    Der Treiber ist ein vollwertiger Teilnehmer, kein stiller Mithoerer:
    ohne beanspruchte Adresse duerfen wir keine Command Group Function
    verschicken, und ein Knoten, der ohne Claim sendet, ist auf einem
    NMEA-2000-Bus schlicht falsch.
    """

    CLAIM_TIMEOUT = 0.25

    def __init__(self, channel="can0", preferred_address=200,
                 unique_number=None, manufacturer_code=2042):
        self.channel = channel
        self.address = preferred_address & 0xFF
        self._preferred = self.address
        self._claimed = False
        self._claim_started = 0.0
        self._tried = set()
        self._seq = 0
        self._fp = FastPacket()
        self._handlers = []

        uniq = unique_number if unique_number is not None else _machine_unique()
        self.name = self._build_name(uniq, manufacturer_code)

        self.sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, CAN_RAW)
        self.sock.bind((channel,))
        self.sock.setblocking(False)

    # -- NAME ------------------------------------------------------------
    @staticmethod
    def _build_name(unique, mfr):
        """64-Bit NAME. Class 130 = Internetwork Device, Function 130 =
        Gateway - das ist der Treiber tatsaechlich: eine Bruecke zwischen
        D-Bus und CAN."""
        v = (unique & 0x1FFFFF)
        v |= (mfr & 0x7FF) << 21
        v |= 0 << 32                    # Device Instance Lower
        v |= 0 << 35                    # Device Instance Upper
        v |= 130 << 40                  # Device Function: Gateway
        v |= 0 << 48                    # spare
        v |= 25 << 49                   # Device Class: Internetwork Device
        v |= 0 << 56                    # System Instance
        v |= 4 << 60                    # Industry Group: Marine
        v |= 1 << 63                    # arbitrary address capable
        return v

    # -- Senden ----------------------------------------------------------
    def _raw_send(self, can_id, data):
        frame = struct.pack(CAN_FRAME_FMT, can_id | CAN_EFF_FLAG,
                            len(data), bytes(data).ljust(8, b"\x00"))
        try:
            self.sock.send(frame)
            return True
        except OSError as e:
            if e.errno in (errno.ENOBUFS, errno.EAGAIN):
                log.warning("CAN-Sendepuffer voll, Frame verworfen")
            else:
                log.error("CAN-Sendefehler: %s", e)
            return False

    def send(self, pgn, payload, priority=6, dst=ADDR_GLOBAL, force=False):
        if not self._claimed and not force:
            log.debug("noch keine Adresse, %s nicht gesendet", pgn)
            return False
        cid = encode_id(pgn, priority, self.address, dst)
        if len(payload) <= 8 and pgn not in FASTPACKET_PGNS:
            return self._raw_send(cid, payload)
        self._seq = (self._seq + 1) & 0x07
        ok = True
        for f in fastpacket_frames(payload, self._seq):
            ok = self._raw_send(cid, f) and ok
        return ok

    # -- Address Claim ---------------------------------------------------
    def start(self):
        self._claimed = False
        self._tried = set()
        self._send_claim()

    def _send_claim(self):
        self._claim_started = time.monotonic()
        self._tried.add(self.address)
        self._raw_send(encode_id(PGN_ISO_ADDRESS_CLAIM, 6, self.address,
                                 ADDR_GLOBAL),
                       self.name.to_bytes(8, "little"))

    def _next_address(self):
        for a in list(range(self._preferred, 252)) + list(range(0, self._preferred)):
            if a not in self._tried:
                return a
        return None

    def tick(self):
        """Regelmaessig aufrufen. Schliesst den Claim ab."""
        self._fp.expire()
        if not self._claimed and \
                time.monotonic() - self._claim_started >= self.CLAIM_TIMEOUT:
            self._claimed = True
            log.info("Adresse %d beansprucht (NAME 0x%016X)",
                     self.address, self.name)

    @property
    def claimed(self):
        return self._claimed

    # -- Empfangen -------------------------------------------------------
    def add_handler(self, fn):
        """fn(pgn, src, dst, priority, payload)"""
        self._handlers.append(fn)

    def fileno(self):
        return self.sock.fileno()

    def read_ready(self):
        """Alles lesen, was im Socket liegt. Aus dem GLib-Watch aufrufen."""
        while True:
            try:
                frame = self.sock.recv(16)
            except BlockingIOError:
                return
            except OSError as e:
                if e.errno == errno.EAGAIN:
                    return
                log.error("CAN-Lesefehler: %s", e)
                return
            if len(frame) < 16:
                return
            cid, dlc, data = struct.unpack(CAN_FRAME_FMT, frame)
            if not cid & CAN_EFF_FLAG or cid & 0x60000000 or dlc > 8:
                continue
            self._dispatch(cid & CAN_EFF_MASK, data[:dlc])

    def _dispatch(self, cid, data):
        pgn, pri, src, dst = decode_id(cid)

        if pgn in FASTPACKET_PGNS:
            payload = self._fp.feed(pgn, src, data, dst=dst)
            if payload is None:
                return
        else:
            payload = bytes(data)

        # -- eigene Pflichten zuerst, danach trotzdem weiterreichen:
        #    der Treiber braucht die Claims, um Adressen auf NAMEs
        #    abzubilden.
        if pgn == PGN_ISO_ADDRESS_CLAIM:
            self._on_claim(src, payload)
        if pgn == PGN_ISO_REQUEST and len(payload) >= 3:
            req = payload[0] | (payload[1] << 8) | (payload[2] << 16)
            if req == PGN_ISO_ADDRESS_CLAIM and dst in (self.address, ADDR_GLOBAL):
                self._raw_send(
                    encode_id(PGN_ISO_ADDRESS_CLAIM, 6, self.address, ADDR_GLOBAL),
                    self.name.to_bytes(8, "little"))

        for fn in self._handlers:
            try:
                fn(pgn, src, dst, pri, payload)
            except Exception:
                log.exception("Handler fuer PGN %s hat geworfen", pgn)

    def _on_claim(self, src, payload):
        if src != self.address or len(payload) < 8:
            return
        other = int.from_bytes(payload[:8], "little")
        if other == self.name:
            return
        if other < self.name:
            # Der kleinere NAME gewinnt - wir muessen ausweichen.
            nxt = self._next_address()
            if nxt is None:
                log.error("keine freie Adresse mehr, Treiber bleibt stumm")
                self.address = ADDR_NULL
                self._claimed = False
                return
            log.warning("Adresse %d ist vergeben, weiche auf %d aus",
                        self.address, nxt)
            self.address = nxt
            self._claimed = False
            self._send_claim()
        else:
            # Wir gewinnen: Claim wiederholen, damit der andere weicht.
            self._send_claim()


def _machine_unique():
    """21-Bit-Eindeutigkeit aus der Maschinen-ID des GX."""
    for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            with open(path, "r") as f:
                return int(f.read().strip()[:8], 16) & 0x1FFFFF
        except (OSError, ValueError):
            continue
    return os.getpid() & 0x1FFFFF
