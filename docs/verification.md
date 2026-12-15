# Verification and reproducibility

The release checks used Python 3.12.6, Yosys 0.70+post at `0c11ea098be065e585a90a06e7b7da49936cf231`, a working ABC, Java 21 and Power Grid revision `e22874b00af05500a11063aef017f579e4943993`.

## Python and HDL checks

```sh
python -m pip install .
python -m unittest discover -s tests -v
```

The suite exercises the CLI stages, invalid nets, stage budgets, bus indexing, board boundaries, collisions, broken copper, repeatability, actual upstream fixture data, memory budgets, external contracts, parameters, macros and paths containing spaces. Yosys proves equivalence for the half adder, full adder, positive-edge DFF and asynchronous-reset DFF by building equivalence cells and running simple and inductive checks. The integration tests require Yosys and report skips when it is absent.

## Electrical solver checks

Clone the exact upstream checkout once. Run from this project's root in a POSIX shell. The first Gradle run needs the dependencies available from its configured repositories.

```sh
git clone https://github.com/patryk3211/PowerGrid /tmp/PowerGrid
git -C /tmp/PowerGrid checkout e22874b00af05500a11063aef017f579e4943993
upstream=/tmp/PowerGrid
python verification/cases.py /tmp/relay-cases.json
"$upstream/gradlew" -p verification/solver -Pupstream="$upstream" installDist
verification/solver/build/install/powergrid-relay-check/bin/powergrid-relay-check \
  /tmp/relay-cases.json > /tmp/relay-solver.log
tail -1 /tmp/relay-solver.log
```

The harness ran **100 network cases**. The first 81 cover the complete combinational truth tables, both latch polarities, both DFF edges, clock enables, synchronous and asynchronous resets, reset values and reset/enable priority. The remaining 19 exercise the shipped example circuits, including the compact register, assembled CPU, RAM and ALU. Each case has multiple stimuli and voltage assertions. The example tests recover terminal networks from the shipped native bytes, then join partition terminals according to each wiring manifest.

The harness uses upstream ElectricalNetwork, JavaMNA, ElectricWire, VoltageSourceCoupling and RelaySwitchWire. Its bench constructs the coil and contact values from RelayComponent.bake and includes pad resistance. It uses ideal referenced voltage sources, high-impedance output probes, default holding-current fraction and an assumed 0.05 Ω lead per board connector in partition tests. Explicitly referenced bench sources allow the solver's automatic floating-network anchor to be disabled, as in upstream electrical tests. The bench checks high outputs above 12 V and low outputs within 1 V of return after 16 solve steps. These checks establish behavior for the test conditions.

The harness includes small adapters for logging, Java backend selection, a pair type and the unused transmission-line marker. Solver code comes directly from the upstream checkout during compilation. No harness or interpreter runs in Minecraft.

## Native reader checks

The format harness exercises Minecraft's NbtIo, Power Grid's CircuitSchematic reader and writer, its actual component classes, canPlace and findNodeBundles. A three-entry test registry and resource-location adapter provide headless access to the common mod classes. The checker rejects dropped components, changed supplied properties, illegal placement and disagreement between upstream terminal bundles and routed electrical IR. The release run checked **88 generated board files** and the genuine directional via fixture. The legacy relay fixture is covered by the Python inspector.

```sh
project_dir="$PWD"
upstream=/tmp/PowerGrid
python verification/generate.py /tmp/board-catalog /tmp/board-intermediates
"$upstream/gradlew" -p "$upstream" -I "$project_dir/verification/format-classpath.gradle" \
  -Dboard.classpath=/tmp/board-classpath :fabric:boardTestClasspath
mkdir -p /tmp/board-check-classes
javac -proc:none -cp "$(cat /tmp/board-classpath)" -d /tmp/board-check-classes \
  $(find verification/format -name '*.java')
java -cp "/tmp/board-check-classes:$(cat /tmp/board-classpath)" FormatCheck \
  /tmp/board-catalog /tmp/board-intermediates
java -cp "/tmp/board-check-classes:$(cat /tmp/board-classpath)" FormatCheck \
  tests/fixtures/ponder-via.nbt
```

For a generated Create world schematic, run `WorldCheck` with the same classpath and the structure filename. It reads the Minecraft NBT, deserializes the embedded boards, computes external terminal counts, and resolves both ends of every wire after an offset using Power Grid's endpoint deserializer. The Python integration test separately compares the connected terminal groups against the partition manifest, including aliased ports.

Choose fresh output directories for catalog generation. To check only import, placement and property round trips, pass `examples/boards` without an intermediate directory.

## Scope of the result

Live client import, crafting, thermal endurance, native solver acceleration, setup/hold margins, sustained clock speed and a 32-bit RISC-V implementation still require validation. Linux and Windows remain untested. Verification uses a headless registry with the pinned footprints. Mod versions with changed IDs, footprints, serialization or solver thresholds require another backend review. World wire lengths, ground referencing, driver impedance and external loads can invalidate the bench assumptions. Confirm supply and logic levels under actual load before raising clock speed.
