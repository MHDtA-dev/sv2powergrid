# Relay logic and operating conditions

An ordinary Power Grid relay has a resistive coil and two complementary 0.05 Ω contacts. The default pickup setting is 12 V. The upstream component chooses a 1.2 W target, giving a 120 Ω coil and 0.1 A pickup current. The switch tests a strict greater-than threshold after solver convergence. At the default configuration, dropout occurs below 90% of pickup current. The coil thermal model is sized for twice the pickup current and the contacts for 32 A. [RelayComponent](https://github.com/patryk3211/PowerGrid/blob/e22874b00af05500a11063aef017f579e4943993/src/main/java/org/patryk3211/powergrid/circuits/components/RelayComponent.java) [RelaySwitchWire](https://github.com/patryk3211/PowerGrid/blob/e22874b00af05500a11063aef017f579e4943993/src/main/java/org/patryk3211/powergrid/electricity/sim/special/RelaySwitchWire.java)

The default 15 V high gives 0.125 A in an ideal energized ordinary coil, with 3 V of pickup margin. Low is the shared 0 V return. The source must supply coil current and each input driver must both source and sink its downstream loads. Use actively driven switches or changeover contacts and high-impedance probes. A disconnected input, weak pull-up or lamp load changes the electrical problem.

The mapper estimates loading from the reachable downstream coils through each possible contact path. It sums their maximum currents to bound drop across 0.05 Ω contacts and 0.002 Ω pad resistances. It checks pickup margin, nominal coil-current limits, passive contact loops and contact current. The bound assumes stiff supplies and input sources at each board. User wiring resistance, source droop, external loads, ambient heat and transients require measurement. When current demand exceeds budget, split the loading or supply a separately driven buffer stage. Automatic buffer-tree sizing for world wiring is outside this implementation.

| Function | Relay realization |
| --- | --- |
| Constant 0 or 1 | Direct connection to the corresponding supply connector |
| BUF or NOT | Select the two rails in the required order |
| MUX | Selector drives the coil. Contacts select A or B |
| AND or OR | Select one input or a rail |
| NAND, NOR, XOR or XNOR | Two cascaded changeover contacts including an inverted input |
| D latch | Transparent data selection with a restoring relay. In hold, the restored output feeds back |
| DFF | Opposite-phase master and slave latches, external clock connected to both selectors |
| Enabled DFF | D input selects new data or restored Q before capture |
| Synchronous reset | Reset selects a rail on the D path. SDFFCE preserves enable-over-reset priority |
| Asynchronous reset | Reset forces both master and slave storage independently of the clock |

The separate compact memory strategy uses a polarized relay at a 6 V threshold with the negative coil terminal at VMID. A selected 0 V or 15 V writes opposite polarities. A selected midpoint leaves the coil near zero current and retains the contact state. At 7.5 V across a 30 Ω coil, the estimated write current is 0.25 A. Supply VMID at half the selected supply voltage. The compact word clock enable is latched during the inactive clock phase to avoid an enable change generating a spurious active edge.

## Clock protocol

Drive reset, enables and data to valid levels. Allow relays to settle before changing the clock. Apply the specified active edge, hold data and control steady during settling, then return to the inactive level and settle again. For asynchronous reset also allow both latch stages to settle before release. Clock and reset polarities come from the Yosys cells. Generated circuits assume a common reference and adequate clock-drive current on every board. Changing input data concurrently with a clock edge has no defined setup/hold margin here.

The simulation solves an electrical network and updates relay state from converged coil currents. A deep chain can require several solve steps. The verification harness allows 16 calls to calculate(1) after each stimulus in its selected networks. This is a test dwell, and no maximum Minecraft clock frequency has been measured. Solver backend, configuration, world wiring and heat can affect results. [ElectricalNetwork](https://github.com/patryk3211/PowerGrid/blob/e22874b00af05500a11063aef017f579e4943993/src/main/java/org/patryk3211/powergrid/electricity/sim/ElectricalNetwork.java)

The registry also includes resistors, diodes, NPN/PNP BJTs, capacitors, switches, tubes, gauges and double-pole relays. The BJT component instantiates a nonlinear BJTWire with default gain 20, separate thermal accounting and a 20 W rating. The default synthesis library uses changeover contacts because their selectable sources restore full rail levels and their behavior can be tested with the upstream solver. Transistor pin loading, degraded levels and switching margins would need separate characterization for a transistor library. [BJTComponent](https://github.com/patryk3211/PowerGrid/blob/e22874b00af05500a11063aef017f579e4943993/src/main/java/org/patryk3211/powergrid/circuits/components/BJTComponent.java)
