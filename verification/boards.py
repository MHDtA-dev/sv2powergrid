"""Recover solver networks from shipped NBT and assembly manifests for offline tests."""
import itertools
import json
from pathlib import Path
from sv2powergrid import backend
from sv2powergrid.model import PARTS


def recover(path, inputs):
    parts = []
    if path.is_dir():
        manifest = json.loads((path/"wiring.json").read_text())
        endpoints = {(p["board"], p["terminal"]): j["net"] for j in manifest["junctions"]
                     for p in j["terminals"]}
        files = [path/b["file"] for b in manifest["boards"]]
        for j in manifest["junctions"]:
            for port in j["external"]:
                parts.append({"kind": "connector", "nets": [j["net"]],
                             "group": port["role"], "label": port["port"]})
    else:
        files = [path]
    for file in files:
        d = backend.decode(file.read_bytes())
        _, _, groups = backend.geometry(d)
        pins = {pt: f"{file.name}:{i}" for i, group in enumerate(groups) for pt in group}
        for c in d["Components"]:
            kind = str(c["Id"]).split(":")[1]
            if kind == "via":
                continue
            if kind == "relay" and c.get("Properties", {}).get("powergrid:relay_polarized"):
                kind = "polar_relay"
            nets = [pins[int(c["X"])+x, int(c["Y"])+y] for x, y in PARTS[kind].pads]
            p = {"kind": kind, "nets": nets}
            if kind == "connector":
                label = str(c["Properties"]["powergrid:label"])
                if path.is_dir():
                    p.update(kind="test_lead", nets=[nets[0], endpoints[file.name, label]])
                else:
                    p.update(label=label, group="input" if label in {
                             *inputs, "GND", "VCC", "VMID"} else "output")
            parts.append(p)
    return {"parts": parts, "metrics": {"supply_voltage": 15}}


def checks(directory):
    def item(name, inputs, seq):
        p = directory/name
        return {"name": name, "board": recover(p, inputs), "sequence": seq}
    for name, count in (("half_adder", 2), ("full_adder", 3)):
        names = ["a", "b", "cin"][:count]
        seq = [(dict(zip(names, v)), {"sum": sum(v) % 2, "carry": sum(v)//2})
               for v in itertools.product((0, 1), repeat=count)]
        yield item(name+".nbt", names, seq)
    seq = [({"rst": 1, "clk": 0, "data_in": 0}, {}), ({"clk": 1}, {"pc": 0})]
    for d in (0, 1, 1, 0):
        seq.extend([({"rst": 0, "clk": 0, "data_in": d}, {}), ({"clk": 1}, {"pc": 1, "acc": d}),
                    ({"clk": 0}, {}), ({"clk": 1}, {"pc": 0, "acc": 1-d})])
    yield item("tiny_cpu", [], seq)
    seq = [({"clk": 0, "clear": 1, "a": 0, "b": 0}, {}), ({"clk": 1}, {})]
    carry = 0
    for a, b in [(1, 1), (0, 1), (0, 0), (1, 0)]:
        seq.extend([({"clk": 0, "clear": 0, "a": a, "b": b}, {"sum": (a+b+carry) % 2}), ({"clk": 1}, {})])
        carry = (a+b+carry)//2
    yield item("serial_add", [], seq)
    seq = []
    for i in range(18):
        out = {f"q[{k}]": (i % 16 >> k) & 1 for k in range(4)}
        seq.extend([({"clk": 0, "rst": int(i == 0)}, {}), ({"clk": 1}, out)])
    yield item("counter4", [], seq)
    seq = []
    for addr, d in [(0, 1), (1, 0), (0, 0), (1, 1)]:
        seq.extend([({"clk": 0, "addr": addr, "we": 1, "d": d}, {}), ({"clk": 1}, {"q": d}),
                    ({"we": 0, "d": 1-d}, {"q": d}), ({"clk": 0}, {"q": d}), ({"clk": 1}, {"q": d})])
    yield item("small_mem", [], seq)
    yield item("inverter.nbt", "a", [({"a": a}, {"y": 1-a}) for a in (0, 1, 0)])
    yield item("nand2.nbt", "ab", [(dict(a=a, b=b), {"y": 1-(a & b)}) for a, b in itertools.product((0, 1), repeat=2)])
    yield item("mux2.nbt", "abs", [(dict(a=a, b=b, s=s), {"y": b if s else a}) for a, b, s in itertools.product((0, 1), repeat=3)])
    for name in ("dff", "reset_dff"):
        seq = []
        for d in (1, 0, 1):
            inputs = {"clk": 0, "d": d}
            if name == "reset_dff":
                inputs["rst"] = 0
            seq.extend([(inputs, {}), ({"clk": 1}, {"q": d}), ({"d": 1-d}, {"q": d})])
        if name == "reset_dff":
            seq.append(({"rst": 1}, {"q": 0}))
        yield item(name+".nbt", ["clk", "d", "rst"], seq)
    seq = []
    q = 0
    for r, e in ((1, 0), (0, 1), (0, 0), (0, 1), (1, 1)):
        q = 0 if r else q ^ e
        seq.extend([({"clk": 0, "rst": r, "advance": e}, {}), ({"clk": 1}, {"active": q})])
    yield item("fsm.nbt", ["clk", "rst", "advance"], seq)

    def bus(name, value, width):
        return {f"{name}[{k}]": (value >> k) & 1 for k in range(width)}

    seq = []
    for a, b in ((0, 0), (0xff, 1), (0x55, 0x63)):
        for op, y in enumerate((a+b, a & b, a | b, a ^ b)):
            seq.append(({**bus("a", a, 8), **bus("b", b, 8), **bus("op", op, 2)}, bus("y", y, 8)))
    yield item("alu8", [], seq)
    seq = []
    q = 0
    for d in (1, 0, 1, 0, 0, 1, 0, 1, 1):
        q = (q*2+d) % 256
        seq.extend([({"clk": 0, "d": d}, {}), ({"clk": 1}, bus("q", q, 8) if len(seq) >= 14 else {})])
    yield item("shift8", [], seq)
    seq = []
    for addr, d in enumerate((9, 7, 0, 15)):
        seq.extend([({"clk": 0, "we": 1, **bus("wa", addr, 2), **bus("d", d, 4)}, {}), ({"clk": 1}, {})])
    for addr, d in enumerate((9, 7, 0, 15)):
        seq.append(({"we": 0, **bus("ra", addr, 2)}, bus("q", d, 4)))
    yield item("regfile", [], seq)
    seq = []
    q = 0
    for d, e in ((5, 1), (3, 0), (12, 1), (7, 0)):
        q = d if e else q
        seq.extend([({"clk": 0, "en": e, **bus("d", d, 4)}, {}), ({"clk": 1}, bus("q", q, 4))])
    yield item("reg4", [], seq)
    yield item("rom4.nbt", ["addr[0]", "addr[1]"], [(bus("addr", a, 2), {"y": int(a in (1, 2))}) for a in range(4)])
    yield item("constants.nbt", [], [({}, {"zero": 0, "one": 1})])
