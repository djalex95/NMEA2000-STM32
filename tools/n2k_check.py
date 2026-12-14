#!/usr/bin/env python3
"""Bench check of an NMEA 2000 node built with NMEA2000-STM32.

Joins the bus with its own address claim (high NAME, never wins against a device),
finds the node and runs the checks below. Every check prints PASS, FAIL, INFO or SKIP;
the exit code is 1 if any check failed.

  address claim, product information 126996, configuration 126998, PGN list 126464,
  heartbeat 126993, periodic 127500 reports, switch bank status 127501, NAK for an
  unsupported request, 126208 commands on 127500 (OFF, invalid channel), 127502 OFF,
  received 65280 measurements.
  Optional: --switch-on (ON with a low duty, then OFF again; a locked output stage
  must refuse), --conflict (takes the node's address with a lower NAME, the node must
  move; then Commanded Address 65240 moves it back), --instance (126208 Command on
  60928 changes the device instance, the node must claim with the new NAME; then the
  old instance is restored).

Real bus (python-can, e.g. PEAK PCAN-USB):
  python n2k_check.py --interface pcan --channel PCAN_USBBUS1
  python n2k_check.py --interface socketcan --channel can0
Host self-test against the simulated node tests/n2k_sim.c (no python-can needed):
  python n2k_check.py --sim build/Debug/n2k_sim.exe --switch-on --conflict
Only OFF commands are sent unless --switch-on is given. --conflict changes the node's
address and restores it with Commanded Address.
"""
import argparse
import collections
import os
import pathlib
import random
import struct
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "integrations" / "cerbo"))
import n2k_can as n2k  # noqa: E402  (codec shared with the Cerbo driver, stdlib only)

PGN_COMMANDED_ADDRESS = 65240
PGN_TP_CM = 60416
PGN_TP_DT = 60160
PGN_SWITCH_STATUS = 127501
PGN_SWITCH_CONTROL = 127502
PGN_UNSUPPORTED = 130310  # environmental parameters: a dimmer does not send it
DIMMER_MANUFACTURER = 2042
DIMMER_CLASS, DIMMER_FUNCTION = 30, 140


# --------------------------------------------------------------------------
# Links: real bus and simulated node
# --------------------------------------------------------------------------
class PythonCanLink(object):
    """Any python-can interface. Own frames are not received back."""

    def __init__(self, interface, channel, bitrate):
        import can  # only needed for a real bus
        self.can = can
        self.bus = can.Bus(interface=interface, channel=channel, bitrate=bitrate)

    def now(self):
        return time.monotonic()

    def send(self, cid, data):
        self.bus.send(self.can.Message(arbitration_id=cid, is_extended_id=True, data=data))

    def recv(self, timeout):
        m = self.bus.recv(max(0.0, timeout))
        if m is None or not m.is_extended_id or m.is_error_frame or m.is_remote_frame:
            return None
        return m.arbitration_id, bytes(m.data)

    def close(self):
        self.bus.shutdown()


class SimLink(object):
    """Drives tests/n2k_sim with virtual time in 10 ms steps."""

    STEP_MS = 10

    def __init__(self, exe, args=()):
        self.proc = subprocess.Popen([os.path.abspath(exe)] + [str(a) for a in args], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, text=True)
        self.ms = 0
        self.queue = collections.deque()
        self._read()

    def _read(self):
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("simulator ended")
            line = line.strip()
            if line == ".":
                return
            parts = line.split()
            self.queue.append((int(parts[0], 16), bytes(int(x, 16) for x in parts[2:])))

    def _cmd(self, text):
        self.proc.stdin.write(text + "\n")
        self.proc.stdin.flush()
        self._read()

    def now(self):
        return self.ms / 1000.0

    def send(self, cid, data):
        self._cmd("F %08X %X %s" % (cid, len(data), " ".join("%02X" % b for b in data)))

    def recv(self, timeout):
        end = self.ms + int(timeout * 1000)
        while not self.queue and self.ms < end:
            self.ms += self.STEP_MS
            self._cmd("T %d" % self.ms)
        return self.queue.popleft() if self.queue else None

    def close(self):
        try:
            self.proc.stdin.write("Q\n")
            self.proc.stdin.flush()
        except OSError:
            pass
        self.proc.wait(5)


