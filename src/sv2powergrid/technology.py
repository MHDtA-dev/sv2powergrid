"""Lower a driven, flattened module to changeover contacts and externally driven rails."""
import json
import re
from collections import Counter
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

from .model import Board, DesignError, Module, Part, valid_bit

LIBRARY = json.loads(Path(__file__).with_name("relay.json").read_text())
LOW, HIGH, MID = "rail:0", "rail:1", "rail:mid"
RAILS = {LOW: "GND", HIGH: "VCC", MID: "VMID"}
RELAYS = {"relay", "polar_relay"}


def net(bit):
    if not valid_bit(bit) or bit in ("x", "z"):
        raise DesignError(f"Cannot physically drive bit {bit!r}")
    return ("rail:" if isinstance(bit, str) else "bit:") + str(bit)


def lower(mod: Module, limit=100000, voltage=15.0, compact=False, clocks=()):
    parts = []
    drivers = {}
    loads = set()
    deps = {}
    input_ports = {}
    clock_edges = {}
    seq = 0
    # A retained clock enable and one gating contact cost three relays per word.
    # Share them only when at least four bits use the same enable and clock.

    def word_key(cell):
        if compact and re.fullmatch(r"\$_DFFE_[PN][PN]_", cell.type):
            return (cell.type, tuple(cell.connections["C"]), tuple(cell.connections["E"]))
        return None
    word_sizes = Counter(word_key(c) for c in mod.cells.values())
    clock_gates = {}

    def drive(n, origin):
        if n in drivers or n in {LOW, HIGH}:
            raise DesignError(f"Multiple drivers on {n}: {origin}")
        drivers[n] = origin

    for name, port in mod.ports.items():
        if port.direction not in {"input", "output"}:
            raise DesignError(f"Unsupported port direction on {name}")
        for label, bit in port.labels(name):
            n = net(bit)
            parts.append(Part("connector", [n], port.direction, label))
            if port.direction == "input":
                drive(n, label)
                input_ports[n] = label
            else:
                loads.add(n)

    for idx, (name, cell) in enumerate(mod.cells.items()):
        code = cell.type.removeprefix("$_").removesuffix("_")
        match = re.fullmatch(r"(DFF|DFFE|SDFF|SDFFE|SDFFCE|DLATCH)_([NP])([NP][01])?([NP])?", code)
        if not cell.type.startswith("$_") or (code not in LIBRARY and not match):
            raise DesignError(f"Unsupported cell {cell.type} at {cell.attributes.get('src', name)}")
        if cell.parameters:
            raise DesignError(f"Unexpected parameters on primitive {cell.type}")
        pins = {}
        for pin, bits in cell.connections.items():
            if len(bits) != 1:
                raise DesignError(f"Expected a scalar {name}.{pin}")
            pins[pin] = net(bits[0])
        out = "Q" if match else "Y"
        driven = pins[out]
        drive(driven, name)
        inputs = {v for k, v in pins.items() if k != out}
        loads.update(inputs)
        deps[driven] = set() if match else inputs
        serial = 0

        def temp():
            nonlocal serial
            serial += 1
            return f"local:{idx}:{serial}"

        def mux(select, off, on, output):
            parts.append(Part("relay", [select, LOW, off, output, on], name))

        def choose(sel, old, new, polarity):
            target = temp()
            mux(sel, old if polarity == "P" else new, new if polarity == "P" else old, target)
            return target

        if match:
            kind, phase, reset, enable = match.groups()
            # An enable-only DFFE has two adjacent polarity letters.
            expected = {"D", "Q", "E" if kind == "DLATCH" else "C"}
            if enable:
                expected.add("E")
            if reset:
                expected.add("R")
            if (set(pins) != expected or
                (kind.startswith("SD") and reset is None) or
                (("E" in kind) != bool(enable) and kind != "DLATCH") or
                    (kind == "DLATCH" and (enable or reset))):
                raise DesignError(f"Unsupported sequential pin contract {cell.type}")
            if kind != "DLATCH":
                clock_label = input_ports.get(pins["C"])
                if clock_label is None or (clocks and clock_label not in clocks):
                    raise DesignError(f"{name} requires a declared external clock port")
                clock_edges.setdefault(clock_label, set()).add("rising" if phase == "P" else "falling")
            seq += kind != "DLATCH"
            data = pins["D"]
            q = pins["Q"]
            sync = kind.startswith("S")
            reset_value = HIGH if reset and reset[1] == "1" else LOW

            def apply_reset(value):
                return choose(pins["R"], value, reset_value, reset[0])

            if reset and kind == "SDFFCE":
                data = apply_reset(data)
            key = word_key(cell)
            clock = pins.get("C")
            if key and word_sizes[key] >= 4:
                if key not in clock_gates:
                    held = temp()
                    sample = choose(clock, MID, pins["E"], "N" if phase == "P" else "P")
                    parts.append(Part("polar_relay", [sample, MID, LOW, held, HIGH], name))
                    idle = LOW if phase == "P" else HIGH
                    clock_gates[key] = choose(held, idle, clock, enable)
                clock = clock_gates[key]
            elif enable:
                data = choose(pins["E"], q, data, enable)
            if reset and sync and kind != "SDFFCE":
                data = apply_reset(data)

            def latch(clock, polarity, d, output):
                selected = choose(clock, MID if compact else output, d, polarity)
                if reset and not sync:
                    selected = apply_reset(selected)
                if compact:
                    parts.append(Part("polar_relay", [selected, MID, LOW, output, HIGH], name))
                else:
                    mux(selected, LOW, HIGH, output)

            if kind == "DLATCH":
                latch(pins["E"], phase, data, q)
            else:
                master = temp()
                latch(clock, "N" if phase == "P" else "P", data, master)
                latch(clock, phase, master, q)
        else:
            rows = LIBRARY[code]
            expected = {p for row in rows for p in row} - {"0", "1", "T"}
            if set(pins) != expected:
                raise DesignError(f"Invalid pin contract for {cell.type}")
            values = {**pins, "0": LOW, "1": HIGH, "T": temp()}
            for row in rows:
                mux(*(values[p] for p in row))
        if len(parts) > limit:
            raise DesignError(f"Component budget exceeded ({limit}) at {name}")

    if set(clocks) - clock_edges.keys():
        raise DesignError("Clock selection includes a port that does not drive a flip-flop")
    missing = loads - drivers.keys() - {LOW, HIGH}
    if missing:
        raise DesignError(f"Undriven nets: {sorted(missing)[:5]}")
    try:
        order = TopologicalSorter(deps).static_order()
        depths = {}
        for n in order:
            pred = deps.get(n, ())
            depths[n] = 1 + max(depths[p] for p in pred) if pred else 0
    except CycleError as exc:
        raise DesignError("Combinational feedback requires an explicit storage cell") from exc
    for rail, label in RAILS.items():
        if any(rail in p.nets for p in parts):
            parts.append(Part("connector", [rail], "supply", label))
    if len(parts) > limit:
        raise DesignError(f"{len(parts)} components exceed limit {limit}")
    board = Board(mod.name, parts, {
        "clock_edges": {k: sorted(v) for k, v in clock_edges.items()},
        "supply_voltage": voltage,
        "component_limit": limit,
        "shared_word_clock_gates": len(clock_gates),
        "digital_cells": len(mod.cells),
        "flip_flops": seq,
        "combinational_depth": max(depths.values(), default=0),
    })
    board.check()
    electrical_check(board)
    return board


