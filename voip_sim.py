"""
Simulation study: VM vs container-based cloud VoIP deployments for a contact center.

IMPORTANT: this is a MODEL-BASED study. Every parameter below is an ASSUMPTION
(see PARAMS) and results describe the model, not any real product or testbed.
Parameters are swept in sensitivity tests so conclusions do not rest on one value.

Parts
  A. Validation  : simulated blocking vs the Erlang-B formula (checks the simulator)
  B. Scalability : reactive autoscaling under a campaign burst (VM vs container vs static)
  C. Sensitivity : blocking vs VM start-up delay
  D. Availability: k-of-n analytic model, cross-checked by Monte Carlo
Run:  python voip_sim.py      (needs numpy, scipy, matplotlib)
"""
import heapq, math, json
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import os as _os
OUT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "output") + _os.sep   # all results and figures go to ./output/
_os.makedirs(OUT, exist_ok=True)
TAG = ""   # output-file suffix (set with --tag / --params)

# ----------------------------------------------------------------- ASSUMPTIONS
PARAMS = dict(
    hold_mean_s=180.0,        # mean call duration (exponential)
    horizon_s=4 * 3600,       # simulated period
    monitor_s=30,             # autoscaler checks every 30 s
    target_util=0.60, up_thr=0.70, down_thr=0.30,
    cooldown_in_s=300,        # scale-in cooldown
    reps=30,                  # replications (paired: same arrivals for every config)
    burst_rate=2.5,           # extra calls/s during the 10-minute campaign burst
)
# availability inputs (assumptions; can be replaced by measured values with --params)
AV = dict(mtbf_h=2000.0, vm_mttr_s=900.0, ct_mttr_s=60.0)
# per-instance capacity (concurrent calls) and start-up delay (s)
ARCH = {
    "VM autoscale":        dict(cap=200, delay=120, auto=True),
    "Container autoscale": dict(cap=50,  delay=10,  auto=True),
}


def load_profile(t):
    """Calls/s: business-day ramp plus a 10-minute campaign burst at t = 2 h."""
    base = 0.5 + 1.5 * math.sin(math.pi * t / PARAMS["horizon_s"])  # 0.5 -> 2.0 -> 0.5
    burst = PARAMS["burst_rate"] if 7200 <= t < 7800 else 0.0
    return base + burst


def gen_arrivals(rng, lam_fn, horizon, hold_mean):
    """Non-homogeneous Poisson arrivals by thinning."""
    lam_max = max(lam_fn(t) for t in range(0, int(horizon), 10)) + 0.01
    n = rng.poisson(lam_max * horizon)
    ts = np.sort(rng.uniform(0, horizon, n))
    keep = rng.uniform(0, lam_max, n) < np.array([lam_fn(t) for t in ts])
    ts = ts[keep]
    return ts, rng.exponential(hold_mean, len(ts))


def simulate(arr, dur, cap, delay, auto, init_inst, min_inst=1, record=False, warm=0.0):
    """Returns blocked fraction, provisioned channel-hours (billed incl. booting)."""
    P = PARAMS
    running, pending = init_inst, []          # pending = ready times
    ends, active = [], 0
    next_mon, last_in = P["monitor_s"], -1e9
    blocked, counted = 0, 0
    prov_ch_s, last_t = 0.0, 0.0
    trace = [] if record else None

    def advance(t):
        nonlocal active, running, prov_ch_s, last_t
        # finish calls & boot instances up to t
        while ends and ends[0] <= t:
            heapq.heappop(ends); active -= 1
        while pending and pending[0] <= t:
            heapq.heappop(pending); running += 1
        prov_ch_s += (running + len(pending)) * cap * (t - last_t)
        last_t = t

    def monitor(t):
        nonlocal running, last_in
        advance(t)
        if record:
            trace.append((t, active, running * cap))
        if not auto:
            return
        total = running + len(pending)
        want = max(min_inst, math.ceil(active / (cap * P["target_util"])))
        util = active / max(1, running * cap)
        if util > P["up_thr"] and want > total:
            for _ in range(want - total):
                heapq.heappush(pending, t + delay)
        elif util < P["down_thr"] and t - last_in > P["cooldown_in_s"]:
            floor = max(min_inst, math.ceil(active / cap))
            new = max(floor, want)
            if new < running:
                running = new; last_in = t

    for a, d in zip(arr, dur):
        while next_mon <= a:
            monitor(next_mon); next_mon += P["monitor_s"]
        advance(a)
        counted += (a >= warm)
        if active < running * cap:
            active += 1; heapq.heappush(ends, a + d)
        else:
            blocked += (a >= warm)
    while next_mon <= P["horizon_s"]:
        monitor(next_mon); next_mon += P["monitor_s"]
    advance(P["horizon_s"])
    return blocked / max(1, counted), prov_ch_s / 3600.0, trace


