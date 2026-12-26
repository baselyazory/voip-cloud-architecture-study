#!/usr/bin/env python3
"""Summarize results/<env>/ for every environment found. Needs numpy + matplotlib.
    python3 analyze.py [--results results] [--cpu-file docker=cpu_docker.csv --cpu-file vm=cpu_vm.csv]
Files read:
  results/<env>/load_<rate>_<rep>.csv + .meta.json   (from run_suite.py)
  results/<env>/startup.txt    one number per line: seconds (from probe.py --wait-ready)
  results/<env>/recovery.txt   one number per line: longest outage in seconds (from probe.py)
  CPU csv from monitor.py via --cpu-file env=path (optional)
Writes: results/summary.csv, results/fig_latency.png, results/fig_cpu.png, results/measured_params.json
"""
import argparse, csv, glob, json, os, re
import numpy as np
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt

ap = argparse.ArgumentParser(); ap.add_argument("--results", default="results")
ap.add_argument("--cpu-file", action="append", default=[]); a = ap.parse_args()
cpu_files = dict(x.split("=", 1) for x in a.cpu_file)
envs = sorted(d for d in os.listdir(a.results) if os.path.isdir(os.path.join(a.results, d)))

def ci(x):
    x = np.asarray(x, float)
    return (x.mean(), 1.96 * x.std(ddof=1) / np.sqrt(len(x))) if len(x) > 1 else (x.mean(), float("nan"))

summary, per_env_rate = [], {}
for env in envs:
    cpu = None
    if env in cpu_files:
        cpu = np.genfromtxt(cpu_files[env], delimiter=",", names=True)
    runs = {}
    for f in glob.glob(os.path.join(a.results, env, "load_*_*.csv")):
        m = re.search(r"load_([\d.]+)_(\d+)\.csv$", f)
        rate = float(m.group(1)); rows = list(csv.DictReader(open(f)))
        meta = json.load(open(f.replace(".csv", ".meta.json")))
        ok = [float(r["setup_ms"]) for r in rows if r["result"] == "ok"]
        fail = 100.0 * (len(rows) - len(ok)) / max(1, len(rows))
        c = r_mb = np.nan
        if cpu is not None and cpu.size:
            w = (cpu["epoch_s"] >= meta["start_epoch"]) & (cpu["epoch_s"] <= meta["end_epoch"])
            if w.any(): c, r_mb = cpu["cpu_percent"][w].mean(), cpu["rss_mb"][w].mean()
        runs.setdefault(rate, []).append(dict(
            p50=np.percentile(ok, 50) if ok else np.nan, p95=np.percentile(ok, 95) if ok else np.nan,
            p99=np.percentile(ok, 99) if ok else np.nan, fail=fail, cpu=c, rss=r_mb, ach=meta["achieved_rate"]))
    per_env_rate[env] = runs
    for rate in sorted(runs):
        R = runs[rate]; g = lambda k: [x[k] for x in R]
        row = dict(env=env, rate=rate, reps=len(R), achieved_rate=np.mean(g("ach")))
        for k in ("p50", "p95", "p99", "fail", "cpu", "rss"):
            mu, h = ci(g(k)); row[k] = round(mu, 3); row[k + "_ci"] = round(h, 3)
        summary.append(row)

if summary:
    with open(os.path.join(a.results, "summary.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0].keys())); w.writeheader(); w.writerows(summary)
    for key, fname, yl in (("p95", "fig_latency.png", "call setup time, 95th percentile (ms)"), ("cpu", "fig_cpu.png", "CPU of kamailio (% of one core)")):
        plt.figure(figsize=(6.5, 3.8))
        for env in envs:
            rr = sorted(per_env_rate[env]); ys = [ci([x[key] for x in per_env_rate[env][r]]) for r in rr]
            plt.errorbar(rr, [y[0] for y in ys], yerr=[0 if np.isnan(y[1]) else y[1] for y in ys], marker="o", capsize=3, label=env)
        plt.xlabel("call rate (new calls/s)"); plt.ylabel(yl); plt.legend(); plt.tight_layout()
        plt.savefig(os.path.join(a.results, fname), dpi=200); plt.close()
    print(f"{'env':8s}{'rate':>6s}{'p50 ms':>9s}{'p95 ms':>9s}{'p99 ms':>9s}{'fail %':>8s}{'cpu %':>8s}{'rss MB':>8s}")
    for r in summary:
        print(f"{r['env']:8s}{r['rate']:6.0f}{r['p50']:9.2f}{r['p95']:9.2f}{r['p99']:9.2f}{r['fail']:8.2f}{r['cpu']:8.1f}{r['rss']:8.1f}")

params = {}
for env in envs:
    for name in ("startup", "recovery"):
        p = os.path.join(a.results, env, name + ".txt")
        if os.path.exists(p):
            v = [float(x) for x in open(p).read().split() if x.strip()]
            if v:
                mu, h = ci(v); params[f"{env}_{name}_median_s"] = float(np.median(v)); print(f"{env} {name}: median {np.median(v):.2f} s, mean {mu:.2f} +/- {h:.2f} (n={len(v)})")
json.dump(params, open(os.path.join(a.results, "measured_params.json"), "w"), indent=2)
print("wrote", os.path.join(a.results, "measured_params.json"))
