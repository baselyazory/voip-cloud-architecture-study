#!/usr/bin/env python3
"""Per-second CPU% (of one core) and RSS (MB) of all processes with a given name, read from /proc.
Run INSIDE the system under test (container or VM) for the whole experiment:
    python3 monitor.py --name kamailio --out cpu_docker.csv
Output columns: epoch_s, cpu_percent, rss_mb, nprocs
"""
import argparse, os, time

CLK = os.sysconf(os.sysconf_names["SC_CLK_TCK"])
PAGE = os.sysconf("SC_PAGE_SIZE")

def snapshot(name):
    ticks, rss, n = 0, 0, 0
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/comm") as f:
                if f.read().strip() != name:
                    continue
            with open(f"/proc/{pid}/stat") as f:
                s = f.read()
            fields = s[s.rindex(")") + 2:].split()   # fields after "(comm) "
            ticks += int(fields[11]) + int(fields[12])  # utime + stime
            with open(f"/proc/{pid}/statm") as f:
                rss += int(f.read().split()[1]) * PAGE
            n += 1
        except (FileNotFoundError, ProcessLookupError, IndexError, ValueError):
            continue
    return ticks, rss, n

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="kamailio")
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    prev_t, (prev_ticks, _, _) = time.time(), snapshot(a.name)
    with open(a.out, "w", buffering=1) as out:
        out.write("epoch_s,cpu_percent,rss_mb,nprocs\n")
        while True:
            time.sleep(a.interval)
            now = time.time()
            ticks, rss, n = snapshot(a.name)
            cpu = max(0.0, (ticks - prev_ticks) / CLK / (now - prev_t) * 100.0)
            out.write(f"{now:.3f},{cpu:.1f},{rss/1e6:.1f},{n}\n")
            prev_t, prev_ticks = now, ticks

if __name__ == "__main__":
    main()
