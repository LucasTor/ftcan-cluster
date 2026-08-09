"""Dump can0 to stdout in candump format for N seconds. Pure stdlib —
runs as any user on the Pi (raw socketcan RX needs no root, no python-can).
Staged over ssh by tools/odo_hunt.sh: `python3 - <seconds>` with this file
on stdin. Output feeds decode_dump.py on the Mac.
"""
import socket
import struct
import sys
import time

dur = float(sys.argv[1]) if len(sys.argv) > 1 else 20.0
s = socket.socket(socket.PF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
s.bind(("can0",))
s.settimeout(1.0)
end = time.monotonic() + dur
while time.monotonic() < end:
    try:
        frame = s.recv(16)
    except socket.timeout:
        continue
    cid, dlc, data = struct.unpack("<IB3x8s", frame)
    if not cid & 0x80000000:        # extended IDs only (all FTCAN traffic)
        continue
    ide = cid & 0x1FFFFFFF
    print(f"  can0  {ide:08X}   [{dlc}]  "
          + " ".join(f"{b:02X}" for b in data[:dlc]))
