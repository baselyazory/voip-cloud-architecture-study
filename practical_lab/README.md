# Practical Lab: Docker container vs Virtual Machine for a SIP service

Goal: replace the *assumed* numbers in the simulation (start-up delay, recovery time) with **measured** ones,
and measure call-setup time and CPU/memory under load for the same SIP software in a container and in a VM.

**Status of the tools:** `loadgen.py`, `probe.py`, `monitor.py`, `run_suite.py`, `analyze.py` were tested
against a stand-in SIP server (`mock_target.py`) and work end to end. `Dockerfile`, `kamailio.cfg` and
`vm_setup.sh` could NOT be run where this kit was written (no Docker/VM available). If one fails, send me the error text.

## 0. What you need
- A PC with Docker and a VM tool (VirtualBox / VMware / KVM), 8 GB RAM or more, Python 3.8+ (`pip install numpy matplotlib`).
- Best: a Linux host. On Windows/macOS, Docker Desktop itself runs containers inside a hidden Linux VM, so
  "container vs VM" results are less clean. If you must use Windows, say so in the paper (Threats to validity).
- Close other heavy programs during the runs. Keep the same PC for all runs.

## 1. Build both systems under test (same software, same resources)
**Container**
```
docker build -t voip-lab .
docker run -d --name sut --cpus 2 --memory 2g -p 5060:5060/udp voip-lab
```
**VM:** create an Ubuntu 22.04 VM with **2 vCPU, 2 GB RAM**, a host-only (or bridged) network with a fixed IP
(e.g. 192.168.56.10), copy this folder into it, then inside the VM: `sudo ./vm_setup.sh`.

Check both answer: `python3 probe.py --target 127.0.0.1 --duration 3` (container) and the same with the VM IP.
Write the exact specs (CPU model, RAM, host OS, Docker/VM tool versions) in your paper.

## 2. Experiment E1: start-up time (repeat 10 times per environment)
Linux/macOS/WSL shell. Container:
```
mkdir -p results/docker
for i in $(seq 10); do
  docker rm -f sut >/dev/null 2>&1; sleep 2
  t0=$(date +%s.%N)
  docker run -d --name sut --cpus 2 --memory 2g -p 5060:5060/udp voip-lab >/dev/null
  python3 probe.py --target 127.0.0.1 --wait-ready | awk -v t0=$t0 '{gsub(/\)/,"",$6); print $6 - t0}' >> results/docker/startup.txt
done
```
VM (VirtualBox example; use the equivalent for your tool, with the VM powered off before each run):
```
mkdir -p results/vm
for i in $(seq 10); do
  t0=$(date +%s.%N)
  VBoxManage startvm "ubuntu-sut" --type headless
  python3 probe.py --target 192.168.56.10 --wait-ready --max-wait 600 | awk -v t0=$t0 '{gsub(/\)/,"",$6); print $6 - t0}' >> results/vm/startup.txt
  VBoxManage controlvm "ubuntu-sut" poweroff; sleep 5
done
```
Accuracy is about +/- 0.1 s, fine because the VM/container difference is expected to be much larger.

## 3. Experiment E2: recovery after losing the instance (repeat 10 times)
Container: in one terminal `python3 probe.py --target 127.0.0.1 --duration 60`; in another, after about 10 s:
`docker kill sut; docker rm sut; docker run -d --name sut --cpus 2 --memory 2g -p 5060:5060/udp voip-lab`
VM: probe with the VM IP, and after about 10 s do a hard reset: `VBoxManage controlvm "ubuntu-sut" reset`.
Append each "LONGEST OUTAGE" value (seconds) to `results/<env>/recovery.txt`, one per line.
This is *instance replacement* time. It is what the simulation calls recovery/MTTR for a single node.

## 4. Experiment E3: load test (about 1.5 hours per environment)
Start the CPU monitor **inside** the system under test and leave it running during the whole suite:
```
docker exec -d sut python3 /opt/monitor.py --name kamailio --out /tmp/cpu_docker.csv     # container
python3 /opt/monitor.py --name kamailio --out /tmp/cpu_vm.csv &                         # inside the VM
```
Run the suite from the host (5 rates x 5 repetitions, 60 s each, 10 s calls):
```
python3 run_suite.py --env docker --target 127.0.0.1
python3 run_suite.py --env vm --target 192.168.56.10
```
Then copy the CPU files out (`docker cp sut:/tmp/cpu_docker.csv .`; for the VM use scp or a shared folder).
Make sure host and VM clocks agree (within a couple of seconds). Optional: first test with `--rates 10 --reps 1 --duration 10`.
If `achieved_rate` in a `.meta.json` is clearly below the target rate, the load generator is the bottleneck: lower the top rate.

## 5. Analyze
```
python3 analyze.py --cpu-file docker=cpu_docker.csv --cpu-file vm=cpu_vm.csv
```
Output in `results/`: `summary.csv`, `fig_latency.png`, `fig_cpu.png`, and `measured_params.json`
(medians of start-up and recovery times). Then run the upgraded simulator with those measured values:
```
python3 ../voip_sim.py --params results/measured_params.json
```

## 6. Report honestly
- The system under test is a minimal stateless SIP responder: it measures the signaling path and the platform
  overhead, not a full contact center, and there is no media (RTP). Say this.
- Report medians and 95% confidence intervals, the number of repetitions, and the exact specs of the PC.
- If VM and container results are close, say that. Do not claim a winner the data do not show.
- Port publishing (`-p`) adds NAT overhead for the container; on Linux you can repeat with `--network host` and report both.
