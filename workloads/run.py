#!/usr/bin/env python3
"""BOLT pilot and held-out evaluation. Run from an unprivileged Linux shell."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import shlex
import shutil
import statistics
import subprocess as sp
import sys
import time

from stats import summary, write_matrix
from workloads import APPS, ROOT, workload

WORK = ROOT / "work"
COMMON = ["-reorder-blocks=ext-tsp", "-reorder-functions=cdsort", "-dyno-stats"]
CONFIGS = {"off": ["-align-blocks=false"]}
for k in (16, 32, 64):
    CONFIGS[f"b{k}"] = ["-align-blocks", f"-block-alignment={k}"]


for name, mode in (("split", "profile2"), ("cdsplit", "cdsplit")):
    CONFIGS[name] = CONFIGS["b16"] + ["-split-functions", "-split-all-cold", "-split-strategy=" + mode]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def text_info(path):
    # Compare code bytes and addresses, including cold fragments.
    out = sp.check_output(["readelf", "-SW", path], text=True)
    sections = {}
    pat = r"\[\s*\d+\]\s+(\.text\S*)\s+PROGBITS\s+([\da-fA-F]+)\s+([\da-fA-F]+)\s+([\da-fA-F]+)"
    with path.open("rb") as f:
        for name, addr, start, size in re.findall(pat, out):
            f.seek(int(start, 16))
            data = f.read(int(size, 16))
            if len(data) != int(size, 16):
                raise ValueError(f"Invalid {name} in {path}")
            sections[name] = {"address": hex(int(addr, 16)), "bytes": len(data),
                              "sha256": hashlib.sha256(data).hexdigest()}
    if ".text" not in sections:
        raise ValueError(f"Cannot locate .text in {path}")
    return sections


def logged(cmd, logfile, required=True, quiet=False):
    with logfile.open("w") as f:
        print(shlex.join(map(str, cmd)), file=f, flush=True)
        p = sp.run(cmd, stdout=sp.DEVNULL if quiet else f, stderr=f)
    if p.returncode:
        if required:
            raise SystemExit(f"Command failed. See {logfile}")
        print(f"Optional diagnostic unavailable. See {logfile}", file=sys.stderr)


def metadata(out, cpu, bolt):
    with (out / "machine.txt").open("w") as f:
        print(f"profile=BOLT instrumentation, no perf counters\ncpu={cpu}\ncmd={shlex.join(sys.argv)}\n{platform.platform()}", file=f)
        for cmd in (["lscpu"], [os.environ.get("CC", "clang"), "--version"], [bolt, "--version"]):
            if shutil.which(str(cmd[0])):
                sp.run(cmd, stdout=f, stderr=sp.STDOUT)
        for path in (Path("/proc/sys/kernel/perf_event_paranoid"),
                     Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list"),
                     Path(f"/sys/devices/system/cpu/cpu{cpu}/cpufreq/scaling_governor")):
            if path.is_file():
                print(path, path.read_text().strip(), file=f)
        print("llvm base", (WORK / "llvm.sha").read_text().strip(), file=f)
        print("bolt sha256", sha(bolt), file=f)


def profile(d, src, case, tools, scale):
    # Only this copy runs with instrumentation. Timed variants all start from src.
    argv = workload(case, "train", d, scale)
    fd = d / "prof.fdata"
    inst = d / "training.inst"
    runtime = Path((WORK / "runtimepath").read_text().strip())
    logged([tools / "llvm-bolt", src, "-instrument", "-o", inst,
            f"-instrumentation-file={fd}", f"-instrumentation-binpath={inst}",
            f"-runtime-instrumentation-lib={runtime}"], d / "instrument.log")
    expected = sp.check_output([src, *argv])
    with (d / "train.log").open("w") as log:
        print(shlex.join(map(str, [inst, *argv])), file=log, flush=True)
        got = sp.run([inst, *argv], stdout=sp.PIPE, stderr=log)
    if got.returncode or not expected or got.stdout != expected:
        raise SystemExit(f"Instrumented training failed or changed output. See {d}/train.log")
    if not fd.is_file() or not fd.stat().st_size:
        raise SystemExit(f"Missing or empty {fd}. See instrument.log and train.log in {d}")
    (d / "train.check.json").write_text(json.dumps({
        "profile": "bolt-instrument", "scale": scale, "argv": argv,
        "runtime_sha256": sha(runtime), "stdout_sha256": hashlib.sha256(expected).hexdigest(),
        "fdata_bytes": fd.stat().st_size}, indent=2))
    return fd


def rewrite(d, name, bolt, src, fd, flags):
    target = d / name
    logged([bolt, src, "-o", target, f"-data={fd}", *COMMON, *flags], d / f"{name}.log")
    return target


def check_output(src, bins, argv, log):
    ref = sp.check_output([src, *argv])
    if not ref:
        raise SystemExit(f"Empty reference output for {src}")
    log.write_text(json.dumps({"argv": argv, "reference": hashlib.sha256(ref).hexdigest(),
                               "length": len(ref)}, indent=2))
    for name, exe in bins.items():
        if exe == src:
            continue
        if sp.check_output([exe, *argv]) != ref:
            raise SystemExit(f"Output mismatch for {exe} ({log}). Do not report timings.")


def measure(d, case, phase, src, bins, a, report, base):
    argv = workload(case, phase, d, a.scale)
    check_output(src, bins, argv, d / f"{phase}.check.json")
    paths = dict(bins)
    if phase == "dev":
        paths["aa"] = paths[base]
    rng = random.Random(a.seed + sum(map(ord, case + phase)))
    rows = []
    with (d / f"{phase}.times.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["round", "position", "variant", "wall_ns"])
        for i in range(-a.warmups, a.rounds):
            order = list(paths)
            rng.shuffle(order)
            row = {}
            for pos, name in enumerate(order):
                cmd = [paths[name], *argv]
                start = time.perf_counter_ns()
                sp.run(cmd, check=True, stdout=sp.DEVNULL)
                row[name] = time.perf_counter_ns() - start
                if i >= 0:
                    w.writerow([i, pos, name, row[name]])
                    f.flush()
            if i >= 0:
                rows.append(row)
    comparisons = [(key, base) for key in paths if key != base]
    if phase != "dev":
        comparisons.extend([("on", key) for key in CONFIGS])
    else:
        comparisons.append(("cdsplit", "split"))
    for name, control in comparisons:
        ms = round(statistics.median(row[name] for row in rows) / 1e6, 3)
        ref_ms = round(statistics.median(row[control] for row in rows) / 1e6, 3)
        med, lo, hi = summary(rows, name, control, a.seed)
        report.writerow([case, phase, name, control, len(rows), ms, ref_ms, med, lo, hi])
        print(f"{case}/{phase} {name} vs {control}  {med:+.2f}% [{lo:+.2f}, {hi:+.2f}]  base {ref_ms:.0f} ms", flush=True)


def run_case(a, out, tools, case, report):
    d = out / case
    d.mkdir()
    src = WORK / "bin" / APPS[case]
    baseline = tools / "llvm-bolt"
    cfg = {"profile": "bolt-instrument", "input_sha256": sha(src), "common": COMMON, "scale": a.scale, "case": case, "configurations": CONFIGS,
           "task": sha(ROOT / "task.lua"), "generator": sha(ROOT / "workloads.py")}
    if a.mode == "pilot":
        fd = profile(d, src, case, tools, a.scale * (1 if case == "sort" else 4))
        bins = {name: rewrite(d, name, baseline, src, fd, flags) for name, flags in CONFIGS.items()}
        cfg.update({"profile_sha256": sha(fd), "bins": {k: sha(v) for k, v in bins.items()}})
        base = "b16"
        phases = ["dev"]
    else:
        old = a.pilot.resolve() / case
        recorded = json.loads((old / "meta.json").read_text())
        fd = old / "prof.fdata"
        bins = {k: old / k for k in CONFIGS}
        cfg.update({"profile_sha256": sha(fd), "bins": {k: sha(v) for k, v in bins.items()}})
        if cfg != recorded:
            raise SystemExit(f"Input, profile, scale or baseline changed for {case}. Check pilot directory.")
        bins["patched_off"] = rewrite(d, "patched_off", a.patched, src, fd, CONFIGS[a.target])
        bins["on"] = rewrite(d, "on", a.patched, src, fd, CONFIGS[a.target] + a.flag)
        base = "patched_off"
        phases = ["test"] + (["shift"] if case in ("lua", "multi", "sql") else [])
    (d / "meta.json").write_text(json.dumps(cfg, indent=2))
    bins["orig"] = src
    info = {k: text_info(v) for k, v in bins.items()}
    (d / "text.json").write_text(json.dumps(info, indent=2))
    if a.mode == "final":
        (d / "comparison.json").write_text(json.dumps({"target": a.target, "flag": a.flag,
            "pilot": str(old), "patched_off": sha(bins[base]), "on": sha(bins["on"])}, indent=2))
    if a.mode == "final" and info[base] != info[a.target]:
        raise SystemExit(f"{case}: patched option OFF changed .text. Check {d}/text.json before benchmarking.")
    if a.mode == "final" and case == "sort" and info["on"] != info[base]:
        print("WARNING: sort .text changed. Check eligibility before calling it a negative control.", flush=True)
    check_output(src, bins, workload(case, "tiny", d), d / "tiny.check.json")
    for phase in phases:
        measure(d, case, phase, src, bins, a, report, base)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["pilot", "final"])
    p.add_argument("--cpu", type=int)
    p.add_argument("--cases", nargs="+", default=list(APPS), choices=list(APPS))
    p.add_argument("--out", type=Path)
    p.add_argument("--pilot", type=Path, default=ROOT / "runs" / "pilot")
    p.add_argument("--patched", type=Path)
    p.add_argument("--target", choices=list(CONFIGS), default="b16",
                   help="baseline for the new option during final evaluation")
    p.add_argument("--flag", action="append", help="new flag, e.g. --flag=-my-option")
    p.add_argument("--rounds", type=int)
    p.add_argument("--warmups", type=int, default=2)
    p.add_argument("--scale", type=float, default=1.0)
    p.add_argument("--seed", type=int, default=7103)
    p.add_argument("--stat", action="store_true", help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.stat:
        p.error("This package uses BOLT instrumentation without perf. Remove --stat.")
    if a.mode == "final":
        if not a.patched or not a.flag:
            p.error("final requires --patched path/to/llvm-bolt and --flag=-your-option")
        a.patched = a.patched.resolve()
    if a.rounds is None:
        a.rounds = 7 if a.mode == "pilot" else 25
    if a.rounds < 2 or a.warmups < 0 or not (0 < a.scale <= 5) or len(set(a.cases)) != len(a.cases):
        p.error("Use rounds >= 2, warmups >= 0, 0 < scale <= 5 and distinct cases")
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        p.error("Use native Linux x86-64 for BOLT instrumentation.")
    allowed = os.sched_getaffinity(0)
    cpu = min(allowed) if a.cpu is None else a.cpu
    if cpu not in allowed:
        p.error(f"Choose an allowed CPU from {sorted(allowed)}")
    os.sched_setaffinity(0, {cpu})
    os.environ["LC_ALL"] = "C"
    tools = Path((WORK / "toolpath").read_text().strip())
    out = (a.out or ROOT / "runs" / a.mode).resolve()
    if out.exists():
        p.error(f"{out} exists. Use --out with a new directory to preserve earlier runs.")
    out.mkdir(parents=True)
    metadata(out, cpu, a.patched or tools / "llvm-bolt")
    print(f"CPU {cpu}, {a.rounds} paired rounds. Saving to {out}", flush=True)
    with (out / "summary.csv").open("w", newline="") as f:
        report = csv.writer(f)
        report.writerow(["case", "input", "variant", "reference", "n", "median_ms",
                         "ref_median_ms", "reduction_pct", "ci95_low", "ci95_high"])
        for case in a.cases:
            run_case(a, out, tools, case, report)
            f.flush()
            write_matrix(out, a.mode, a.target)
    print("Overview:", out / "summary.md")


if __name__ == "__main__":
    main()
