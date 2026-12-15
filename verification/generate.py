"""Rebuild the example catalog and retain stage data for the independent reader."""
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def generate(destination, work):
    destination.mkdir(exist_ok=False, parents=True)
    combos = "inverter nand2 mux2 constants half_adder full_adder rom4 alu8".split()
    sequential = "dff reset_dff fsm serial_add tiny_cpu reg4 counter4 shift8 small_mem regfile reg4_compact".split()
    for name in combos+sequential:
        top = "reg4" if name == "reg4_compact" else name
        file = "combinational.sv" if name in combos else "sequential.sv"
        args = [sys.executable, "-m", "sv2powergrid", "synth", str(ROOT/"examples"/file), "--top", top,
                "--intermediate-dir", str(work/name)]
        package = name in {"alu8", "serial_add", "tiny_cpu", "reg4",
                           "counter4", "shift8", "small_mem", "regfile", "reg4_compact"}
        if package:
            args.append("--partition")
        if name == "reg4_compact":
            args.extend(["--memory", "compact"])
        if name == "rom4":
            args.extend(["--memory", "rom"])
        output = destination/(name if package else name+".nbt")
        subprocess.run([*args, "-o", str(output)], check=True, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("destination", type=Path)
    p.add_argument("work", type=Path)
    options = p.parse_args()
    generate(options.destination, options.work)
