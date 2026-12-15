"""Minecraft StructureTemplate export for Create Creative placement."""
from dataclasses import dataclass
import gzip
import io
import json
from math import atan2, ceil, degrees, dist, floor, isqrt, sqrt
from pathlib import Path

import nbtlib as nbt

from .backend import decode, write_atomic
from .model import DesignError

BOARD = "powergrid:circuit_board"
CONNECTOR = "powergrid:wire_connector"
DATA_VERSIONS = {"1.21.1": 3955, "1.20.1": 3465}
BlockPos = tuple[int, int, int]
Vector = tuple[float, float, float]


@dataclass(frozen=True)
class Pin:
    block: BlockPos
    terminal: int
    origin: Vector

    def endpoint(self):
        return nbt.Compound({"Type": nbt.Int(0), "Pos": nbt.IntArray(self.block),
                             "Terminal": nbt.Int(self.terminal)})


def wire(a: Pin, b: Pin, minecraft_version):
    length = dist(a.origin, b.origin)
    if length > 16:
        raise DesignError(f"Required wire span {length:.2f} exceeds the 16-block insulated wire limit")
    x, y, z = a.origin
    u, v, w = b.origin
    pos = ((x+u)/2, y, (z+w)/2)
    anchor = tuple(map(floor, pos))
    location = nbt.List[nbt.Double](pos)
    data = nbt.Compound({
        "id": nbt.String("powergrid:hanging_wire"), "Endpoint1": a.endpoint(), "Endpoint2": b.endpoint(),
        "Pos": location, "Motion": nbt.List[nbt.Double]([0, 0, 0]),
        "Rotation": nbt.List[nbt.Float]([degrees(atan2(z-w, x-u)), 0]),
        "Temperature": nbt.Float(20), "Color": nbt.Int(0x413c31),
        "Item": nbt.Compound({"Id": nbt.String("powergrid:insulated_copper_wire"),
                              "Count": nbt.Int(max(1, floor(length*0.5+0.5)))})})
    if minecraft_version == "1.21.1":
        # Power Grid offsets both endpoints from this anchor when the structure is pasted.
        data["LastKnownPos"] = nbt.IntArray(anchor)
        data["Dynamic"] = nbt.Byte(0)
        # Power Grid's insulated copper wire horizontal and vertical sag coefficients.
        data["PlacedLength"] = nbt.Float(sqrt(1.01*((x-u)**2 + (z-w)**2) + 1.2*(y-v)**2))
    else:
        data["LastKnownPos"] = nbt.Compound({k: nbt.Int(v) for k, v in zip("XYZ", anchor)})
    return nbt.Compound({"pos": location, "blockPos": nbt.List[nbt.Int](anchor), "nbt": data})


def connect(pins, minecraft_version="1.21.1"):
    """Prim's minimum-length spanning tree on the physical terminal positions."""
    if not pins:
        raise DesignError("World junction has no terminals")
    nearest = {p: (dist(pins[0].origin, p.origin), pins[0]) for p in pins[1:]}
    while nearest:
        p = min(nearest, key=lambda p: nearest[p][0])
        _, parent = nearest.pop(p)
        yield wire(parent, p, minecraft_version)
        for other, (old, _) in nearest.items():
            length = dist(p.origin, other.origin)
            if length < old:
                nearest[other] = (length, p)


def sites(count):
    # Minimize perimeter first, then wasted squares, for a single accessible layer.
    depth = min(range(1, isqrt(count)+1),
                key=lambda d: (d+ceil(count/d), d*ceil(count/d), -d))
    width = ceil(count/depth)
    positions = [(x, 0, z) for z in range(depth)
                 for x in (range(width) if z % 2 == 0 else reversed(range(width)))][:count]
    positions.sort(key=lambda p: min(p[0], width-1-p[0], p[2], depth-1-p[2]))
    return positions, (width, 1, depth)


def export_world(package: Path, output: Path, minecraft_version="1.21.1"):
    manifest = json.loads((package/"wiring.json").read_text())
    junctions = manifest["junctions"]
    io_count = sum(port["role"] in {"input", "output"} for j in junctions for port in j["external"])
    positions, size = sites(len(manifest["boards"])+io_count)
    available = positions[:io_count]
    blocks = []
    terminals = {}
    entities = []
    interfaces = {}

    def block(pos, state, data):
        blocks.append(nbt.Compound({"pos": nbt.List[nbt.Int](pos), "state": nbt.Int(state), "nbt": data}))

    for board, pos in zip(manifest["boards"], positions[io_count:], strict=True):
        filename = board["file"]
        doc = decode((package/filename).read_bytes())
        data = nbt.Compound({"id": nbt.String(BOARD), "Schematic": nbt.Compound(doc)})
        if minecraft_version == "1.21.1":
            data["components"] = nbt.Compound({"minecraft:custom_data": nbt.Compound({"Schematic": nbt.Compound(doc)})})
        block(pos, 0, data)
        # BakedCircuit.makePadNodes numbers external nodes in component-list order.
        connectors = (p for p in doc["Components"] if p["Id"] == "powergrid:connector")
        for i, p in enumerate(connectors):
            label = str(p["Properties"]["powergrid:label"])
            origin = (pos[0]+(int(p["X"])+1.5)/16, 3.5/16, pos[2]+(int(p["Y"])+1.5)/16)
            terminals[filename, label] = Pin(pos, i, origin)

    for j in junctions:
        pins = [terminals.pop((e["board"], e["terminal"])) for e in j["terminals"]]
        board_pins = tuple(pins)
        for port in j["external"]:
            if port["role"] == "supply":
                p = board_pins[0]
                interfaces[port["port"]] = {"role": "supply", "position": p.block, "board_pin": j["net"]}
                continue
            # Each external port gets its own block, including HDL aliases on the same net.
            pos = min(available, key=lambda pt: min(dist(pt, p.block) for p in board_pins))
            available.remove(pos)
            block(pos, 1, nbt.Compound({"id": nbt.String(CONNECTOR)}))
            pins.append(Pin(pos, 0, (pos[0]+0.5, 0.5, pos[2]+0.5)))
            interfaces[port["port"]] = {"role": port["role"], "position": pos}
        entities.extend(connect(pins, minecraft_version))
    if terminals or available:
        raise DesignError("Partition manifest leaves unmatched board or external terminals")

    def state(name, **properties):
        return nbt.Compound({"Name": nbt.String(name), "Properties": nbt.Compound(
            {k: nbt.String(v) for k, v in properties.items()})})

    document = nbt.File({"DataVersion": nbt.Int(DATA_VERSIONS[minecraft_version]), "size": nbt.List[nbt.Int](size),
                         "palette": nbt.List[nbt.Compound]([state(BOARD, facing="north", rotation="0"),
                                                           state(CONNECTOR, facing="down")]),
                         "blocks": nbt.List[nbt.Compound](blocks), "entities": nbt.List[nbt.Compound](entities)})
    stream = io.BytesIO()
    document.write(stream)
    write_atomic(output, gzip.compress(stream.getvalue(), mtime=0))
    return {"schematic": str(output), "size": size, "boards": len(manifest["boards"]),
            "world_connectors": io_count, "world_wires": len(entities), "interfaces": interfaces}