def ci95(x):
    x = np.asarray(x, float)
    return x.mean(), 1.96 * x.std(ddof=1) / math.sqrt(len(x))


def erlang_b(A, N):
    b = 1.0
    for k in range(1, N + 1):
        b = A * b / (k + A * b)
    return b


# ----------------------------------------------------------------- A. validation
def part_A():
    print("\n=== A. Simulator validation vs Erlang-B ===")
    H, hold = 12 * 3600, PARAMS["hold_mean_s"]   # longer run + 30-min warm-up
    rows = []
    for lam, N in [(0.5, 100), (0.5, 90), (1.0, 190)]:
        A = lam * hold
        sims = []
        for r in range(PARAMS["reps"]):
            rng = np.random.default_rng(1000 + r)
            arr, dur = gen_arrivals(rng, lambda t: lam, H, hold)
            b, _, _ = simulate(arr, dur, cap=N, delay=0, auto=False, init_inst=1, warm=1800)
            sims.append(b)
        m, h = ci95(sims)
        th = erlang_b(A, N)
        rows.append(dict(offered_erl=A, channels=N, erlangB=th, sim=m, ci=h))
        print(f"A={A:5.0f} E  N={N:4d}  Erlang-B={th*100:6.2f}%  sim={m*100:6.2f}% +/- {h*100:.2f}")
    return rows


# ----------------------------------------------------------------- B. scalability
def run_arch(name, cfg, arrs):
    res = [simulate(a, d, cfg["cap"], cfg["delay"], cfg["auto"], cfg["init"],
                    min_inst=cfg.get("min", 1)) for a, d in arrs]
    return [r[0] for r in res], [r[1] for r in res]


def part_B():
    print("\n=== B. Autoscaling under burst (paired replications) ===")
    H, hold = PARAMS["horizon_s"], PARAMS["hold_mean_s"]
    arrs = [gen_arrivals(np.random.default_rng(2000 + r), load_profile, H, hold)
            for r in range(PARAMS["reps"])]
    peak_erl = max(load_profile(t) for t in range(0, H, 10)) * hold
    mean_erl = np.mean([load_profile(t) for t in range(0, H, 10)]) * hold
    print(f"offered load: mean {mean_erl:.0f} E, peak {peak_erl:.0f} E; mean calls/rep {np.mean([len(a[0]) for a in arrs]):.0f}")
    configs = {
        "Static, sized for mean load":  dict(cap=int(mean_erl * 1.2), delay=0, auto=False, init=1),
        "Static, sized for peak":       dict(cap=int(peak_erl * 1.15), delay=0, auto=False, init=1),
        "VM autoscale":   dict(**ARCH["VM autoscale"], init=2),
        "Container autoscale": dict(**ARCH["Container autoscale"], init=8),
    }
    out = {}
    for name, cfg in configs.items():
        b, c = run_arch(name, cfg, arrs)
        bm, bh = ci95(b); cm, ch = ci95(c)
        out[name] = dict(block=bm, block_ci=bh, cost=cm, cost_ci=ch)
        print(f"{name:30s} blocked {bm*100:6.2f}% +/-{bh*100:.2f}   channel-hours {cm:8.0f} +/-{ch:.0f}")
    # trace plot for one replication
    a, d = arrs[0]
    plt.figure(figsize=(8, 3.6))
    for name, col in [("VM autoscale", "tab:red"), ("Container autoscale", "tab:blue")]:
        cfg = configs[name]
        _, _, tr = simulate(a, d, cfg["cap"], cfg["delay"], True, cfg["init"], record=True)
        t, act, capy = zip(*tr)
        plt.plot(np.array(t) / 3600, capy, color=col, label=f"{name}: capacity")
    plt.plot(np.array(t) / 3600, act, color="k", lw=1, label="active calls")
    plt.xlabel("time (h)"); plt.ylabel("concurrent calls"); plt.legend(fontsize=8)
    plt.title("Capacity vs demand around the campaign burst (t = 2 h)")
    plt.tight_layout(); plt.savefig(OUT + "fig_autoscale_trace" + TAG + ".png", dpi=200); plt.close()
    return out, arrs


