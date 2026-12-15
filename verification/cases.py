"""Generate deterministic electrical stimuli for the upstream Java solver harness."""
import itertools
import json
import operator
import sys
from pathlib import Path
from sv2powergrid.model import Cell, Module, Signal
from sv2powergrid.technology import lower


def case(kind, inputs, output, sequence):
    pins = {p: [i] for i, p in enumerate([*inputs, output], 2)}
    ports = {p: Signal(bits, direction="output" if p == output else "input") for p, bits in pins.items()}
    cell = Cell(f"$_{kind}_", pins, {}, {})
    board = lower(Module("cell", ports, {}, {"cell": cell}))
    return {"name": kind, "board": board.to_dict(), "sequence": sequence}


def cases():
    functions = {"NOT": ("A", lambda a: 1-a), "BUF": ("A", int), "AND": ("AB", operator.and_),
                 "NAND": ("AB", lambda a, b: 1-(a & b)), "OR": ("AB", operator.or_),
                 "NOR": ("AB", lambda a, b: 1-(a | b)), "XOR": ("AB", operator.xor),
                 "XNOR": ("AB", lambda a, b: 1-(a ^ b)), "MUX": ("ABS", lambda a, b, s: b if s else a)}
    for name, (pins, func) in functions.items():
        seq = [(dict(zip(pins, values)), {"Y": func(*values)})
               for values in itertools.product((0, 1), repeat=len(pins))]
        yield case(name, pins, "Y", seq+seq[::-1])
    for polarity in "PN":
        active = int(polarity == "P")
        yield case("DLATCH_"+polarity, "DE", "Q", [
            ({"E": active, "D": 0}, {"Q": 0}), ({"D": 1}, {"Q": 1}),
            ({"E": 1-active}, {"Q": 1}), ({"D": 0}, {"Q": 1}), ({"E": active}, {"Q": 0})])
        for family in ("DFF", "DFFE", "SDFF", "SDFFE", "SDFFCE"):
            for reset in (["", "P0", "P1", "N0", "N1"] if not family.startswith("S") else ["P0", "P1", "N0", "N1"]):
                for enable in ("PN" if family.endswith("E") else [""]):
                    pins = "DC"+("R" if reset else "")+("E" if enable else "")
                    q = 0
                    seq = []
                    for d, r, e in [(0, 0, 1), (1, 0, 1), (0, 0, 0), (1, 1, 0), (0, 0, 1), (0, 1, 1), (1, 0, 1)]:
                        controls = {"C": 1-active, "D": d}
                        if reset:
                            controls["R"] = r if reset[0] == "P" else 1-r
                        if enable:
                            controls["E"] = e if enable == "P" else 1-e
                        async_reset = reset and not family.startswith("S") and r
                        if async_reset:
                            q = int(reset[1])
                        seq.append((controls, {"Q": q} if seq else {}))
                        if reset and r and (family != "SDFFCE" or e):
                            q = int(reset[1])
                        elif not enable or e:
                            q = d
                        seq.extend([({"C": active}, {"Q": q}), ({"D": 1-d}, {"Q": q})])
                    yield case(f"{family}_{polarity}{reset}{enable}", pins, "Q", seq)


if __name__ == "__main__":
    from boards import checks
    samples = list(cases()) + list(checks(Path(__file__).resolve().parents[1]/"examples/boards"))
    compact = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(
        __file__).resolve().parents[1]/"examples/boards/reg4_compact"
    if compact.is_dir():
        from boards import recover
        seq = []
        q = 0
        for d, e in ((5, 1), (3, 0), (12, 1), (7, 0)):
            pins = {f"d[{i}]": (d >> i) & 1 for i in range(4)}
            q = d if e else q
            expect = {f"q[{i}]": (q >> i) & 1 for i in range(4)}
            seq.extend([({"clk": 0, "en": e, **pins}, {}), ({"clk": 1}, expect), ({"en": 1-e}, expect)])
        samples.append({"name": "compact word enable", "board": recover(compact, []), "sequence": seq})
    Path(sys.argv[1]).write_text(json.dumps(samples))
