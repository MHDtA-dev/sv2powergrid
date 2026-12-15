import gzip
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from pathlib import Path

import nbtlib as nbt

from sv2powergrid import backend
from sv2powergrid.cli import main, map_json
from sv2powergrid.frontend import doctor
from sv2powergrid.layout import place, route, verify
from sv2powergrid.model import Board, DesignError, Signal
from sv2powergrid.technology import electrical_check

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT/"examples"


def design(cell="$_NOT_", con=None):
    top = {"ports": {"a": {"direction": "input", "bits": [2]}, "y": {"direction": "output", "bits": [3]}},
           "cells": {"u": {"type": cell, "connections": con or {"A": [2], "Y": [3]}}}}
    return {"modules": {"top": top}}


class Stages(unittest.TestCase):
    def test_indices(self):
        self.assertEqual(list(Signal([2, 3], 4, 1, 1).labels("a")), [("a[5]", 2), ("a[4]", 3)])

    def test_diagnostics(self):
        with self.assertRaisesRegex(DesignError, "Cannot find"):
            doctor("missing-schemer-tool")
        for d in [design("unknown"), design(con={"A": ["x"], "Y": [3]}),
                  design(con={"A": ["z"], "Y": [3]}), design(con={"A": [4], "Y": [3]}),
                  design(con={"A": [3], "Y": [3]}), design(con={"A": [3], "Y": [2]})]:
            with self.subTest(d=d), self.assertRaises(DesignError):
                map_json(d, "top", 100)
        with self.assertRaisesRegex(DesignError, "budget|limit"):
            map_json(design(), "top", 1)
        with self.assertRaisesRegex(DesignError, "Supply"):
            map_json(design(), "top", 100, 12)

    def test_copper(self):
        mapped = map_json(design(), "top", 100)
        first = route(place(deepcopy(mapped)))
        second = route(place(deepcopy(mapped)))
        self.assertEqual(first, second)
        encoded = backend.encode(first)
        self.assertEqual(backend.encode(Board.load(first.to_dict())), encoded)
        doc = backend.decode(encoded)
        pts, edges, groups = backend.geometry(doc)
        self.assertEqual(len(pts), 9)
        self.assertEqual(set(edges), set(first.edges))
        self.assertEqual(len(groups), 4)
        first.edges.pop(0)
        with self.assertRaises(DesignError):
            verify(first)
        doc["Front"] = nbt.LongArray([4])  # west-pointing trace at x=0
        with self.assertRaisesRegex(DesignError, "reciprocal"):
            backend.geometry(doc)
        bad = place(mapped)
        bad.parts[0].x, bad.parts[0].y = bad.parts[1].x, bad.parts[1].y
        with self.assertRaises(DesignError):
            bad.check()
        bad.parts[0].x = 16
        with self.assertRaisesRegex(DesignError, "bounds"):
            bad.check()

    def test_truncated_native_input(self):
        encoded = backend.encode(route(place(map_json(design(), "top", 100))))
        with self.assertRaisesRegex(DesignError, "Truncated"):
            backend.decode(gzip.compress(gzip.decompress(encoded)[:-1]))

    def test_duplicate_driver_and_loading(self):
        b = map_json(design(), "top", 100)
        b.parts.append(deepcopy(b.parts[0]))
        with self.assertRaisesRegex(DesignError, "drivers"):
            electrical_check(b)

    def test_genuine_fixtures(self):
        directory = ROOT/"tests/fixtures"
        d = backend.decode((directory/"ponder-via.nbt").read_bytes())
        pts, edges, groups = backend.geometry(d)
        self.assertEqual(pts, {(0, 8), (12, 8)})
        self.assertEqual(len(edges), 12)
        self.assertEqual(groups, [frozenset(pts)])
        summary = backend.inspect(backend.decode((directory/"ponder-relay.nbt").read_bytes()))
        self.assertEqual(summary["components"]["powergrid:connector"], 5)
        self.assertEqual(summary["version"], 1)

    def test_shipped_packages(self):
        for path in (EX/"boards").rglob("*.nbt"):
            with self.subTest(board=path.name):
                backend.geometry(backend.decode(path.read_bytes()))
        for path in (EX/"boards").glob("*/wiring.json"):
            manifest = json.loads(path.read_text())
            actual = set()
            for b in manifest["boards"]:
                doc = backend.decode((path.parent/b["file"]).read_bytes())
                actual.update((b["file"], p["label"]) for p in backend.inspect(doc)["connectors"])
            refs = [(p["board"], p["terminal"]) for j in manifest["junctions"] for p in j["terminals"]]
            self.assertEqual(set(refs), actual)
            self.assertEqual(len(refs), len(actual))