# --------------------------------------------------------------------------
# Bus participant
# --------------------------------------------------------------------------
Message = collections.namedtuple("Message", "pgn src dst prio data time")


def make_name(unique, manufacturer, function, cls, industry, arbitrary=True, instance=0):
    return (unique & 0x1FFFFF) | (manufacturer & 0x7FF) << 21 | (instance & 0xFF) << 32 \
        | (function & 0xFF) << 40 | (cls & 0x7F) << 49 | (industry & 7) << 60 \
        | (1 << 63 if arbitrary else 0)


class Tester(object):
    def __init__(self, link, verbose=False):
        self.link = link
        self.verbose = verbose
        self.fast = n2k.FastPacket()
        self.claims = {}            # address -> NAME (last claim seen)
        self.counts = collections.Counter()
        self.src = n2k.ADDR_NULL
        self.name = make_name(random.getrandbits(21), 2046, 130, 25, 4)
        self.seq = 0
        self.results = []

    # ---- output
    def result(self, status, check, detail=""):
        self.results.append((status, check, detail))
        print("%-4s %-34s %s" % (status, check, detail))

    # ---- transmit
    def send(self, pgn, data, dst=n2k.ADDR_GLOBAL, prio=6, src=None):
        src = self.src if src is None else src
        cid = n2k.encode_id(pgn, prio, src, dst)
        if pgn in n2k.FASTPACKET_PGNS:
            self.seq = (self.seq + 1) & 7
            for frame in n2k.fastpacket_frames(data, self.seq):
                self.link.send(cid, frame)
        else:
            pad = pgn != n2k.PGN_ISO_REQUEST          # ISO request: DLC 3 as specified
            self.link.send(cid, bytes(data).ljust(8, b"\xff") if pad else bytes(data))

    def request(self, pgn, dst, src=None):
        self.send(n2k.PGN_ISO_REQUEST, struct.pack("<I", pgn)[:3], dst=dst, src=src)

    def send_claim(self, address, name=None):
        self.send(n2k.PGN_ISO_ADDRESS_CLAIM, struct.pack("<Q", self.name if name is None else name),
                  src=address)

    def commanded_address(self, name, address):
        """PGN 65240 as 9-byte global BAM (TP.CM + two TP.DT)."""
        payload = struct.pack("<Q", name) + bytes([address])
        cm = bytes([32, 9, 0, 2, 255]) + struct.pack("<I", PGN_COMMANDED_ADDRESS)[:3]
        self.send(PGN_TP_CM, cm, prio=7)
        self.send(PGN_TP_DT, bytes([1]) + payload[:7], prio=7)
        self.send(PGN_TP_DT, (bytes([2]) + payload[7:]).ljust(8, b"\xff"), prio=7)

    # ---- receive
    def messages(self, duration):
        """Yields reassembled messages for @p duration seconds (bus time)."""
        end = self.link.now() + duration
        while True:
            left = end - self.link.now()
            if left <= 0:
                return
            frame = self.link.recv(min(left, 0.05))
            if frame is None:
                continue
            cid, data = frame
            pgn, prio, src, dst = n2k.decode_id(cid)
            if dst not in (n2k.ADDR_GLOBAL, self.src):
                continue
            now = self.link.now()
            if pgn in n2k.FASTPACKET_PGNS:
                data = self.fast.feed(pgn, src, data, now, dst)
                if data is None:
                    continue
            msg = Message(pgn, src, dst, prio, data, now)
            self.counts[pgn] += 1
            if self.verbose:
                print("     rx %6d from %3d to %3d: %s" % (pgn, src, dst, data.hex()))
            self.handle(msg)
            yield msg

    def handle(self, msg):
        if msg.pgn == n2k.PGN_ISO_ADDRESS_CLAIM and len(msg.data) >= 8:
            name = struct.unpack_from("<Q", msg.data)[0]
            self.claims = {a: n for a, n in self.claims.items() if n != name}
            if msg.src <= 251:
                self.claims[msg.src] = name
            if msg.src == self.src and self.src <= 251 and name < self.name:
                self.src = self.free_address()       # lost: move on
                self.send_claim(self.src)
            elif msg.src == self.src and self.src <= 251:
                self.send_claim(self.src)            # won: repeat claim
        elif msg.pgn == n2k.PGN_ISO_REQUEST and len(msg.data) >= 3 and self.src <= 251:
            if msg.data[0] | msg.data[1] << 8 | msg.data[2] << 16 == n2k.PGN_ISO_ADDRESS_CLAIM:
                self.send_claim(self.src)

    def wait(self, duration, predicate):
        for msg in self.messages(duration):
            if predicate(msg):
                return msg
        return None

    def collect(self, duration, predicate):
        return [m for m in self.messages(duration) if predicate(m)]

    def free_address(self):
        for a in range(251, -1, -1):
            if a not in self.claims:
                return a
        raise RuntimeError("no free address")

    # ---- helpers for the device under test
    def from_dut(self, pgn):
        return lambda m: m.pgn == pgn and m.src == self.dut

    def ack_for(self, pgn):
        return lambda m: (m.pgn == n2k.PGN_GROUP_FUNCTION and m.src == self.dut and len(m.data) >= 6
                          and m.data[0] == 2 and m.data[1] | m.data[2] << 8 | m.data[3] << 16 == pgn)

    def command_127500(self, connection, state=None, duty=None, raw_params=None):
        payload = n2k.encode_command_127500(connection, state, duty)
        if raw_params is not None:
            payload = payload[:5] + bytes([len(raw_params)]) + bytes(b for p in raw_params for b in p)
        self.send(n2k.PGN_GROUP_FUNCTION, payload, dst=self.dut, prio=3)
        return self.wait(1.0, self.ack_for(n2k.PGN_LOAD_CONTROLLER))

    @staticmethod
    def ack_errors(ack):
        count = ack.data[5]
        nibbles = [(ack.data[6 + i // 2] >> (4 * (i & 1))) & 15 for i in range(count)
                   if 6 + i // 2 < len(ack.data)]
        return ack.data[4] & 15, nibbles

    def load_state(self, connection, duration=1.5):
        msg = self.wait(duration, lambda m: self.from_dut(n2k.PGN_LOAD_CONTROLLER)(m)
                        and m.data[1] == connection)
        return n2k.decode_load_controller(msg.data) if msg else None

    # ------------------------------------------------------------------
    def run(self, args):
        # 1. find the node: claims answer a global request from the null address
        self.request(n2k.PGN_ISO_ADDRESS_CLAIM, n2k.ADDR_GLOBAL, src=n2k.ADDR_NULL)
        list(self.messages(1.0))
        nodes = {a: n for a, n in self.claims.items()}
        for a, name in sorted(nodes.items()):
            c = n2k.decode_address_claim(struct.pack("<Q", name))
            print("     node %3d NAME %016X mfr %d class %d function %d unique %d"
                  % (a, name, c["mfr"], c["cls"], c["function"], c["unique"]))
        if args.address is not None:
            candidates = [args.address] if args.address in nodes else []
        else:
            candidates = [a for a, name in nodes.items()
                          if n2k.decode_address_claim(struct.pack("<Q", name))["mfr"] == DIMMER_MANUFACTURER
                          and (name >> 49) & 0x7F == DIMMER_CLASS and (name >> 40) & 0xFF == DIMMER_FUNCTION]
        if len(candidates) != 1:
            self.result("FAIL", "address claim",
                        "found %d matching nodes%s" % (len(candidates), ", use --address" if candidates else ""))
            return
        self.dut = candidates[0]
        self.dut_name = nodes[self.dut]
        self.result("PASS", "address claim", "node at %d, NAME %016X" % (self.dut, self.dut_name))

        # own address (high NAME, arbitrary address capable)
        self.src = self.free_address()
        self.send_claim(self.src)
        list(self.messages(0.3))
        print("     tester claimed address %d" % self.src)

        self.check_product()
        self.check_config()
        self.check_pgn_list()
        self.check_heartbeat()
        self.check_reports(args.channels)
        bank = self.check_switch_status()
        self.check_nak()
        self.check_commands(args.channel - 1)
        self.check_switch_control(args.channel - 1, bank)
        if args.switch_on:
            self.check_switch_on(args.channel - 1)
        if args.conflict:
            self.check_conflict()
        if args.instance:
            self.check_instance()
        n = self.counts[n2k.PGN_LOAD_MEASUREMENT]
        self.result("INFO", "measurements 65280", "%d received" % n if n else "none received")
        self.result("INFO", "heartbeat 126993 periodic",
                    "run longer than 60 s to see it unrequested" if not args.long else
                    ("seen" if self.wait(65, self.from_dut(n2k.PGN_HEARTBEAT)) else "NOT seen in 65 s"))

    def check_product(self):
        self.request(n2k.PGN_PRODUCT_INFORMATION, self.dut)
        msg = self.wait(1.0, self.from_dut(n2k.PGN_PRODUCT_INFORMATION))
        if not msg:
            return self.result("FAIL", "product information 126996", "no answer")
        p = n2k.decode_product_information(msg.data)
        ok = len(msg.data) == 134 and p["model_id"] and p["serial"]
        self.result("PASS" if ok else "FAIL", "product information 126996",
                    "N2K %d, code %d, '%s', sw '%s', hw '%s', SN '%s', cert %d, LEN %d"
                    % ((p["n2k_version"], p["product_code"]) + tuple(
                        p[k].strip("\x00 ") for k in ("model_id", "sw_version", "model_version", "serial"))
                       + (msg.data[132], msg.data[133])))

    def check_config(self):
        self.request(n2k.PGN_CONFIGURATION_INFO, self.dut)
        msg = self.wait(1.0, self.from_dut(n2k.PGN_CONFIGURATION_INFO))
        if not msg:
            return self.result("FAIL", "configuration 126998", "no answer")
        texts = n2k.decode_configuration_info(msg.data)
        self.result("PASS" if len(texts) == 3 else "FAIL", "configuration 126998",
                    " | ".join(repr(t) for t in texts))

    def check_pgn_list(self):
        self.request(n2k.PGN_PGN_LIST, self.dut)
        lists = {}
        for msg in self.collect(1.0, self.from_dut(n2k.PGN_PGN_LIST)):
            d = msg.data
            lists[d[0]] = [d[i] | d[i + 1] << 8 | d[i + 2] << 16 for i in range(1, len(d) - 2, 3)]
        tx, rx = lists.get(0, []), lists.get(1, [])
        need_tx = {n2k.PGN_ISO_ACK, n2k.PGN_ISO_ADDRESS_CLAIM, n2k.PGN_GROUP_FUNCTION, n2k.PGN_PGN_LIST,
                   n2k.PGN_HEARTBEAT, n2k.PGN_PRODUCT_INFORMATION, n2k.PGN_CONFIGURATION_INFO,
                   n2k.PGN_LOAD_CONTROLLER, PGN_SWITCH_STATUS}
        need_rx = {n2k.PGN_ISO_REQUEST, n2k.PGN_ISO_ADDRESS_CLAIM, n2k.PGN_GROUP_FUNCTION, PGN_SWITCH_CONTROL}
        missing = sorted((need_tx - set(tx)) | (need_rx - set(rx)))
        self.result("PASS" if tx and rx and not missing else "FAIL", "PGN list 126464",
                    "TX %s RX %s%s" % (tx, rx, " missing %s" % missing if missing else ""))

    def check_heartbeat(self):
        self.request(n2k.PGN_HEARTBEAT, self.dut)
        msg = self.wait(1.0, self.from_dut(n2k.PGN_HEARTBEAT))
        if not msg:
            return self.result("FAIL", "heartbeat 126993 on request", "no answer")
        interval = struct.unpack_from("<H", msg.data)[0] * 10
        self.result("PASS", "heartbeat 126993 on request", "interval %d ms, sequence %d" % (interval, msg.data[2]))

    def check_reports(self, channels):
        seen = {}
        for msg in self.collect(2.5, self.from_dut(n2k.PGN_LOAD_CONTROLLER)):
            d = n2k.decode_load_controller(msg.data)
            if d:
                seen[d["connection"]] = d
        ok = set(seen) == set(range(channels))
        detail = ", ".join("CH%d %s %s%%" % (c + 1, {0: "off", 2: "on"}.get(s["state"], s["state"]),
                                              "-" if s["duty"] == 255 else s["duty"])
                           for c, s in sorted(seen.items()))
        self.result("PASS" if ok else "FAIL", "127500 periodic reports", detail or "none in 2.5 s")

    def check_switch_status(self):
        self.request(PGN_SWITCH_STATUS, self.dut)
        msg = self.wait(1.0, self.from_dut(PGN_SWITCH_STATUS))
        if not msg:
            self.result("FAIL", "switch bank status 127501", "no answer")
            return 0
        bits = "".join(str((msg.data[1 + c // 4] >> (2 * (c % 4))) & 3) for c in range(4))
        self.result("PASS", "switch bank status 127501", "bank %d, CH1..CH4 %s" % (msg.data[0], bits))
        return msg.data[0]

    def check_nak(self):
        self.request(PGN_UNSUPPORTED, self.dut)
        msg = self.wait(1.0, lambda m: self.from_dut(n2k.PGN_ISO_ACK)(m) and m.dst == self.src)
        ok = msg and msg.data[0] == 1 and msg.data[5] | msg.data[6] << 8 | msg.data[7] << 16 == PGN_UNSUPPORTED
        self.result("PASS" if ok else "FAIL", "NAK 59392 for unsupported PGN",
                    msg.data.hex() if msg else "no answer")

    def check_commands(self, ch):
        ack = self.command_127500(ch, state=n2k.LOAD_STATE_OFF)
        state = self.load_state(ch)
        if not ack:
            self.result("FAIL", "126208 command CH%d OFF" % (ch + 1), "no ACK")
        else:
            err, params = self.ack_errors(ack)
            ok = err == 0 and not any(params) and state and state["state"] == 0
            self.result("PASS" if ok else "FAIL", "126208 command CH%d OFF" % (ch + 1),
                        "ACK %d %s, state %s" % (err, params, state["state"] if state else "?"))
        ack = self.command_127500(9, state=n2k.LOAD_STATE_OFF)
        if not ack:
            return self.result("FAIL", "126208 invalid channel", "no ACK")
        err, params = self.ack_errors(ack)
        self.result("PASS" if params and params[0] == 3 else "FAIL", "126208 invalid channel",
                    "ACK %d %s (expected parameter error 3)" % (err, params))

    def check_switch_control(self, ch, bank):
        data = bytearray([bank] + [0xFF] * 7)
        data[1 + ch // 4] &= ~(3 << (2 * (ch % 4))) & 0xFF        # 00 = off
        self.send(PGN_SWITCH_CONTROL, bytes(data), dst=n2k.ADDR_GLOBAL, prio=3)
        msg = self.wait(1.5, self.from_dut(PGN_SWITCH_STATUS))
        if not msg:
            return self.result("FAIL", "switch bank control 127502 OFF", "no 127501")
        state = (msg.data[1 + ch // 4] >> (2 * (ch % 4))) & 3
        self.result("PASS" if state == 0 else "FAIL", "switch bank control 127502 OFF",
                    "CH%d reported %d" % (ch + 1, state))

    def check_switch_on(self, ch):
        ack = self.command_127500(ch, state=n2k.LOAD_STATE_ON, duty=10)
        state = self.load_state(ch)
        if not ack:
            self.result("FAIL", "126208 command CH%d ON 10%%" % (ch + 1), "no ACK")
        else:
            err, params = self.ack_errors(ack)
            accepted = err == 0 and not any(params)
            if accepted and state and state["state"] == 2:
                self.result("PASS", "126208 command CH%d ON 10%%" % (ch + 1), "switched on, duty %d" % state["duty"])
            elif not accepted and state and state["state"] == 0:
                self.result("PASS", "126208 command CH%d ON 10%%" % (ch + 1), "refused (locked), stays off %s" % params)
            else:
                self.result("FAIL", "126208 command CH%d ON 10%%" % (ch + 1),
                            "ACK %d %s, state %s" % (err, params, state))
        self.command_127500(ch, state=n2k.LOAD_STATE_OFF)
        state = self.load_state(ch)
        self.result("PASS" if state and state["state"] == 0 else "FAIL", "CH%d back OFF" % (ch + 1),
                    "state %s" % (state["state"] if state else "?"))

    def check_conflict(self):
        old = self.dut
        rival = self.dut_name - 1          # lower NAME wins the arbitration
        self.send_claim(old, rival)
        msg = self.wait(1.5, lambda m: m.pgn == n2k.PGN_ISO_ADDRESS_CLAIM and len(m.data) >= 8
                        and struct.unpack_from("<Q", m.data)[0] == self.dut_name and m.src != old)
        if not msg:
            self.result("FAIL", "address conflict", "node did not move from %d" % old)
        else:
            self.result("PASS", "address conflict", "node moved %d -> %d" % (old, msg.src))
            self.dut = msg.src
        self.send_claim(n2k.ADDR_NULL, rival)          # rival gives up (cannot claim)
        list(self.messages(0.3))
        self.claims.pop(old, None)
        self.commanded_address(self.dut_name, old)
        msg = self.wait(1.5, lambda m: m.pgn == n2k.PGN_ISO_ADDRESS_CLAIM and len(m.data) >= 8
                        and struct.unpack_from("<Q", m.data)[0] == self.dut_name and m.src == old)
        self.result("PASS" if msg else "FAIL", "commanded address 65240",
                    "back at %d" % old if msg else "node not at %d" % old)
        if msg:
            self.dut = old
        list(self.messages(0.3))  # claim wait of 250 ms before the node answers again

    def instance_command(self, lower):
        """126208 Command on 60928, field 3 (device instance lower); returns the ACK or None."""
        payload = bytes([1]) + struct.pack("<I", n2k.PGN_ISO_ADDRESS_CLAIM)[:3] + bytes([0xF8, 1, 3, lower])
        self.send(n2k.PGN_GROUP_FUNCTION, payload, dst=self.dut, prio=3)
        return self.wait(1.0, self.ack_for(n2k.PGN_ISO_ADDRESS_CLAIM))

    def check_instance(self):
        old_lower = (self.dut_name >> 32) & 7
        for lower, label in (((old_lower + 1) & 7, "device instance by 126208"),
                             (old_lower, "device instance restored")):
            ack = self.instance_command(lower)
            if not ack:
                self.result("FAIL", label, "no ACK")
                return
            err, params = self.ack_errors(ack)
            msg = self.wait(1.5, lambda m: m.pgn == n2k.PGN_ISO_ADDRESS_CLAIM and m.src == self.dut
                            and len(m.data) >= 8 and (struct.unpack_from("<Q", m.data)[0] >> 32) & 7 == lower)
            ok = err == 0 and not any(params) and msg is not None
            if msg:
                self.dut_name = struct.unpack_from("<Q", msg.data)[0]
            self.result("PASS" if ok else "FAIL", label,
                        "lower %d, ACK %d %s, %s" % (lower, err, params,
                                                    "new NAME %016X" % self.dut_name if msg else "no new claim"))
            list(self.messages(0.3))  # node reaches READY again

    def summary(self):
        failed = [r for r in self.results if r[0] == "FAIL"]
        print("\n%d checks, %d failed" % (len([r for r in self.results if r[0] in ("PASS", "FAIL")]), len(failed)))
        return 1 if failed else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--interface", default="pcan", help="python-can interface (default pcan)")
    ap.add_argument("--channel", dest="can_channel", default="PCAN_USBBUS1", help="python-can channel")
    ap.add_argument("--bitrate", type=int, default=250000)
    ap.add_argument("--sim", metavar="EXE", help="test against tests/n2k_sim instead of a bus")
    ap.add_argument("--address", type=int, help="address of the node (default: find by NAME)")
    ap.add_argument("--channels", type=int, default=4, help="channels of the node (default 4)")
    ap.add_argument("--ch", dest="channel", type=int, default=1, help="channel for commands, 1..n (default 1)")
    ap.add_argument("--switch-on", action="store_true", help="also try ON with 10%% duty, then OFF")
    ap.add_argument("--conflict", action="store_true", help="address conflict and Commanded Address test")
    ap.add_argument("--instance", action="store_true", help="change the device instance by CAN and restore it")
    ap.add_argument("--long", action="store_true", help="wait up to 65 s for the periodic heartbeat")
    ap.add_argument("-v", "--verbose", action="store_true", help="print every received message")
    args = ap.parse_args()
    link = SimLink(args.sim, ["40", "0x12345", "1"]) if args.sim else \
        PythonCanLink(args.interface, args.can_channel, args.bitrate)
    tester = Tester(link, args.verbose)
    try:
        tester.run(args)
    finally:
        link.close()
    return tester.summary()


if __name__ == "__main__":
    sys.exit(main())
