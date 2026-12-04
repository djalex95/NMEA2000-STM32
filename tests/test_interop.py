"""Exercise the actual draft Cerbo codec against the compiled C library."""
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "integrations" / "cerbo"))
import n2k_can as cerbo

exe = sys.argv[1]

def messages(text):
    fp = cerbo.FastPacket()
    for line in text.splitlines():
        parts = line.split()
        can_id, dlc = int(parts[0], 16), int(parts[1])
        data = bytes(int(x, 16) for x in parts[2:])
        assert len(data) == dlc
        pgn, priority, src, dst = cerbo.decode_id(can_id)
        if pgn in cerbo.FASTPACKET_PGNS:
            data = fp.feed(pgn, src, data)
            if data is None:
                continue
        yield pgn, data

result = subprocess.run([exe], capture_output=True, text=True, check=True)
reports = dict(messages(result.stdout))
load = cerbo.decode_load_controller(reports[127500])
assert load["connection"] == 1 and load["state"] == 2 and load["duty"] == 55
measurement = cerbo.decode_load_measurement(reports[65280])
assert measurement["current"] == 1.234 and measurement["voltage"] == 12.65

payload = cerbo.encode_command_127500(1, state=cerbo.LOAD_STATE_ON, duty=55)
can_id = cerbo.encode_id(126208, 3, 90, 14)
frames = []
remaining, index = payload, 0
while remaining:
    prefix = bytes([index, len(payload)]) if index == 0 else bytes([index])
    take = 8 - len(prefix)
    frame = (prefix + remaining[:take]).ljust(8, b"\xff")
    remaining = remaining[take:]
    frames.append(f"{can_id:08x} 8 " + " ".join(f"{b:02x}" for b in frame))
    index += 1
result = subprocess.run([exe, "command"], input="\n".join(frames)+"\n",
                        capture_output=True, text=True, check=True)
reports = dict(messages(result.stdout))
assert cerbo.decode_load_controller(reports[127500])["duty"] == 55
ack = reports[126208]
assert ack[0] == 2 and ack[4] == 0 and ack[5] == 3
assert ack[6] == 0 and ack[7] & 15 == 0
print("PASS: C reports -> Cerbo decoder; Cerbo command -> C -> ACK/status")