# ----------------------------------------------------------------- C. sensitivity
def part_C(arrs):
    print("\n=== C. Sensitivity: blocking vs scale-out delay ===")
    delays = [5, 10, 30, 60, 120, 180, 300]
    res = {}
    for cap, lbl, init in [(200, "200-call instances", 2), (50, "50-call instances", 8)]:
        ys, es = [], []
        for dly in delays:
            b, _ = run_arch(lbl, dict(cap=cap, delay=dly, auto=True, init=init), arrs)
            m, h = ci95(b); ys.append(m); es.append(h)
        res[lbl] = (ys, es)
        print(lbl, " ".join(f"{d}s:{y*100:.2f}%" for d, y in zip(delays, ys)))
    plt.figure(figsize=(6.5, 3.8))
    for lbl, (ys, es) in res.items():
        plt.errorbar(delays, np.array(ys) * 100, yerr=np.array(es) * 100, marker="o", capsize=3, label=lbl)
    plt.xlabel("instance start-up delay (s)"); plt.ylabel("blocked calls (%)")
    plt.legend(); plt.title("Effect of start-up delay and instance granularity")
    plt.tight_layout(); plt.savefig(OUT + "fig_sensitivity" + TAG + ".png", dpi=200); plt.close()
    return {"delays": delays, **{k: v[0] for k, v in res.items()}}


# ----------------------------------------------------------------- D. availability
def kofn(a, n, m):
    return sum(math.comb(n, j) * a**j * (1 - a)**(n - j) for j in range(m, n + 1))


def mc_ap(mtbf, mttr, tfo, years, rng):
    """Monte Carlo of 1+1 active-passive: outage = both down + failover time per active failure."""
    down = 0.0
    Y = 8760 * 3600.0
    for _ in range(years):
        # build down intervals for 2 nodes
        iv = []
        for _n in range(2):
            t, lst = 0.0, []
            while True:
                t += rng.exponential(mtbf * 3600)
                if t >= Y: break
                r = rng.exponential(mttr)
                lst.append((t, min(Y, t + r))); t += r
            iv.append(lst)
        ev = sorted([(s, 1) for s, e in iv[0] + iv[1]] + [(e, -1) for s, e in iv[0] + iv[1]])
        c, last = 0, 0.0
        for tt, d in ev:
            if c >= 2: down += tt - last
            c += d; last = tt
        # failover outage: each primary failure while standby is up
        down += tfo * sum(1 for s, e in iv[0] if not any(s2 <= s < e2 for s2, e2 in iv[1]))
    return down / years / 60.0   # minutes per year


