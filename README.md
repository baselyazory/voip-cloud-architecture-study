# Cloud VoIP Architectures for Contact Centers: Simulation and Practical Lab

Code that accompanies the research paper **"A Comparative Study of Cloud-Based VoIP Architectures for Contact Center
Systems Regarding Performance, Scalability, and Availability"** (Basel Majdi Elyazouri, Islamic University of Gaza,
course ICTS 6302, Advanced Software Engineering, supervisor Dr. Abdelkareem Alashqar).

> **Important:** this is a *model-based* study. Every input of the simulator is an assumption (listed in `voip_sim.py`, `PARAMS`, `ARCH`, `AV`).
> The results describe the model, not measurements of real products.

## What is in this repository
| Path | Content |
|---|---|
| `voip_sim.py` | Simulation of VM vs container autoscaling under a contact-center burst, and an availability model |
| `output/` | Results (`results.json`) and figures produced by the last run |
| `practical_lab/` | Tools for a small real experiment (Docker vs VM, Kamailio): load generator, probe, monitor, analysis, README |
| `requirements.txt` | Python packages |

## Run the simulation
```
pip install -r requirements.txt
python voip_sim.py
```
It takes about 20 seconds and writes `output/results.json` and the figures. To use values measured in the practical lab:
```
python voip_sim.py --params practical_lab/results/measured_params.json
```

## What the simulator does
- **A. Validation:** simulated call blocking compared with the Erlang-B formula.
- **B. Scalability:** four static/autoscaled configurations under a 4-hour day with a 10-minute campaign burst (30 paired runs, 95% confidence intervals).
- **C. Sensitivity:** blocking versus instance start-up delay.
- **D. Availability:** single VM, single container, active-passive pair, and 2-of-3 designs (analytic k-of-n model checked by Monte Carlo).
- **E. Extra sensitivity:** burst size, MTBF, and recovery time.

## Practical lab
See `practical_lab/README.md`. The tools were tested against a stand-in SIP server; the Docker/VM parts must be run on your own computer.

## Citation
Elyazouri, B. M., "A Comparative Study of Cloud-Based VoIP Architectures for Contact Center Systems Regarding Performance, Scalability, and Availability," 2026.
