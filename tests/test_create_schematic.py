"""Compare the saved world-wire graph to the independently exported partition manifest."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

import nbtlib as nbt

from sv2powergrid.create_schematic import Pin, connect, wire
from sv2powergrid.model import DesignError

class CreateExport(unittest.TestCase):
    @staticmethod
    def cli(*args):
        output = subprocess.check_output([sys.executable, "-m", "sv2powergrid", *args], text=True)
        return json.loads(output)

    def test_wire_matches_game_capture(self):
        capture = nbt.load(Path(__file__).parent/"fixtures"/"testwires.nbt")
        for sample, span in zip(capture["entities"], (1, -0.3125), strict=True):
            reference = sample["nbt"]
            x, y, z = map(float, sample["pos"])
            offset = tuple(int(a-b) for a, b in zip(reference["LastKnownPos"], sample["blockPos"]))
            pins = []
            for key, dz in (("Endpoint1", span/2), ("Endpoint2", -span/2)):
                end = reference[key]
                pos = tuple(int(a-b) for a, b in zip(end["Pos"], offset))
                pins.append(Pin(pos, int(end["Terminal"]), (x, y, z+dz)))
            generated = wire(*pins, "1.21.1")["nbt"]
            for key in ("LastKnownPos", "PlacedLength", "Dynamic"):
                self.assertIs(type(generated[key]), type(reference[key]))
            self.assertAlmostEqual(generated["PlacedLength"], reference["PlacedLength"], places=6)
            self.assertEqual(generated["Dynamic"], reference["Dynamic"])
            self.assertEqual(list(generated["Rotation"]), list(reference["Rotation"]))
            for key in ("Endpoint1", "Endpoint2"):
                translated = reference["LastKnownPos"] - generated["LastKnownPos"] + generated[key]["Pos"]
                self.assertEqual(list(translated), list(reference[key]["Pos"]))
                self.assertEqual(generated[key]["Terminal"], reference[key]["Terminal"])
            legacy = wire(*pins, "1.20.1")["nbt"]
            self.assertEqual(tuple(legacy["LastKnownPos"].values()), tuple(sample["blockPos"]))

    def test_wire_reach(self):
        pins = [Pin((x, 0, 0), 0, (x+.5, .5, .5)) for x in (0, 12, 24)]
        self.assertEqual(len(list(connect(pins))), 2)
        with self.assertRaisesRegex(DesignError, "16-block"):
            list(connect([pins[0], pins[2]]))

    @unittest.skipUnless(shutil.which("yosys"), "Yosys required")
    def test_world_matches_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            rtl = base/"top.sv"
            rtl.write_text("module top(input [1:0] a,b, output [2:0] sum, output alias_a);"
                           "assign sum=a+b; assign alias_a=a[0]; endmodule")
            args = ("synth", rtl, "--top", "top", "--partition-prefix", "sum")
            assembly = base/"pack"
            self.cli(*args, "--partition", "-o", assembly)
            manifest = json.loads((assembly/"wiring.json").read_text())
            dest = base/"world.nbt"
            report = self.cli(*args, "--create-schematic", "-o", dest)
            world = nbt.load(dest)
            self.assertGreater(report["boards"], 1)
            self.assertEqual(int(world["DataVersion"]), 3955)
            width, height, depth = world["size"]
            self.assertEqual(height, 1)
            blocks = set()
            pins = {}
            external_blocks = set()
            for entry in world["blocks"]:
                pos = tuple(entry["pos"])
                self.assertNotIn(pos, blocks)
                blocks.add(pos)
                x, y, z = pos
                self.assertTrue(0 <= x < width and y == 0 and 0 <= z < depth)
                kind = world["palette"][entry["state"]]["Name"]
                if kind == "powergrid:wire_connector":
                    external_blocks.add(pos)
                    continue
                self.assertEqual(kind, "powergrid:circuit_board")
                doc = entry["nbt"]["Schematic"]
                filename = str(doc["Name"])+".nbt"
                self.assertEqual(doc.snbt(), nbt.Compound(nbt.load(assembly/filename)).snbt())
                connectors = [c for c in doc["Components"] if c["Id"] == "powergrid:connector"]
                for i, c in enumerate(connectors):
                    pins[filename, str(c["Properties"]["powergrid:label"])] = (pos, i)

            graph = defaultdict(set)
            for entity in world["entities"]:
                wire = entity["nbt"]
                self.assertEqual(wire["id"], "powergrid:hanging_wire")
                self.assertEqual(wire["Item"]["Id"], "powergrid:insulated_copper_wire")
                self.assertGreater(wire["Item"]["Count"], 0)
                self.assertEqual(entity["pos"], wire["Pos"])
                self.assertEqual(tuple(entity["blockPos"]), tuple(wire["LastKnownPos"]))
                a, b = [(tuple(wire[k]["Pos"]), int(wire[k]["Terminal"])) for k in ("Endpoint1", "Endpoint2")]
                self.assertNotEqual(a, b)
                self.assertNotIn(b, graph[a])
                graph[a].add(b)
                graph[b].add(a)
            terminal_count = 0
            for j in manifest["junctions"]:
                expected = {pins[e["board"], e["terminal"]] for e in j["terminals"]}
                for port in j["external"]:
                    if port["role"] == "supply":
                        continue
                    pos = tuple(report["interfaces"][port["port"]]["position"])
                    external_blocks.remove(pos)  # Each external port owns exactly one unique block.
                    expected.add((pos, 0))
                visited = set()
                queue = [next(iter(expected))]
                while queue:
                    current = queue.pop()
                    if current not in visited:
                        visited.add(current)
                        queue.extend(graph[current]-visited)
                self.assertEqual(visited, expected)
                terminal_count += len(expected)
            self.assertFalse(external_blocks)
            self.assertEqual(len(graph), terminal_count)
            self.assertEqual(len(world["entities"]), terminal_count-len(manifest["junctions"]))