def part_D():
    print("\n=== D. Availability model ===")
    MTBF_H = AV['mtbf_h']
    cfgs = [   # name, n, m, MTTR_s, detect_s, mode
        ("Single VM",                1, 1, AV["vm_mttr_s"], 0,  "single"),
        ("Single container",         1, 1, AV["ct_mttr_s"],  0,  "single"),
        ("VM active-passive (1+1)",  2, 1, AV["vm_mttr_s"], 30, "ap"),
        ("VM active-active (2 of 3)", 3, 2, AV["vm_mttr_s"], 5,  "aa"),
        ("Container (2 of 3)",       3, 2, AV["ct_mttr_s"],  5,  "aa"),
    ]
    rows = []
    for name, n, m, mttr, det, mode in cfgs:
        a = MTBF_H * 3600 / (MTBF_H * 3600 + mttr)
        U = 1 - kofn(a, n, m)                          # structural unavailability
        fails_per_year = n * 8760 / MTBF_H
        if mode == "ap":                               # full outage while standby takes over
            U += (8760 / MTBF_H) * det / (8760 * 3600)
        mins = U * 8760 * 60
        # calls dropped on a node failure = share of traffic on the failed node
        drop = 1.0 if n == 1 else (0.0 if mode == "ap" else 1.0 / n)
        if mode == "ap": drop = 1.0
        rows.append(dict(name=name, avail=1 - U, downtime_min_yr=mins,
                         failures_yr=fails_per_year, calls_dropped_per_failure=drop))
        print(f"{name:28s} availability {100*(1-U):.6f}%  downtime {mins:9.4f} min/yr ({mins*60:8.2f} s/yr)  calls hit per failure {drop*100:.0f}%")
    # Monte Carlo cross-check at ACCELERATED failure rates (so failures actually occur)
    rng = np.random.default_rng(7)
    mtbf, mttr, tfo = 20.0, 900.0, 30.0
    a = mtbf * 3600 / (mtbf * 3600 + mttr)
    U = 1 - kofn(a, 2, 1) + (8760 / mtbf) * tfo / (8760 * 3600)
    an = U * 8760 * 60
    mc = mc_ap(mtbf, mttr, tfo, 400, rng)
    print(f"Cross-check 1+1 (accelerated MTBF=20h): analytic {an:.1f} min/yr vs Monte Carlo {mc:.1f} min/yr")
    plt.figure(figsize=(7, 3.6))
    names = [r["name"] for r in rows]; vals = [max(r["downtime_min_yr"], 1e-4) for r in rows]
    plt.barh(names, vals, color="tab:green"); plt.xscale("log"); plt.gca().invert_yaxis()
    plt.xlabel("expected downtime (min/year, log scale)"); plt.title("Modelled availability by redundancy design")
    plt.tight_layout(); plt.savefig(OUT + "fig_availability" + TAG + ".png", dpi=200); plt.close()
    return dict(rows=rows, check=dict(analytic=an, mc=mc))


