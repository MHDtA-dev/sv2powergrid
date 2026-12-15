# Native circuit format

The source audit used revision `e22874b00af05500a11063aef017f579e4943993` on the upstream 1.20.1 development branch. Its Gradle properties identify mod version 0.6.2. Other builds carrying the same version may differ. [Pinned source tree](https://github.com/patryk3211/PowerGrid/tree/e22874b00af05500a11063aef017f579e4943993)

The design table reads and writes gzip-compressed, big-endian Java NBT in `circuits/*.nbt`. The file root is the circuit compound itself. The item-stack form wraps that compound in `Schematic`. Loading the file creates a design on the table. [Design table reader and writer](https://github.com/patryk3211/PowerGrid/blob/e22874b00af05500a11063aef017f579e4943993/src/main/java/org/patryk3211/powergrid/circuits/editor/CircuitDesignTableLoadScreen.java)

| Root tag | Emitted type and meaning |
| --- | --- |
| Version | Int 2 |
| FullPixelTraces | Byte 0 selecting directional traces |
| Front, Back | Long arrays from Java BitSet.toLongArray(), trailing zero words omitted |
| Components | List of compounds |
| Name | String with the top or partition name |

Each component stores a resource location in `Id`, integer `X` and `Y`, and a namespaced `Properties` compound. UUID may be omitted. The reader then supplies one. An omitted property takes its upstream default. Coordinates run from 0 through 15 on both axes. Generated relays use default rightward orientation and no mirror. [PlacedComponent](https://github.com/patryk3211/PowerGrid/blob/e22874b00af05500a11063aef017f579e4943993/src/main/java/org/patryk3211/powergrid/circuits/schematic/PlacedComponent.java)

| Registered component | Footprint | Relative pads in node-index order |
| --- | --- | --- |
| powergrid:connector | 3×3 | (1,1), label property `powergrid:label` |
| powergrid:relay | 4×3 | coil (0,0), coil (0,2), NC (2,0), common (3,1), NO (2,2) |
| powergrid:via | 1×1 | (0,0), connects both copper layers |

Interior routing vias use upstream defaults. Vias can sit beneath packages while retaining exclusive pad clearance. Edge vias and vertical passthroughs have additional world-connection behavior. The router creates only interior vias. [Component registrations](https://github.com/patryk3211/PowerGrid/blob/e22874b00af05500a11063aef017f579e4943993/src/main/java/org/patryk3211/powergrid/circuits/components/Components.java) [Via behavior](https://github.com/patryk3211/PowerGrid/blob/e22874b00af05500a11063aef017f579e4943993/src/main/java/org/patryk3211/powergrid/circuits/components/ViaComponent.java)

For point (x,y), direction bits start at `4*(16*y+x)`. The four offsets are up, down, left and right. A conductive segment requires reciprocal bits on adjacent points. A same-layer intersection shares a node. Front and back can cross independently except at through pads. Package bodies allow traces underneath. Routing has no diagonal or arbitrary point-to-point edges. [TraceMatrix](https://github.com/patryk3211/PowerGrid/blob/e22874b00af05500a11063aef017f579e4943993/src/main/java/org/patryk3211/powergrid/circuits/schematic/TraceMatrix.java) [Flood traversal, bounds and collision rules](https://github.com/patryk3211/PowerGrid/blob/e22874b00af05500a11063aef017f579e4943993/src/main/java/org/patryk3211/powergrid/circuits/schematic/CircuitSchematic.java)

A baked board groups pad nodes by connected copper. A pair receives one wire with the sum of its pad resistances. A larger bundle gets a junction plus a wire per pad. Interior vias join copper and contribute no simulation terminal. This makes the simulation wire count independent of the number of copper segments. The compiler emits a flat board per file. Hierarchical Verilog becomes flattened electrical circuitry. Multi-board assemblies use ordinary world wiring between real connectors. [BakedCircuit](https://github.com/patryk3211/PowerGrid/blob/e22874b00af05500a11063aef017f579e4943993/src/main/java/org/patryk3211/powergrid/circuits/circuitboard/BakedCircuit.java)

Legacy exports can have full-pixel traces and no version tag. The inspector reads their component inventories. Geometry validation targets directional version 2 and the implemented footprints. `ponder-relay.nbt` and `ponder-via.nbt` are extracted from the embedded schematic compounds in the pinned upstream Ponder structures named `relay.nbt` and `via.nbt`. Extraction changes their enclosing container. The upstream license and copyright cover those assets. [Source fixtures](https://github.com/patryk3211/PowerGrid/tree/e22874b00af05500a11063aef017f579e4943993/src/main/resources/assets/powergrid/ponder/circuit)
