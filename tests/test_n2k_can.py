#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests der NMEA-2000-Schicht des Treibers. Laeuft ohne CAN-Hardware,
ohne D-Bus und ohne Venus OS - nur stdlib.

    python3 test_n2k_can.py
"""

import struct
import sys

import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import n2k_can as n2k  # noqa: E402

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


# --------------------------------------------------------------------------
section("CAN-ID")

# Gegen die Werte, die der Firmware-Test schon abgesichert hat.
eq(n2k.encode_id(60928, 6, 0x15, 0xFF), 0x18EEFF15, "60928 -> ID")
eq(n2k.encode_id(59904, 6, 0x15, 0x21), 0x18EA2115, "59904 an 0x21 -> ID")
eq(n2k.encode_id(126993, 7, 0x15, 0xFF), 0x1DF01115, "126993 -> ID")
eq(n2k.encode_id(127500, 3, 0x0E, 0xFF), 0x0DF20C0E, "127500 -> ID")
eq(n2k.encode_id(130561, 7, 0x15, 0xFF), 0x1DFE0115, "130561 -> ID")

for pgn in (59392, 59904, 60928, 126208, 126993, 126996, 127500, 130561):
    cid = n2k.encode_id(pgn, 6, 0x2A, 0x33)
    back, pri, src, dst = n2k.decode_id(cid)
    eq(back, pgn, "Rundlauf PGN %d" % pgn)
    eq(pri, 6, "Rundlauf Prio")
    eq(src, 0x2A, "Rundlauf Quelle")
    eq(dst, 0x33 if n2k.pgn_is_pdu1(pgn) else 0xFF, "Rundlauf Ziel")
    check(cid >> 29 == 0, "ID passt in 29 Bit")

check(n2k.pgn_is_pdu1(59904), "59904 ist PDU1")
check(not n2k.pgn_is_pdu1(127500), "127500 ist PDU2")

# --------------------------------------------------------------------------
section("PGN 127500 dekodieren")

# Referenzframe eines Carling/Maretron-mPower-Moduls, Canboat-Issue #366.
ref = bytes.fromhex("ff0b0200006400 00")
d = n2k.decode_load_controller(ref)
eq(d["connection"], 0x0B, "Connection ID 11")
eq(d["state"], n2k.LOAD_STATE_ON, "State HIGH")
eq(d["duty"], 100, "Duty 100 %")
eq(d["status"], 0, "Status 0")
check(n2k.decode_load_controller(b"\x00" * 4) is None, "zu kurz -> None")

# --------------------------------------------------------------------------
section("PGN 126208 Command bauen")

cmd = n2k.encode_command_127500(1, state=n2k.LOAD_STATE_ON, duty=55)
eq(cmd.hex(" "), "01 0c f2 01 f8 03 02 01 03 02 06 37",
   "Command mit Kanal, State und Duty")
eq(cmd[1] | (cmd[2] << 8) | (cmd[3] << 16), 127500, "Ziel-PGN im Command")
eq(cmd[5], 3, "drei Parameter")

cmd = n2k.encode_command_127500(0, duty=0)
eq(cmd[5], 2, "ohne State nur zwei Parameter")
eq(cmd[6], n2k.LOAD_FIELD_CONNECTION, "Connection ID kommt zuerst")

eq(n2k.encode_command_127500(0, duty=250)[-1], 100, "Duty wird auf 100 gedeckelt")
eq(n2k.encode_command_127500(0, duty=-5)[-1], 0, "Duty wird bei 0 gehalten")

# --------------------------------------------------------------------------
section("PGN 65280 herstellereigen dekodieren")

hdr = (n2k.OWN_MANUFACTURER_CODE & 0x7FF) | (3 << 11) | (4 << 13)
frame = bytes([hdr & 0xFF, hdr >> 8, 2, 0xE0, 0x2E, 0xE9, 0x04, 0xFF])
d = n2k.decode_load_measurement(frame)
eq(d["connection"], 2, "Connection ID")
eq(d["current"], 12.0, "12000 mA = 12,0 A")
eq(d["voltage"], 12.57, "1257 * 10 mV = 12,57 V")

na = bytes([hdr & 0xFF, hdr >> 8, 0, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF])
check(n2k.decode_load_measurement(na)["current"] is None,
      "0xFFFF = nicht verfuegbar")
check(n2k.decode_load_measurement(na)["voltage"] is None,
      "0xFFFF auch bei der Spannung")

# Im selben PGN-Bereich sendet jeder Hersteller etwas anderes - ohne
# Pruefung des Manufacturer Codes wuerden wir fremde Frames fehldeuten.
foreign = bytes([0x9C, 0x80, 0, 0x10, 0x27, 0x00, 0x00, 0xFF])
check(n2k.decode_load_measurement(foreign) is None,
      "fremder Manufacturer Code wird abgewiesen")
check(n2k.decode_load_measurement(frame[:4]) is None, "zu kurz -> None")
check(not n2k.pgn_is_pdu1(n2k.PGN_LOAD_MEASUREMENT), "65280 ist PDU2")
check(n2k.PGN_LOAD_MEASUREMENT not in n2k.FASTPACKET_PGNS,
      "65280 ist Single Frame")

# --------------------------------------------------------------------------
section("Fast Packet")

payload = bytes(range(134))
frames = n2k.fastpacket_frames(payload, 1)
eq(len(frames), 20, "134 Byte -> 20 Frames")
eq(frames[0][1], 134, "Gesamtlaenge in Byte 1")
eq(frames[0][0] & 0x1F, 0, "Frame 0 hat Index 0")
eq(frames[19][0] & 0x1F, 19, "letztes Frame hat Index 19")
for f in frames:
    eq(len(f), 8, "jedes Frame ist 8 Byte")
    eq(f[0] >> 5, 1, "Sequenz konstant")

fp = n2k.FastPacket()
out = None
for f in frames:
    out = fp.feed(126996, 0x20, f) or out
eq(out, payload, "wieder zusammengesetzt")

# 126996 mit NUL-Auffuellung (Dimmer-FW bis 14.12.2026): keine NUL im Ergebnis
pi = n2k.decode_product_information(bytes(4) + b"CAN LED Dimmer" + bytes(18) + b"0.2.0" + b"\xff" * 27
                                    + b"1" + bytes(31) + b"6497EE9F" + b" " * 24 + b"\xff\xff")
eq((pi["model_id"], pi["sw_version"], pi["model_version"], pi["serial"]),
   ("CAN LED Dimmer", "0.2.0", "1", "6497EE9F"), "126996 Texte ohne Auffuellung")

# Luecke: Frame 2 auslassen
fp = n2k.FastPacket()
got = None
for i, f in enumerate(frames):
    if i == 2:
        continue
    got = fp.feed(126996, 0x20, f) or got
check(got is None, "Luecke liefert nichts")

# Waisenframe ohne Frame 0
fp = n2k.FastPacket()
check(fp.feed(126996, 0x20, frames[3]) is None, "Waisenframe verworfen")

# Zwei Quellen gleichzeitig
fp = n2k.FastPacket()
a = n2k.fastpacket_frames(b"AAAAAAAAAA", 0)
b = n2k.fastpacket_frames(b"BBBBBBBBBB", 0)
for fa, fb in zip(a, b):
    ra = fp.feed(126996, 0x30, fa)
    rb = fp.feed(126996, 0x31, fb)
eq(ra, b"AAAAAAAAAA", "Quelle 0x30 unvermischt")
eq(rb, b"BBBBBBBBBB", "Quelle 0x31 unvermischt")

# Der echte Cerbo-Mitschnitt vom Umbenennen
# Same sender and sequence, different destinations must not share buffers.
fp = n2k.FastPacket()
fp.feed(126208, 90, a[0], dst=14)
fp.feed(126208, 90, b[0], dst=15)
eq(fp.feed(126208, 90, a[1], dst=14), b"AAAAAAAAAA", "Ziel 14 unvermischt")
eq(fp.feed(126208, 90, b[1], dst=15), b"BBBBBBBBBB", "Ziel 15 unvermischt")
fp = n2k.FastPacket()
check(fp.feed(126208, 90, bytes([0, 224, 0, 0, 0, 0, 0, 0])) is None,
      "zu lange Nachricht abgelehnt")
fp.feed(126208, 90, a[0])
check(fp.feed(126208, 90, a[1][:2]) is None, "verkuerztes Folgeframe abgelehnt")

cerbo = [bytes.fromhex("001201 16f001ff01"),
         bytes.fromhex("01010b014e414d45"),
         bytes.fromhex("022054455354ffff")]
fp = n2k.FastPacket()
out = None
for f in cerbo:
    out = fp.feed(126208, 225, f) or out
eq(out.hex(" "), "01 16 f0 01 ff 01 01 0b 01 4e 41 4d 45 20 54 45 53 54",
   "Cerbo-Mitschnitt zusammengesetzt")

# --------------------------------------------------------------------------
section("STRING_LAU und 126998")

# Genau die Bytes, die der Knoten in 126998 sendet.
cfg = bytes([11, 1]) + b"NAME TEST" \
    + bytes([15, 1]) + b"NUCLEO-F767ZI" \
    + bytes([5, 1]) + b"abc"
fields = n2k.decode_configuration_info(cfg)
eq(fields[0], "NAME TEST", "Installation Description #1")
eq(fields[1], "NUCLEO-F767ZI", "Installation Description #2")
eq(fields[2], "abc", "Manufacturer Information")

# UCS-2
ucs = bytes([8, 0]) + "ABC".encode("utf-16-le")
eq(n2k.decode_configuration_info(ucs)[0], "ABC", "UCS-2 verstanden")

# --------------------------------------------------------------------------
section("Address Claim")

name = n2k.N2kInterface._build_name(0x12345, 2042)
check(name >> 63 == 1, "arbitrary address capable gesetzt")
eq(name & 0x1FFFFF, 0x12345, "Unique Number")
eq((name >> 21) & 0x7FF, 2042, "Manufacturer Code")
eq((name >> 49) & 0x7F, 25, "Device Class 25 = Internetwork Device")
eq((name >> 40) & 0xFF, 130, "Device Function 130 = Gateway")
eq((name >> 60) & 0x07, 4, "Industry Group 4 = Marine")
check(((name >> 48) & 1) == 0, "Bit 48 ist 0")

wire = name.to_bytes(8, "little")
d = n2k.decode_address_claim(wire)
eq(d["name"], name, "NAME roundtrip")
eq(d["unique"], 0x12345, "Unique aus dem Draht")
eq(d["mfr"], 2042, "Manufacturer aus dem Draht")

# --------------------------------------------------------------------------
section("Product Information")

pi = struct.pack("<HH", 2101, 1234)
for txt in ("LED Dimmer 4CH", "0.1.0", "F767ZI Testnode", "0000000001"):
    pi += txt.encode("ascii").ljust(32, b"\xff")
d = n2k.decode_product_information(pi)
eq(d["model_id"], "LED Dimmer 4CH", "Model ID")
eq(d["sw_version"], "0.1.0", "SW-Version")
eq(d["serial"], "0000000001", "Seriennummer")

# --------------------------------------------------------------------------
print("\n" + "-" * 40)
print("%d Pruefungen, %d Fehler" % (checks, fails))
sys.exit(1 if fails else 0)
