#!/usr/bin/env python3
"""SIP OPTIONS probe for start-up time and recovery (downtime) measurements.

  Start-up time (run BEFORE you start the container / VM; stops at the first reply):
      python3 probe.py --target IP --wait-ready
      -> prints seconds from probe start to first reply. Start the container/VM right after launching it.
         Use a fixed routine and repeat 10 times.

  Recovery / downtime (run while the service is up, then kill the instance):
      python3 probe.py --target IP --duration 300 --interval 0.05
      -> prints every outage window and the longest one in seconds.
"""
import argparse, socket, time, random, string

def options(host, port, lip, lport):
    br = "".join(random.choices(string.ascii_lowercase, k=8))
    return (f"OPTIONS sip:probe@{host}:{port} SIP/2.0\r\nVia: SIP/2.0/UDP {lip}:{lport};rport;branch=z9hG4bK{br}\r\n"
            f"From: <sip:probe@{lip}>;tag={br}\r\nTo: <sip:probe@{host}>\r\nCall-ID: {br}@{lip}\r\n"
            f"CSeq: 1 OPTIONS\r\nMax-Forwards: 70\r\nContent-Length: 0\r\n\r\n").encode()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True); ap.add_argument("--port", type=int, default=5060)
    ap.add_argument("--interval", type=float, default=0.05); ap.add_argument("--timeout", type=float, default=0.2)
    ap.add_argument("--wait-ready", action="store_true"); ap.add_argument("--duration", type=float, default=120)
    ap.add_argument("--max-wait", type=float, default=900)
    a = ap.parse_args()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(a.timeout)
    s.connect((a.target, a.port)); lip, lport = s.getsockname()
    start = time.perf_counter(); outages = []; down_since = None
    limit = a.max_wait if a.wait_ready else a.duration
    while time.perf_counter() - start < limit:
        t = time.perf_counter(); ok = False
        try:
            s.send(options(a.target, a.port, lip, lport)); data = s.recv(2048); ok = data.startswith(b"SIP/2.0 200")
        except (socket.timeout, ConnectionRefusedError, OSError):
            ok = False
        now = time.perf_counter() - start
        if a.wait_ready and ok:
            print(f"READY after {now:.3f} s (epoch {time.time():.3f})"); return
        if not ok and down_since is None: down_since = now
        if ok and down_since is not None:
            outages.append((down_since, now)); down_since = None
        sl = a.interval - (time.perf_counter() - t)
        if sl > 0: time.sleep(sl)
    if a.wait_ready:
        print("NOT READY within max-wait"); return
    if down_since is not None: outages.append((down_since, time.perf_counter() - start)); print("(still down at end)")
    for d0, d1 in outages: print(f"outage from {d0:.2f}s to {d1:.2f}s = {d1 - d0:.3f} s")
    print(f"LONGEST OUTAGE: {max((d1 - d0 for d0, d1 in outages), default=0):.3f} s")

if __name__ == "__main__":
    main()
