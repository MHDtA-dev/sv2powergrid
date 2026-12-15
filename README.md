# sv2powergrid

Compile synthesizable SystemVerilog into circuit boards for Create: Power Grid in Minecraft. Yosys elaborates the design, then sv2powergrid places relays, connectors and vias, routes copper traces and writes compressed NBT files.

| To build | Use | Import into |
| --- | --- | --- |
| A single circuit board | `synth` | Circuit Design Table |
| Multiple boards with a wiring guide | `synth --partition` | Circuit Design Table, one board at a time |
| A prewired assembly | `synth --create-schematic` | Create in Creative mode |

The board compiler targets [Power Grid 0.6.2](https://github.com/patryk3211/PowerGrid/tree/e22874b00af05500a11063aef017f579e4943993). Create schematics default to Minecraft 1.21.1 and also support the 1.20.1 file format.

Try the [ready-to-import boards](examples/boards/) or follow the [in-game test instructions](examples/README.md) for gates, adders, registers, an eight-bit ALU and a two-instruction processor.

## Install and compile

Use Python 3.11 or newer and an existing Yosys installation on PATH. The Python dependency is nbtlib, which uses NumPy. Run from the repository root.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
sv2powergrid doctor
sv2powergrid synth examples/combinational.sv --top full_adder -o full_adder.nbt
sv2powergrid synth examples/sequential.sv --top dff --clock clk \
  --keep-intermediates --report dff-report.json -o dff.nbt
sv2powergrid validate dff.nbt --against dff.build/routed.json
```

`--top` selects the SystemVerilog module to compile. For example, `examples/combinational.sv` contains several modules, and `--top full_adder` selects the full adder.

On Windows activate the environment with `.venv\Scripts\Activate.ps1`. Use `--yosys PATH` on `doctor` or `synth` to select an executable. Doctor checks the version, required commands and a real ABC mapping. A Yosys build without a working ABC uses the internal gate mapping. Include directories use temporary directory symlinks, which require symlink privileges on Windows. This release was exercised on macOS.

## Import and power a board

1. Copy a generated `.nbt` file into the Minecraft instance's `circuits/` directory. Open the circuit design table load screen and select the file.
2. Make the board using the mod's circuit fabrication workflow. Read the connector labels on the assembled board. `sv2powergrid inspect FILE.nbt` also lists labels and positions.
3. Connect a regulated **15 V** source across VCC and GND for the default library. Use the same ground reference for every input driver. Drive each input firmly to either 0 V or 15 V. Use a high-impedance voltmeter on the outputs. For compact storage also supply **VMID at 7.5 V** from a source capable of sourcing and sinking current.
4. Drive data and reset, let the circuit settle, then change the external clock. Hold data and controls stable across the active edge. Wait for stable outputs before the next transition. Initialize state by reset or a known write.

A circuit that only passes through inputs or constants can omit unused supply terminals. Every current path, including ground, must be provided by the in-world wiring. The external supply and input source impedances affect operation. [Electrical model and clocking](docs/electrical-model.md)

## Export multiple boards for manual wiring

```sh
sv2powergrid synth examples/sequential.sv --top counter4 --clock clk \
  --partition --max-components 200 --report counter-report.json -o counter-boards
sv2powergrid synth examples/sequential.sv --top regfile --partition \
  --max-memory-bits 16 --memory compact -o regfile-boards
```

Use `--partition-prefix my_name` with `--partition` to produce `my_name_0001.nbt`, `my_name_0002.nbt`, and so on. The same names appear in the schematics and wiring manifest.

Partition export writes an assembly to a **new directory**. Import each board, retain its filename as its identifier, and wire together every terminal listed in the same `junctions` entry of `wiring.json`. Each entry also lists any external RTL ports and their directions. Use wire junctions for branching. The manifest is an assembly instruction file. No host software is needed in the world. The resistance of inter-board leads and simultaneous clock transitions matter for these assemblies.

## Export a prewired Create schematic

Build the four-bit counter from [examples/sequential.sv](examples/sequential.sv). The exporter partitions the design automatically and packs the boards and connectors into a single layer.

```sh
sv2powergrid synth examples/sequential.sv --top counter4 --clock clk \
  --create-schematic --partition-prefix counter4 \
  --report counter4-pins.json -o counter4-create.nbt
```

For Minecraft 1.20.1, add `--minecraft-version 1.20.1` to the command.

1. Copy `counter4-create.nbt` into your Minecraft instance’s `schematics/` directory.
2. Place it on a flat surface using Create in Creative mode. **Keep rotation at 0° and mirroring off.** Rotating the structure can leave wires attached to the wrong blocks. The survival Schematicannon skips Power Grid wire entities.
3. Connect power to the labelled VCC and GND terminals. Use the local `[x, y, z]` coordinates in `counter4-pins.json` to locate `clk`, `rst` and outputs `q[0]` through `q[3]`.
4. Hold `rst` high for one rising clock edge, then set it low. After the relays settle, each rising edge advances the count from 0 through 15 and back to 0.

Each external input or output bit gets one `powergrid:wire_connector`, shared by every board that uses that bit. The exporter connects each net with a minimum-length tree of insulated copper wires. If any wire would span more than 16 blocks, export fails.

## Commands and artifacts

| Command | Input | Result |
| --- | --- | --- |
| `doctor` | Optional Yosys executable | Version, pass and ABC diagnostics, target revision |
| `synth` | One or more RTL files, `--top` | Native board, assembly directory or prewired Create schematic |
| `map` | Flattened, one-bit Yosys JSON, `--top` | Electrical JSON |
| `place` | Electrical JSON | Placed JSON |
| `route` | Placed JSON | Routed JSON with layer geometry |
| `export` | Routed JSON | Validated compressed NBT |
| `inspect` | Native NBT | Name, format version, component inventory and connector labels |
| `validate` | Native NBT | Footprint and copper checks. Add `--against routed.json` to check design intent |
| `stats` | Stage JSON or native NBT | Stage-specific physical and logical statistics |

Use `sv2powergrid COMMAND --help` for options. The CLI exits with 0 on success, 1 on design, dependency or I/O failure, and 2 on invalid command syntax. Diagnostics go to stderr. Successful commands print JSON on stdout.

`--intermediate-dir PATH` retains both Yosys scripts and logs, the elaborated, optimized and ABC netlists, statistics, and physical stage files. An existing directory receives a new run subdirectory. `--keep-intermediates` defaults to a sibling directory ending in `.build`. The report's `selected_netlist` identifies the exact gate netlist used. A placement or routing failure retains completed stages when requested.

```sh
sv2powergrid map dff.build/digital.json --top dff -o electrical.json
sv2powergrid place electrical.json --board 16x16 --spacing 0 --seed 0 -o placed.json
sv2powergrid route placed.json -o routed.json
sv2powergrid export routed.json -o board.nbt
python -m unittest discover -s tests -v
```

## RTL and implementation choices

The frontend uses Yosys `read_verilog -sv`. Typical supported inputs include modules, parameters, named instances, generate blocks, packed vectors, combinational arithmetic, muxes, FSMs, edge-triggered always blocks, enables, inferred latches, and bounded inferred memories. Repeated `-I`, `-DNAME=VALUE`, and `-PNAME=VALUE` set include directories, definitions and top parameters. Parameters and macro options accept simple tokens. Use RTL include files for complex definitions.

The target has two driven logic levels. Explicit X/Z and wildcard literals, wildcard cases, tri-state drivers, inouts, undriven nets, multiple drivers, combinational loops and explicit register initialization produce diagnostics. The frontend is a synthesis subset. Testbench code, timing controls, classes, dynamic data structures, arbitrary SystemVerilog packages and simulator system tasks are outside it. Clock pins must come directly from external input bits. `--clock` optionally restricts which ports may serve as clocks.

## Examples and verification

Verification covers the upstream Java electrical solver and headless schematic reader. In-game circuit operation, thermal endurance and maximum clock speed remain unverified.

- [Example circuits and in-game test vectors](examples/README.md)
- [Architecture, memory strategies and optimization](docs/architecture.md)
- [Native format and source references](docs/powergrid-format.md)
- [Electrical model, operating limits and sequential cells](docs/electrical-model.md)
- [Verification commands and remaining limitations](docs/verification.md)

## License

The project uses the [Apache License 2.0](LICENSE). See the [fixture attribution notice](tests/fixtures/NOTICE) for the two schematics extracted from upstream assets.
