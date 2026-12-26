#!/usr/bin/env python3
"""Stand-in SIP responder used ONLY to self-test the tools (NOT a research target).
    python3 mock_target.py --port 5060
"""
import argparse, socket, random, string
ap = argparse.ArgumentParser(); ap.add_argument("--port", type=int, default=5060); a = ap.parse_args()
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("0.0.0.0", a.port))
while True:
    data, addr = s.recvfrom(4096)
    text = data.decode("latin-1"); first = text.split("\r\n", 1)[0]
    if first.startswith("ACK"): continue
    if not (first.startswith("INVITE") or first.startswith("BYE") or first.startswith("OPTIONS")): continue
    hdr = {}
    for ln in text.split("\r\n\r\n")[0].split("\r\n")[1:]:
        if ":" in ln: k, v = ln.split(":", 1); hdr.setdefault(k.strip().lower(), v.strip())
    to = hdr.get("to", "")
    if "tag=" not in to: to += ";tag=" + "".join(random.choices(string.ascii_lowercase, k=6))
    rep = (f"SIP/2.0 200 OK\r\nVia: {hdr.get('via','')}\r\nFrom: {hdr.get('from','')}\r\nTo: {to}\r\n"
           f"Call-ID: {hdr.get('call-id','')}\r\nCSeq: {hdr.get('cseq','')}\r\nContent-Length: 0\r\n\r\n")
    s.sendto(rep.encode(), addr)
