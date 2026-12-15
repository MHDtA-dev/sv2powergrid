"""Power Grid 0.6.2 directional-trace board files."""
from collections import Counter
import gzip
import io
import os
from pathlib import Path
import tempfile
import struct
import zlib

import nbtlib as nbt

from .layout import DIRECTIONS, bundles, pad_map, verify
from .model import Board, DesignError, PARTS


def write_atomic(path, data):
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def pack_layer(edges, layer):
    bits = 0
    for a, b in edges:
        if a[2] == layer:
            for (x, y, _), (i, j, _) in ((a, b), (b, a)):
                bits |= 1 << (4*(16*y+x) + DIRECTIONS.index((i-x, j-y)))
    longs = []
    while bits:
        word = bits & ((1 << 64)-1)
        longs.append(word if word < (1 << 63) else word - (1 << 64))
        bits >>= 64
    return nbt.LongArray(longs)


def encode(board: Board):
    verify(board)
    components = []
    for p in board.parts:
        props = nbt.Compound()
        if p.kind == "connector":
            props["powergrid:label"] = nbt.String(p.label)
        if p.kind == "polar_relay":
            props.update({"powergrid:relay_threshold": nbt.Float(6),
                         "powergrid:relay_polarized": nbt.Byte(1)})
        kind = "relay" if p.kind == "polar_relay" else p.kind
        components.append(nbt.Compound({"Id": nbt.String("powergrid:"+kind), "X": nbt.Int(p.x),
                                        "Y": nbt.Int(p.y), "Properties": props}))
    doc = nbt.File({"Version": nbt.Int(2), "FullPixelTraces": nbt.Byte(0),
                    "Front": pack_layer(board.edges, 0), "Back": pack_layer(board.edges, 1),
                    "Name": nbt.String(board.name), "Components": nbt.List[nbt.Compound](components)})
    buf = io.BytesIO()
    doc.write(buf)
    result = gzip.compress(buf.getvalue(), mtime=0)
    decoded = decode(result)
    pts, edges, _ = geometry(decoded)
    if pts != set(pad_map(board)) or set(edges) != set(board.edges):
        raise DesignError("Encoded geometry failed read-back")
    return result


def decode(data):
    class ExactReader(io.BytesIO):
        def read(self, size=-1):
            if size < 0:
                raise DesignError("Invalid negative NBT length")
            result = super().read(size)
            if len(result) != size:
                raise DesignError("Truncated circuit NBT")
            return result

    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
            raw = f.read(2**20+1)
        if len(raw) > 2**20 or raw[:1] != b"\x0a":
            raise DesignError("Expected a board-sized compressed NBT compound")
        buf = ExactReader(raw)
        doc = nbt.File.parse(buf)
    except (RecursionError, struct.error, zlib.error, OverflowError) as exc:
        raise DesignError("Invalid compressed circuit NBT") from exc
    if buf.tell() != len(raw) or not isinstance(doc.get("Components"), nbt.List):
        raise DesignError("Invalid circuit schematic root")
    if any(not isinstance(c, nbt.Compound) for c in doc["Components"]):
        raise DesignError("Expected component compounds")
    return doc


def geometry(doc):
    if doc.get("Version") != 2 or doc.get("FullPixelTraces") != 0:
        raise DesignError("Geometry verification requires directional version 2 traces")
    pads = set()
    bodies = set()
    for c in doc["Components"]:
        kind = str(c["Id"]).removeprefix("powergrid:")
        if str(c["Id"]) != "powergrid:"+kind or kind not in {"relay", "via", "connector"}:
            raise DesignError(f"Unsupported footprint {c['Id']}")
        props = c.get("Properties", {})
        if any(props.get("powergrid:"+k, 0) != 0 for k in ("orientation", "mirrored")):
            raise DesignError("Geometry verifier requires the default footprint orientation")
        if not all(isinstance(c.get(k), nbt.Int) for k in ("X", "Y")):
            raise DesignError("Invalid component origin")
        x, y = int(c["X"]), int(c["Y"])
        fp = PARTS[kind]
        if x < 0 or y < 0 or x+fp.width > 16 or y+fp.height > 16:
            raise DesignError("Component outside 16x16 board")
        area = {(x+i, y+j) for i in range(fp.width) for j in range(fp.height)}
        if kind != "via" and area & bodies:
            raise DesignError("Overlapping components")
        if kind != "via":
            bodies.update(area)
        holes = {(x+i, y+j) for i, j in fp.pads}
        if holes & pads:
            raise DesignError("Overlapping through holes")
        pads.update(holes)
    edges = []
    for z, key in enumerate(("Front", "Back")):
        layer = doc[key]
        if not isinstance(layer, nbt.LongArray) or len(layer) > 16:
            raise DesignError(f"Invalid {key} trace array")
        bits = sum((int(w) % (1 << 64)) << (64*i) for i, w in enumerate(layer))
        for y in range(16):
            for x in range(16):
                for d, (dx, dy) in enumerate(DIRECTIONS):
                    if bits & (1 << (4*(16*y+x)+d)):
                        i, j = x+dx, y+dy
                        if not (0 <= i < 16 and 0 <= j < 16 and bits & (1 << (4*(16*j+i)+(d ^ 1)))):
                            raise DesignError("Trace has no reciprocal endpoint")
                        if (x, y) < (i, j):
                            edges.append(((x, y, z), (i, j, z)))
    return pads, edges, list(bundles(edges, pads))


def inspect(doc):
    return {"name": str(doc.get("Name", "")), "version": int(doc.get("Version", 1)),
            "components": dict(Counter(str(c["Id"]) for c in doc["Components"])),
            "connectors": [{"label": str(c.get("Properties", {}).get("powergrid:label", "")),
                            "x": int(c["X"]), "y": int(c["Y"])} for c in doc["Components"]
                           if c["Id"] == "powergrid:connector"]}


def stats(board):
    kinds = Counter(p.kind for p in board.parts)
    nets = Counter(n for p in board.parts for n in p.nets)
    # BakedCircuit creates one wire for pairs and a star for larger bundles.
    pad_counts = Counter(n for p in board.parts if p.kind != "via" for n in p.nets)
    pad_wires = sum(1 if k == 2 else k for k in pad_counts.values() if k >= 2)
    return {**board.metrics, "components": dict(kinds), "nets": len(nets),
            "wire_segments": len(board.edges), "board_dimensions": [board.width, board.height],
            "estimated_simulator_wire_elements": pad_wires + 3*(kinds["relay"]+kinds["polar_relay"]),
            "clocking": "Drive inputs actively and wait for relay convergence before each clock transition."}
