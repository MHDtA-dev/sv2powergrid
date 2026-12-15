"""Digital and electrical stage contracts. Bit vectors follow RTLIL LSB-first order."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


class DesignError(ValueError):
    pass


TARGET = "e22874b00af05500a11063aef017f579e4943993"
Bit = int | str
Point = tuple[int, int]
Vertex = tuple[int, int, int]  # x, y, layer
Edge = tuple[Vertex, Vertex]


@dataclass
class Signal:
    bits: list[Bit]
    offset: int = 0
    upto: int = 0
    signed: int = 0
    direction: str = ""

    def labels(self, name: str):
        for i, bit in enumerate(self.bits):
            index = self.offset + (len(self.bits) - 1 - i if self.upto else i)
            yield (name if len(self.bits) == 1 and not index else f"{name}[{index}]"), bit


@dataclass
class Cell:
    type: str
    connections: dict[str, list[Bit]]
    parameters: dict
    attributes: dict


@dataclass
class Module:
    name: str
    ports: dict[str, Signal]
    aliases: dict[str, Signal]
    cells: dict[str, Cell]


def parse_design(data: dict) -> dict[str, Module]:
    def signal(s):
        bits = s["bits"]
        if not isinstance(bits, list) or any(not valid_bit(b) for b in bits):
            raise DesignError("Invalid Yosys signal vector")
        return Signal(**{k: s[k] for k in Signal.__annotations__ if k in s})

    modules = {}
    for name, mod in data["modules"].items():
        ports = {k: signal(s) for k, s in mod["ports"].items()}
        aliases = {k: signal(s) for k, s in mod.get("netnames", {}).items()}
        if any("init" in s.get("attributes", {}) for s in mod.get("netnames", {}).values()):
            raise DesignError("Register initialization needs an explicit reset")
        cells = {k: Cell(c["type"], c["connections"], c.get("parameters", {}),
                         c.get("attributes", {})) for k, c in mod["cells"].items()
                 if c["type"] != "$scopeinfo" or c["connections"]}
        modules[name] = Module(name, ports, aliases, cells)
    return modules


def valid_bit(b):
    return (type(b) is int and b >= 0) or (isinstance(b, str) and b in {"0", "1", "x", "z"})


@dataclass(frozen=True)
class Footprint:
    width: int
    height: int
    pads: tuple[Point, ...]


PARTS = {
    "via": Footprint(1, 1, ((0, 0),)),
    "relay": Footprint(4, 3, ((0, 0), (0, 2), (2, 0), (3, 1), (2, 2))),
    "connector": Footprint(3, 3, ((1, 1),)),
}


PARTS["polar_relay"] = PARTS["relay"]


@dataclass
class Part:
    kind: str
    nets: list[str]
    group: str
    label: str = ""
    x: int | None = None
    y: int | None = None


@dataclass
class Board:
    name: str
    parts: list[Part]
    metrics: dict[str, Any] = field(default_factory=dict)
    width: int = 16
    height: int = 16
    edges: list[Edge] = field(default_factory=list)
    stage: str = "mapped"
    target: str = TARGET

    def to_dict(self):
        return asdict(self)

    @classmethod
    def load(cls, data):
        data = dict(data)
        data["parts"] = [Part(**p) for p in data["parts"]]
        data["edges"] = [(tuple(a), tuple(b)) for a, b in data["edges"]]
        board = cls(**data)
        board.check()
        return board

    def check(self):
        if self.target != TARGET or self.stage not in {"mapped", "placed", "routed"}:
            raise DesignError("Unsupported target or electrical stage")
        if not (1 <= self.width <= 16 and 1 <= self.height <= 16):
            raise DesignError("Board dimensions must be between 1 and 16")
        labels = set()
        occupied = set()
        holes = set()
        for p in self.parts:
            fp = PARTS.get(p.kind)
            if not fp or len(p.nets) != len(fp.pads) or not all(isinstance(n, str) and n for n in p.nets):
                raise DesignError(f"Invalid terminals on {p.group}")
            if p.kind == "connector":
                if not p.label.isascii() or not p.label.isprintable() or len(p.label) > 32 or p.label in labels:
                    raise DesignError(f"Invalid or duplicate connector label {p.label!r}")
                labels.add(p.label)
            if self.stage != "mapped":
                if type(p.x) is not int or type(p.y) is not int or p.x < 0 or p.y < 0 or p.x+fp.width > self.width or p.y+fp.height > self.height:
                    raise DesignError(f"Out of bounds component {p.group}")
                area = {(p.x+i, p.y+j) for i in range(fp.width) for j in range(fp.height)}
                pads = {(p.x+i, p.y+j) for i, j in fp.pads}
                if pads & holes:
                    raise DesignError(f"Coincident pads in {p.group}")
                holes.update(pads)
                if p.kind == "via":
                    continue
                if area & occupied:
                    raise DesignError(f"Component collision at {p.group}")
                occupied.update(area)
