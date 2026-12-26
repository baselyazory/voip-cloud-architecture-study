#!/usr/bin/env python3
"""Run the load experiment (E3) for one environment: several call rates x repetitions.
    python3 run_suite.py --env docker --target 127.0.0.1
    python3 run_suite.py --env vm     --target 192.168.56.10
Results go to results/<env>/load_<rate>_<rep>.csv (+ .meta.json).
Start monitor.py INSIDE the target (container or VM) before this and leave it running.
"""
import argparse, os, subprocess, sys, time
ap = argparse.ArgumentParser()
ap.add_argument("--env", required=True); ap.add_argument("--target", required=True)
ap.add_argument("--port", type=int, default=5060)
ap.add_argument("--rates", default="10,25,50,100,200"); ap.add_argument("--reps", type=int, default=5)
ap.add_argument("--duration", type=float, default=60); ap.add_argument("--hold", type=float, default=10)
ap.add_argument("--pause", type=float, default=15, help="idle seconds between runs")
ap.add_argument("--results", default="results")
a = ap.parse_args()
d = os.path.join(a.results, a.env); os.makedirs(d, exist_ok=True)
here = os.path.dirname(os.path.abspath(__file__))
for rep in range(1, a.reps + 1):                      # interleave rates inside each repetition
    for r in a.rates.split(","):
        out = os.path.join(d, f"load_{r}_{rep}.csv")
        subprocess.run([sys.executable, os.path.join(here, "loadgen.py"), "--target", a.target, "--port", str(a.port),
                        "--rate", r, "--duration", str(a.duration), "--hold", str(a.hold), "--out", out], check=True)
        time.sleep(a.pause)
