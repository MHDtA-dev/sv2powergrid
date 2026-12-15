# Compilation stages

The Python package separates the Yosys frontend, digital and electrical models, technology library, physical layout, assembly partitioner and versioned NBT backend. Each physical stage carries the pinned target revision. An existing Yosys JSON file can enter at technology mapping. An existing physical JSON file can enter at its declared stage.

## Elaboration and mapping

The frontend runs Yosys through argument vectors. Top names, macro names and parameter values are checked before writing a script. It flattens the selected hierarchy, lowers processes, checks the design and collects memories. The compiler inspects their size before running memory mapping. FSM and logic optimization, techmap and optional ABC then produce one-bit cells. Yosys scope metadata is retained in the digital artifacts. The mapper skips metadata cells with no connections.

Digital signal vectors follow Yosys least-significant-bit-first ordering. Numeric bit IDs identify shared nets. String bits identify constants. Port and net aliases retain offsets, ascending declarations and signedness. Physical mapping validates scalar pin contracts, driver uniqueness, input clock sources, output drivers and combinational cycles. Combinational depth is the maximum number of mapped digital gates between inputs or sequential boundaries.

The library file `relay.json` gives each combinational gate as selector, NC source, NO source and driven common terminal. Storage lowering adds feedback and opposite clock phases. Device geometry is separate in `model.py`. Additional libraries can produce the same `Board` representation and reuse placement, routing and the backend once their physical footprints and drive contracts are supported.

## Optimization profiles

ABC uses a gate set the relay library can implement. The compiler compares its result with the pre-ABC optimized netlist and drops unmappable candidates. Balanced minimizes estimated solver wire elements plus digital depth. Min-simulation-cost prioritizes the solver element estimate. Min-depth asks ABC for a delay-oriented result and selects the smaller depth. Min-components and min-area both minimize parts in this library because the candidate designs have the same connectors and each additional relay occupies 12 squares. Costs guide selection before placement. Inserted vias, partition boundaries, solver matrix fill and elapsed simulation time can change the final ranking.

Reports give component counts, total nets, copper segments, board allocation, flip-flop count, depth, clock ports and estimated simulator wire elements. A relay contributes one coil and two switching elements. Each baked pad bundle adds its own connection wires. Native files contain no RTL names beyond their labels and board name, so detailed digital costs require the intermediate or report.

## Memories

- `--memory register` uses Yosys memory_map, combinational read logic and physical flip-flops. Writable memory contents are unspecified until written.
- `--memory compact` uses polarized storage relays and a midpoint supply. Four or more enable-only DFFs with identical clock, enable and polarities can share a retained enable and a clock gate. At width four this uses 19 logic relays in place of 20 ordinary enabled-flip-flop relays. The additional VMID distribution and board connectors can increase assembled area and total parts.
- `--memory rom` permits fully initialized read-only memories and lowers them to combinational logic. Writable memories produce an error.
- `--external-module NAME` requires an explicit black-box module declaration with that name. Yosys exposes the instance's port wires as top-level connectors. Provide the corresponding address, data and control circuitry in the world. See `examples/external.sv`. For that example, `mem.addr` is the outbound address and `mem.data` is returned by the external ROM.

`--max-memory-bits` defaults to 256 collected storage bits. The compiler warns when expanding memory. Arrays Yosys has already transformed into independent signals are subject to the component limit. Initialized writable memories require explicit HDL reset/write logic and are rejected. HDL designs must define arbitration for conflicting writes and establish contents before reading.

## Physical implementation

The placer reserves connector footprints first, then packs related relays, preferring positions near existing pads on the same nets. `--spacing` reserves a margin between part bodies. `--board WxH` restricts usable space within the native 16×16 board. The router grows each terminal tree using a multi-source breadth-first search. Foreign through holes obstruct both layers. Traces reserve vertices on their own layer. The router retries net orders and adds interior vias where needed. Synthesis retries alternative placements after routing failure. Deterministic seeds reproduce these choices.

A separate graph traversal compares every connected terminal set with the electrical netlist and rejects opens, shorts and isolated copper. Export packs the segments, reopens the compressed bytes and checks the decoded geometry before atomic replacement. Use `validate --against` to compare a saved file with its reference arrangement. Standalone native validation cannot infer the intended HDL function.

Partitioning greedily tries groups of up to six relays and shrinks a group on overflow or routing failure. Every net crossing a group boundary receives a labelled connector, including clocks and rails. The package-wide component budget includes added connectors and vias. The partitioner publishes the directory only after validating all boards. A package can have many more parts than a single-board estimate. A board may require a different placement seed even when its area would theoretically fit.
