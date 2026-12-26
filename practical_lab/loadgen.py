#!/usr/bin/env python3
"""Minimal SIP call generator (UDP): INVITE -> 200 -> ACK -> hold -> BYE -> 200.
Measures call setup time (INVITE sent -> first 200 OK) for each call.
No external packages. Suitable up to a few hundred calls/s on a normal PC; if the
generator itself is saturated the 'achieved_rate' in the .meta.json will be below the target.

    python3 loadgen.py --target 192.168.56.10 --rate 50 --duration 60 --hold 10 --out load_vm_50_1.csv
"""
import argparse, asyncio, csv, json, random, socket, string, time

def rnd(n=8):
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=n))

def local_ip_for(host, port):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((host, port)); return s.getsockname()[0]
    finally:
        s.close()

def parse(data):
    text = data.decode("latin-1")
    head, _, _ = text.partition("\r\n\r\n")
    lines = head.split("\r\n")
    status = lines[0]
    h = {}
    for ln in lines[1:]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            k = k.strip().lower()
            k = {"i": "call-id", "t": "to", "f": "from"}.get(k, k)
            h.setdefault(k, v.strip())
    return status, h

class Gen(asyncio.DatagramProtocol):
    def __init__(self, a, lip):
        self.a, self.lip = a, lip
        self.pending = {}       # (call_id, method) -> future
        self.sent = 0

    def connection_made(self, transport):
        self.t = transport
        self.lport = transport.get_extra_info("sockname")[1]

    def datagram_received(self, data, addr):
        try:
            status, h = parse(data)
        except Exception:
            return
        parts = status.split()
        if len(parts) < 2 or parts[0] != "SIP/2.0" or not parts[1].startswith("2"):
            return
        cseq = h.get("cseq", "").split()
        if len(cseq) != 2:
            return
        fut = self.pending.get((h.get("call-id"), cseq[1]))
        if fut and not fut.done():
            fut.set_result((time.perf_counter(), h.get("to", "")))

    def msg(self, method, cid, ftag, to_hdr, cseq):
        a = self.a
        return (f"{method} sip:service@{a.target}:{a.port} SIP/2.0\r\n"
                f"Via: SIP/2.0/UDP {self.lip}:{self.lport};rport;branch=z9hG4bK{rnd()}\r\n"
                f"From: <sip:caller@{self.lip}>;tag={ftag}\r\n"
                f"To: {to_hdr}\r\n"
                f"Call-ID: {cid}\r\nCSeq: {cseq} {method}\r\n"
                f"Contact: <sip:caller@{self.lip}:{self.lport}>\r\nMax-Forwards: 70\r\n"
                f"Content-Length: 0\r\n\r\n").encode()

    def send(self, data):
        self.t.sendto(data, (self.a.target, self.a.port))

    async def call(self, rows, t0):
        a = self.a
        cid, ftag = f"{rnd(12)}@{self.lip}", rnd(6)
        to0 = f"<sip:service@{a.target}>"
        fut = asyncio.get_running_loop().create_future()
        self.pending[(cid, "INVITE")] = fut
        start = time.perf_counter()
        self.send(self.msg("INVITE", cid, ftag, to0, 1))
        try:
            t_ok, to_hdr = await asyncio.wait_for(fut, a.timeout)
        except asyncio.TimeoutError:
            rows.append([cid, round(start - t0, 3), "", "timeout", ""]); self.pending.pop((cid, "INVITE"), None); return
        setup_ms = (t_ok - start) * 1000
        self.send(self.msg("ACK", cid, ftag, to_hdr, 1))
        await asyncio.sleep(a.hold)
        fut2 = asyncio.get_running_loop().create_future()
        self.pending[(cid, "BYE")] = fut2
        self.send(self.msg("BYE", cid, ftag, to_hdr, 2))
        try:
            await asyncio.wait_for(fut2, a.timeout); bye = "ok"
        except asyncio.TimeoutError:
            bye = "timeout"
        rows.append([cid, round(start - t0, 3), round(setup_ms, 3), "ok", bye])
        self.pending.pop((cid, "INVITE"), None); self.pending.pop((cid, "BYE"), None)

async def run(a):
    loop = asyncio.get_running_loop()
    lip = local_ip_for(a.target, a.port)
    gen = Gen(a, lip)
    await loop.create_datagram_endpoint(lambda: gen, local_addr=("0.0.0.0", 0))
    rows, tasks = [], []
    t0 = time.perf_counter(); epoch0 = time.time()
    n_total = int(a.rate * a.duration)
    for i in range(n_total):
        due = t0 + i / a.rate
        delay = due - time.perf_counter()
        if delay > 0:
            await asyncio.sleep(delay)
        tasks.append(asyncio.create_task(gen.call(rows, t0)))
    t_sent = time.perf_counter() - t0
    await asyncio.gather(*tasks)
    meta = dict(target=a.target, rate=a.rate, duration=a.duration, hold=a.hold, calls=n_total,
                start_epoch=epoch0, end_epoch=epoch0 + t_sent, achieved_rate=round(n_total / t_sent, 2))
    with open(a.out, "w", newline="") as f:
        w = csv.writer(f); w.writerow(["call_id", "start_s", "setup_ms", "result", "bye"]); w.writerows(rows)
    with open(a.out.replace(".csv", ".meta.json"), "w") as f:
        json.dump(meta, f)
    ok = [r for r in rows if r[3] == "ok"]
    print(f"{a.out}: {len(ok)}/{n_total} calls ok, achieved rate {meta['achieved_rate']}/s")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True); ap.add_argument("--port", type=int, default=5060)
    ap.add_argument("--rate", type=float, required=True, help="new calls per second")
    ap.add_argument("--duration", type=float, default=60, help="seconds during which new calls are started")
    ap.add_argument("--hold", type=float, default=10, help="call duration in seconds")
    ap.add_argument("--timeout", type=float, default=3.0)
    ap.add_argument("--out", required=True)
    asyncio.run(run(ap.parse_args()))