@unittest.skipUnless(shutil.which("yosys"), "Yosys required for synthesis integration")
class Integration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def cli(self, *args, ok=True):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(map(str, args)))
        self.assertEqual(code, 0 if ok else 1, err.getvalue())
        return json.loads(out.getvalue()) if ok else err.getvalue()

    def synth(self, top, source, *args, ok=True):
        return self.cli("synth", source, "--top", top, "--intermediate-dir", self.dir/"work",
                        "-o", self.dir/"result.nbt", *args, ok=ok)

    def test_cli_roundtrip(self):
        self.synth("full_adder", EX/"combinational.sv", "--report", self.dir/"report.json")
        w = self.dir/"work"
        report = json.loads((self.dir/"report.json").read_text())
        for cmd, src, dst in (("map", w/report["selected_netlist"], self.dir/"m"),
                              ("place", self.dir/"m", self.dir/"p"), ("route", self.dir/"p", self.dir/"r"),
                              ("export", self.dir/"r", self.dir/"stage.nbt")):
            self.cli(cmd, src, "-o", dst, *(["--top", "full_adder"] if cmd == "map" else []))
        self.assertEqual((self.dir/"stage.nbt").read_bytes(), (self.dir/"result.nbt").read_bytes())
        self.cli("validate", self.dir/"stage.nbt", "--against", self.dir/"r")
        self.assertEqual(self.cli("stats", self.dir/"r")["flip_flops"], 0)
        self.assertEqual(self.cli("inspect", self.dir/"stage.nbt")["version"], 2)

    def test_equivalence(self):
        for top, file in [("half_adder", "combinational.sv"), ("full_adder", "combinational.sv"),
                          ("dff", "sequential.sv"), ("reset_dff", "sequential.sv")]:
            w = self.dir/top
            self.cli("synth", EX/file, "--top", top, "--intermediate-dir", w, "-o", self.dir/(top+".nbt"))
            selected = json.loads((w/"electrical.json").read_text())["metrics"]["selected_netlist"]
            src = w/"proof.ys"
            src.write_text(f'read_verilog -sv "{EX/file}"\nhierarchy -top {top}\nproc\nflatten\nopt\n'
                           f'rename {top} gold\ndesign -stash ref\nread_json {selected}\nrename {top} gate\n'
                           'design -copy-from ref gold\nequiv_make gold gate equiv\nhierarchy -top equiv\n'
                           'clk2fflogic\nequiv_simple -seq 4\nequiv_induct -seq 4\nequiv_status -assert\n')
            proof = subprocess.run(["yosys", "-Q", "-s", src.name], cwd=w, capture_output=True, text=True)
            self.assertEqual(proof.returncode, 0, proof.stdout[-1800:]+proof.stderr)

    def test_profiles_and_clock_selection(self):
        for profile in ("balanced", "min-depth", "min-area", "min-simulation-cost", "min-components"):
            result = self.synth("dff", EX/"sequential.sv", "--opt", profile, "--clock", "clk")
            self.assertEqual(result["optimization_profile"], profile)
            self.assertEqual(result["clock_edges"], {"clk": ["rising"]})
        self.assertIn("external clock", self.synth("dff", EX/"sequential.sv", "--clock", "d", ok=False))

    def test_preprocessing_and_safety(self):
        inc = self.dir/"includes with spaces"
        inc.mkdir()
        (inc/"port.vh").write_text("input wire a,output wire y")
        rtl = self.dir/"top file.sv"
        rtl.write_text('module vt #(parameter N=0)(\n`include "port.vh"\n);assign y=(N==`V)?~a:a;endmodule')
        result = self.synth("vt", rtl, "-I", inc, "-DV=2", "-PN=2")
        self.assertEqual(result["components"]["relay"], 1)
        self.assertIn("identifier", self.synth("vt;exit", rtl, ok=False))
        old = (self.dir/"result.nbt").read_bytes()
        rtl.write_text("module vt(output wire y);assign y=1'bx;endmodule")
        self.assertIn("X/Z", self.synth("vt", rtl, ok=False))
        self.assertEqual((self.dir/"result.nbt").read_bytes(), old)

    def test_memory_and_external_contract(self):
        err = self.synth("small_mem", EX/"sequential.sv", "--max-memory-bits", 1, ok=False)
        self.assertIn("2 bits", err)
        self.assertIn("read-only", self.synth("small_mem", EX/"sequential.sv", "--memory", "rom", ok=False))
        self.synth("rom_reader", EX/"external.sv", "--external-module", "external_rom")
        desc = self.cli("inspect", self.dir/"result.nbt")
        labels = {p["label"] for p in desc["connectors"]}
        self.assertTrue({"mem.addr", "mem.data"} <= labels, labels)
        self.assertIn("Unsupported cell", self.synth("rom_reader", EX/"external.sv", ok=False))

    def test_partition_bus_labels(self):
        rtl = self.dir/"adder.sv"
        rtl.write_text("module adder(input [0:1] a, input [3:2] b, input N0, "
                       "output [2:0] c); assign c = a + b + N0; endmodule")
        dest = self.dir/"boards"
        self.cli("synth", rtl, "--top", "adder", "--partition", "-o", dest)
        manifest = json.loads((dest/"wiring.json").read_text())
        pins = {b["file"]: {c["label"] for c in self.cli("inspect", dest/b["file"])["connectors"]}
                for b in manifest["boards"]}
        external = set()
        junctions = manifest["junctions"]
        self.assertEqual(len({j["net"] for j in junctions}), len(junctions))
        for j in junctions:
            for port in j["external"]:
                external.add(port["port"])
                self.assertEqual(j["net"], port["port"])
                for endpoint in j["terminals"]:
                    self.assertEqual(endpoint["terminal"], port["port"])
                    self.assertIn(port["port"], pins[endpoint["board"]])
        self.assertTrue({"a[0]", "a[1]", "b[2]", "b[3]", "c[0]", "c[1]", "c[2]", "N0"} <= external)

    def test_partition_prefix(self):
        dest = self.dir/"assembly"
        args = ("synth", EX/"sequential.sv", "--top", "reg4", "--partition-prefix")
        self.cli(*args, "my_name", "-o", self.dir/"board.nbt", ok=False)
        self.cli(*args, "../outside", "--partition", "-o", dest, ok=False)
        self.cli(*args, "my_name", "--partition", "-o", dest)
        manifest = json.loads((dest/"wiring.json").read_text())
        files = [board["file"] for board in manifest["boards"]]
        self.assertGreater(len(files), 1)
        for number, filename in enumerate(files, 1):
            stem = f"my_name_{number:04}"
            self.assertEqual(filename, stem+".nbt")
            self.assertEqual(self.cli("inspect", dest/filename)["name"], stem)
        self.assertEqual({p["board"] for j in manifest["junctions"] for p in j["terminals"]}, set(files))

    def test_partition_and_limits(self):
        self.assertIn("fit", self.synth("reg4", EX/"sequential.sv", ok=False))
        dest = self.dir/"assembly"
        self.cli("synth", EX/"sequential.sv", "--top", "reg4",
                 "--memory", "compact", "--partition", "-o", dest)
        doc = json.loads((dest/"wiring.json").read_text())
        self.assertGreater(len(doc["boards"]), 1)
        self.assertTrue(any(j["net"] == "VMID" for j in doc["junctions"]))
        blocked = self.dir/"too_small"
        self.cli("synth", EX/"sequential.sv", "--top", "reg4", "--partition", "--max-components", 32,
                 "-o", blocked, ok=False)
        self.assertFalse(blocked.exists())
