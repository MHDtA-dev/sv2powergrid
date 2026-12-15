"""Installable command-line entry points."""
import argparse
from copy import deepcopy
import json
import logging
from pathlib import Path
import sys
import tempfile

from . import backend
from .frontend import doctor, synthesize
from .layout import place, route
from .partition import partition
from .create_schematic import DATA_VERSIONS, export_world
from .model import Board, DesignError, TARGET, parse_design
from .technology import lower


def parser():
    p = argparse.ArgumentParser(prog="sv2powergrid")
    subs = p.add_subparsers(dest="cmd", required=True)
    for name in ("doctor", "synth", "map", "place", "route", "export", "inspect", "validate", "stats"):
        sub = subs.add_parser(name)
        sub.add_argument("--verbose", action="store_true")
        sub.add_argument("--target", choices=[TARGET, "0.6.2"], default=TARGET)
        if name in ("doctor", "synth"):
            sub.add_argument("--yosys", default="yosys")
        if name == "synth":
            sub.add_argument("--partition", action="store_true",
                             help="Export an assembly directory of wired boards")
            sub.add_argument("--create-schematic", action="store_true",
                             help="Export one prewired Create Creative structure (.nbt); implies partitioning")
            sub.add_argument("--minecraft-version", choices=DATA_VERSIONS, default="1.21.1",
                             help="Minecraft version for Create schematic output (default: 1.21.1)")
            sub.add_argument("--partition-prefix", metavar="NAME",
                             help="Name partition boards NAME_0001.nbt, NAME_0002.nbt, ...")
            sub.add_argument("sources", nargs="+")
            sub.add_argument("-I", "--include", action="append", default=[])
            sub.add_argument("-D", "--define", action="append", default=[])
            sub.add_argument("-P", "--parameter", action="append", default=[])
            sub.add_argument("--keep-intermediates", action="store_true")
            sub.add_argument("--intermediate-dir", type=Path)
            sub.add_argument("--max-memory-bits", type=int, default=256)
            sub.add_argument("--external-module", action="append", default=[],
                             help="Expose an explicitly declared black-box module as board ports")
            sub.add_argument("--memory", choices=["register", "compact", "rom"], default="register")
            sub.add_argument("--opt", choices=["balanced", "min-components",
                             "min-depth", "min-area", "min-simulation-cost"], default="balanced")
        elif name != "doctor":
            sub.add_argument("input", type=Path)
        if name in ("synth", "map"):
            sub.add_argument("--top", required=True)
            sub.add_argument("--technology", choices=["relay"], default="relay")
            sub.add_argument("--clock", action="append", default=[], metavar="PORT",
                             help="Require flip-flops to use these external clock ports")
            sub.add_argument("--supply-voltage", type=float, default=15.0)
            sub.add_argument("--max-components", type=int, default=100000)
        if name in ("synth", "place"):
            sub.add_argument("--board", default="16x16", metavar="WxH")
            sub.add_argument("--spacing", type=int, default=0)
        if name in ("synth", "place", "route"):
            sub.add_argument("--seed", type=int, default=0)
        if name in ("synth", "map", "place", "route", "export"):
            sub.add_argument("-o", "--output", required=True, type=Path)
        if name in ("synth", "export"):
            sub.add_argument("--report", type=Path)
        if name == "validate":
            sub.add_argument("--against", type=Path, help="Compare with a routed electrical JSON file")
    return p


def save_json(path, data):
    backend.write_atomic(path, (json.dumps(data, indent=2)+"\n").encode())


def map_json(data, top, limit, voltage=15.0, compact=False, clocks=()):
    if top not in data["modules"]:
        raise DesignError(f"No such top module {top}")
    return lower(parse_design({"modules": {top: data["modules"][top]}})[top], limit, voltage, compact, clocks)