# ----------------------------------------------------------------- E. extra sensitivity
def part_E():
    print("\n=== E. Extra sensitivity: burst size and availability inputs ===")
    H, hold = PARAMS["horizon_s"], PARAMS["hold_mean_s"]
    out = {"burst": {}, "avail": {}}
    saved = PARAMS["burst_rate"]
    bursts = [0.0, 1.25, 2.5, 5.0]
    for b in bursts:
        PARAMS["burst_rate"] = b
        arrs = [gen_arrivals(np.random.default_rng(3000 + r), load_profile, H, hold) for r in range(PARAMS["reps"])]
        row = {}
        for name, cfg in [("VM autoscale", dict(**ARCH["VM autoscale"], init=2)),
                          ("Container autoscale", dict(**ARCH["Container autoscale"], init=8))]:
            bl, cost = run_arch(name, cfg, arrs)
            m, h = ci95(bl); cm, _ = ci95(cost)
            row[name] = dict(block=m, block_ci=h, cost=cm)
        out["burst"][str(b)] = row
        print(f"burst +{b:4.2f} calls/s  VM {row['VM autoscale']['block']*100:6.3f}% | container {row['Container autoscale']['block']*100:6.3f}%")
    PARAMS["burst_rate"] = saved
    plt.figure(figsize=(6.5, 3.8))
    for name, col in [("VM autoscale", "tab:red"), ("Container autoscale", "tab:blue")]:
        ys = [out["burst"][str(b)][name]["block"] * 100 for b in bursts]
        es = [out["burst"][str(b)][name]["block_ci"] * 100 for b in bursts]
        plt.errorbar(bursts, ys, yerr=es, marker="o", capsize=3, color=col, label=name)
    plt.xlabel("campaign burst size (extra calls/s)"); plt.ylabel("blocked calls (%)")
    plt.title("Effect of burst size on blocking"); plt.legend(); plt.tight_layout()
    plt.savefig(OUT + "fig_burst_sensitivity" + TAG + ".png", dpi=200); plt.close()

    # availability: downtime vs recovery time for single node and 2-of-3, for several MTBFs
    mttrs = [10, 30, 60, 120, 300, 900, 1800]
    plt.figure(figsize=(6.8, 3.9))
    for mtbf, ls in [(500.0, ":"), (2000.0, "-"), (8000.0, "--")]:
        one, two = [], []
        for m in mttrs:
            a = mtbf * 3600 / (mtbf * 3600 + m)
            one.append((1 - a) * 8760 * 60); two.append((1 - kofn(a, 3, 2)) * 8760 * 60)
        plt.plot(mttrs, one, ls, color="tab:red", marker="o", label=f"single node, MTBF {mtbf:.0f} h")
        plt.plot(mttrs, two, ls, color="tab:green", marker="s", label=f"2-of-3, MTBF {mtbf:.0f} h")
        out["avail"][f"mtbf_{mtbf:.0f}"] = dict(mttr_s=mttrs, single_min_yr=one, two_of_three_min_yr=two)
    plt.xscale("log"); plt.yscale("log"); plt.xlabel("recovery time per failure (s)")
    plt.ylabel("expected downtime (min/year)"); plt.legend(fontsize=6.5, ncol=2)
    plt.title("Availability sensitivity to recovery time and MTBF"); plt.tight_layout()
    plt.savefig(OUT + "fig_avail_sensitivity" + TAG + ".png", dpi=200); plt.close()
    for mtbf in (500, 2000, 8000):
        d = out["avail"][f"mtbf_{mtbf}"]
        print(f"MTBF {mtbf:5d} h  single node @60s: {d['single_min_yr'][2]:8.2f} min/yr | @900s: {d['single_min_yr'][5]:8.2f} | 2-of-3 @900s: {d['two_of_three_min_yr'][5]*60:.3f} s/yr")
    return out


def apply_measured(path):
    """Override assumed inputs with values measured in the practical lab (analyze.py -> measured_params.json)."""
    m = json.load(open(path)); used = {}
    if "vm_startup_median_s" in m:
        ARCH["VM autoscale"]["delay"] = m["vm_startup_median_s"]; used["vm_delay_s"] = m["vm_startup_median_s"]
    if "docker_startup_median_s" in m:
        ARCH["Container autoscale"]["delay"] = m["docker_startup_median_s"]; used["container_delay_s"] = m["docker_startup_median_s"]
    if "vm_recovery_median_s" in m:
        AV["vm_mttr_s"] = m["vm_recovery_median_s"]; used["vm_mttr_s"] = m["vm_recovery_median_s"]
    if "docker_recovery_median_s" in m:
        AV["ct_mttr_s"] = m["docker_recovery_median_s"]; used["container_mttr_s"] = m["docker_recovery_median_s"]
    print("Using MEASURED inputs:", used)
    return used


if __name__ == "__main__":
    import argparse, sys
    ap = argparse.ArgumentParser(); ap.add_argument("--params", help="measured_params.json from the practical lab")
    ap.add_argument("--tag", default="", help="suffix for output files, e.g. _measured")
    args = ap.parse_args()
    if args.params:
        apply_measured(args.params)
        args.tag = args.tag or "_measured"
    TAG = args.tag
    results = {"params": PARAMS, "arch": ARCH, "avail_inputs": AV}
    results["A"] = part_A()
    results["B"], arrs = part_B()
    results["C"] = part_C(arrs)
    results["D"] = part_D()
    results["E"] = part_E()
    json.dump(results, open(OUT + f"results{TAG}.json", "w"), indent=2, default=float)
    print(f"\nSaved results{TAG}.json and figures.")