def electrical_check(board):
    """Check the drive contract of the relay library, including hand-edited stage files."""
    sources = Counter()
    used = set()
    for p in board.parts:
        used.update(p.nets)
        if p.kind in RELAYS:
            coil, ground, nc, common, no = p.nets
            if ground != (MID if p.kind == "polar_relay" else LOW) or common in RAILS:
                raise DesignError(f"Invalid coil return or contact driver in {p.group}")
            sources[common] += 1
        elif p.kind == "via":
            if p.group != "routing" or p.x in (0, 15) or p.y in (0, 15):
                raise DesignError("Routing vias require interior pad positions")
        elif p.group in {"input", "supply"}:
            if p.group == "supply" and RAILS.get(p.nets[0]) != p.label:
                raise DesignError("Invalid supply connector")
            if p.group == "input" and p.nets[0] in RAILS:
                raise DesignError("Input tied to a supply rail")
            sources[p.nets[0]] += 1
        elif p.group != "output":
            raise DesignError(f"Unknown connector role {p.group!r}")
    for n in used:
        if sources[n] != 1:
            raise DesignError(f"Net {n!r} has {sources[n]} drivers")

    # Bound voltage loss through every selected passive contact path. Treat all
    # coils as simultaneous loads on each shared contact for a conservative bound.
    contacts = {p.nets[3]: (p.nets[2], p.nets[4]) for p in board.parts if p.kind in RELAYS}
    vcc = board.metrics.get("supply_voltage", 15.0)
    if not (12 < vcc < 24):
        raise DesignError("Supply must exceed 12 V pickup and stay below twice rated coil current (24 V)")
    try:
        order = list(TopologicalSorter(contacts).static_order())
    except CycleError as exc:
        raise DesignError("A passive contact loop can isolate a signal from both rails") from exc
    coil_current = vcc/120
    sinks = {}
    currents = {}
    for i, p in enumerate(board.parts):
        if p.kind in RELAYS:
            sinks.setdefault(p.nets[0], set()).add(i)
            currents[i] = vcc/60 if p.kind == "polar_relay" else coil_current
    for n in reversed(order):
        if n in contacts:
            for feed in contacts[n]:
                sinks.setdefault(feed, set()).update(sinks.get(n, ()))
    drops = {}
    max_contact_current = 0.0
    for n in order:
        amps = sum(currents[i] for i in sinks.get(n, ()))
        if n in contacts:
            max_contact_current = max(max_contact_current, amps)
            drops[n] = max(drops[feed] for feed in contacts[n]) + amps*(0.05+0.004)
        else:
            drops[n] = amps*0.002
    total = sum(currents.values())
    drop = max(drops.values(), default=0) + total*0.002 + coil_current*0.008
    board.metrics["estimated_total_coil_current_bound_A"] = total
    board.metrics["estimated_contact_current_bound_A"] = max_contact_current
    board.metrics["conservative_drop_bound_V"] = drop
    if contacts and (vcc-drop <= 12 or (MID in used and vcc/2-2*drop <= 6) or max_contact_current >= 32):
        raise DesignError(
            f"Supply/loading budget exceeded ({drop:.2f} V worst-case drop); split the circuit or adjust supply")
