"""Construct single-board imports with an explicit world-wire assembly manifest."""
from collections import defaultdict
from copy import deepcopy
from pathlib import Path
import tempfile

from .backend import encode, stats, write_atomic
from .layout import place, route
from .model import Board, DesignError, Part
from .technology import RAILS, RELAYS, electrical_check
import json


def partition(board: Board, destination: Path, seed=0, spacing=0, work=None, *, prefix: str | None = None):
    if prefix is not None and (not prefix.strip() or not prefix.isprintable()
                               or any(c in '<>:"/\\|?*' for c in prefix) or prefix in {".",".."}):
        raise DesignError("Partition prefix must be a nonempty filename prefix without path separators or reserved characters")
    if destination.exists() or board.stage != "mapped":
        raise DesignError("Partition export needs a mapped design and a new output directory")
    board.check()
    electrical_check(board)
    relays = [p for p in board.parts if p.kind in RELAYS]
    ports = defaultdict(list)
    for p in board.parts:
        if p.kind == "connector":
            ports[p.nets[0]].append(p)
    consumers = defaultdict(set)
    for i, p in enumerate(relays):
        for n in p.nets:
            consumers[n].add(i)
    # Several RTL ports can alias one conductor. Prefer the driving input label.
    names = {n: min(connectors, key=lambda p: p.group != "input").label
             for n, connectors in ports.items()}
    names.update(RAILS)
    reserved = {p.label for connectors in ports.values() for p in connectors} | set(RAILS.values())
    number = 0
    for n in sorted(consumers.keys() - names.keys()):
        while f"N{number}" in reserved:
            number += 1
        names[n] = f"N{number}"
        number += 1
    pinmap = defaultdict(list)
    report = []
    total = 0

    def fragment(start, end):
        parts = deepcopy(relays[start:end])
        produced = {p.nets[3] for p in parts}
        used = {n for p in parts for n in p.nets}
        # Include direct aliases and unused external inputs on the first board.
        if start == 0:
            used.update(n for n in ports if not consumers[n])
        indices = set(range(start, end))
        for n in sorted(used):
            if not (ports[n] or consumers[n]-indices):
                continue
            role = "supply" if n in RAILS else ("output" if n in produced else "input")
            parts.append(Part("connector", [n], role, names[n]))
        result = Board(f"{board.name}_{start}", parts, {"supply_voltage": board.metrics["supply_voltage"]},
                       board.width, board.height)
        return route(place(result, spacing, seed), seed)

    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        out = Path(tmp)/"package"
        out.mkdir()
        start = 0
        while start < len(relays) or not report:
            last_error = None
            sizes = range(min(6, len(relays)-start), 0, -1) if relays else [0]
            for size in sizes:
                try:
                    item = fragment(start, start+size)
                    break
                except DesignError as exc:
                    last_error = exc
            else:
                raise DesignError(f"Cannot place partition starting at relay {start}: {last_error}")
            stem = f"{prefix or 'board'}_{len(report)+1:04}"
            if prefix is not None:
                item.name = stem
            filename = stem + ".nbt"
            total += len(item.parts)
            if total > board.metrics["component_limit"]:
                raise DesignError(f"Partition connectors and vias exceed component budget at {filename}")
            write_atomic(out/filename, encode(item))
            if work is not None:
                write_atomic(work/(Path(filename).stem+".routed.json"), json.dumps(item.to_dict()).encode())
            for p in item.parts:
                if p.kind == "connector":
                    pinmap[p.nets[0]].append({"board": filename, "terminal": p.label})
            report.append({"file": filename, **stats(item)})
            start += size
        manifest = {"target": board.target, "name": board.name, "supply_voltage": board.metrics["supply_voltage"],
                    "boards": report, "total_components": total, "digital": board.metrics,
                    "junctions": [{"net": names[n], "external": [{"port": p.label, "role": p.group} for p in ports[n]],
                                  "terminals": endpoints} for n, endpoints in sorted(pinmap.items())]}
        write_atomic(out/"wiring.json", json.dumps(manifest, indent=2).encode())
        out.rename(destination)
    return {"boards": len(report), "total_components": total, "manifest": str(destination/"wiring.json")}