def run(a, temp):
    if a.cmd == "doctor":
        result = doctor(a.yosys)
        result.update(target=TARGET, format_version=2)
        return result
    if a.cmd in ("inspect", "validate") or (a.cmd == "stats" and a.input.suffix == ".nbt"):
        raw = a.input.read_bytes()
        doc = backend.decode(raw)
        result = backend.inspect(doc)
        if a.cmd != "inspect":
            pads, edges, groups = backend.geometry(doc)
            result.update(terminals=len(pads), trace_segments=len(edges), nets=len(groups))
            if getattr(a, "against", None):
                expected = Board.load(json.loads(a.against.read_text()))
                template = backend.decode(backend.encode(expected))
                # UUID is optional and may be assigned on import.

                def signature(d):
                    return [(str(c["Id"]), int(c["X"]), int(c["Y"]), dict(c.get("Properties", {})))
                            for c in d["Components"]]
                if signature(doc) != signature(template) or set(edges) != set(expected.edges):
                    raise DesignError("Native schematic differs from reference components or copper")
        return result
    if a.cmd in ("synth", "export"):
        if (not getattr(a, "partition", False) or getattr(a, "create_schematic", False)) and a.output.suffix != ".nbt":
            raise DesignError("Power Grid board files must end in .nbt")
        if a.report and getattr(a, "partition", False) and a.report.resolve().is_relative_to(a.output.resolve()):
            raise DesignError("Write the separate report outside the assembly directory")
        if a.report and a.report.resolve() == a.output.resolve():
            raise DesignError("Report and board need different paths")
    if a.cmd == "synth":
        if a.partition_prefix is not None and not (a.partition or a.create_schematic):
            raise DesignError("--partition-prefix requires --partition")
        work = a.intermediate_dir or (a.output.with_suffix(".build") if a.keep_intermediates else temp)
        if work != temp:
            try:
                work.mkdir(parents=True)
            except FileExistsError:
                work = Path(tempfile.mkdtemp(prefix="run-", dir=work))
        if work != temp:
            print(f"Intermediates: {work}", file=sys.stderr)
        deps = doctor(a.yosys)
        synthesize(a.sources, a.top, work, deps, a.include, a.define, a.parameter,
                   a.max_memory_bits, a.opt, a.memory, a.external_module)
        choices = []
        errors = []
        for source in ("digital.json", "optimized.json"):
            try:
                candidate = map_json(json.loads((work/source).read_text()), a.top,
                                     a.max_components, a.supply_voltage, a.memory == "compact", a.clock)
                choices.append((candidate, source))
            except DesignError as exc:
                errors.append(exc)
        if not choices:
            raise errors[0]

        def cost(choice):
            b, _ = choice
            s = backend.stats(b)
            depth = s["combinational_depth"]
            elements = s["estimated_simulator_wire_elements"]
            if a.opt == "min-depth":
                return (depth, len(b.parts))
            if a.opt == "min-simulation-cost":
                return (elements, len(b.parts))
            if a.opt == "balanced":
                return (elements+depth, len(b.parts))
            return (len(b.parts), depth)
        board, selected = min(choices, key=cost)
        board.metrics["selected_netlist"] = selected
        board.metrics["optimization_profile"] = a.opt
        board.metrics["memory_strategy"] = a.memory
        save_json(work/"electrical.json", board.to_dict())
    elif a.cmd == "map":
        board = map_json(json.loads(a.input.read_text()), a.top,
                         a.max_components, a.supply_voltage, clocks=a.clock)
    else:
        board = Board.load(json.loads(a.input.read_text()))
    if a.cmd in ("synth", "place"):
        board.width, board.height = map(int, a.board.lower().split("x"))
        if a.cmd == "synth" and (a.partition or a.create_schematic):
            package = temp/"assembly" if a.create_schematic else a.output
            result = partition(board, package, a.seed, a.spacing, work, prefix=a.partition_prefix)
            if a.create_schematic:
                result = export_world(package, a.output, a.minecraft_version)
            if a.report:
                save_json(a.report, result)
            return result
        if a.cmd == "place":
            place(board, a.spacing, a.seed)
        else:
            mapped = board
            first_failure = None
            for seed in range(a.seed, a.seed+13):
                board = deepcopy(mapped)
                try:
                    place(board, a.spacing, seed)
                    save_json(work/"placed.json", board.to_dict())
                    route(board, seed)
                    break
                except DesignError as exc:
                    if first_failure is None:
                        first_failure = exc
            else:
                raise DesignError(f"{first_failure}. For a larger design use --partition.")
            save_json(work/"routed.json", board.to_dict())
    elif a.cmd == "route":
        route(board, a.seed)
    if a.cmd in ("synth", "export"):
        backend.write_atomic(a.output, backend.encode(board))
        if a.report:
            save_json(a.report, backend.stats(board))
    elif a.cmd != "stats":
        save_json(a.output, board.to_dict())
    return backend.stats(board)


def main(argv=None):
    a = parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            print(json.dumps(run(a, Path(tmp)), indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError, EOFError, IndexError) as exc:
        print(f"sv2powergrid: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
