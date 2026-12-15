# Testing the example circuits

The board catalog was built from `combinational.sv` and `sequential.sv`. Each standalone `.nbt` can be imported directly. For a directory, import each numbered board and wire its labelled terminals using that directory's `wiring.json`. The `external` entries identify the original HDL port bits. The integer in square brackets is the HDL bit index.

Use 0 V for zero and 15 V for one, with one common return. Use high-impedance output probes. Start with the clock low. Set data and controls, wait for settling, raise the clock, wait, then lower it and wait again. Repeat the following checks after loading or assembling each design.

| Top or assembly | In-game check |
| --- | --- |
| inverter | Toggle a from 0 to 1. The output changes from 1 to 0. |
| nand2 | Step a,b through 00, 01, 10, 11. Read 1, 1, 1, 0. |
| constants | Power the two rail connectors. Read zero at 0 V and one at 15 V. |
| half_adder | Step a,b through 00, 01, 10, 11. Read carry,sum as 00, 01, 01, 10. |
| full_adder | Vary a,b,cin. Read carry,sum as the two-bit count of high inputs. Three high inputs produce 11. |
| mux2 | Set a=0 and b=1. Toggle s to select a or b. Reverse a,b and repeat. |
| dff | Capture d=1 on a rising edge. Change d to 0 while clk is high. Q holds 1 through the falling edge and changes to 0 on the next rising edge. |
| reset_dff | Capture 1. Assert rst while the clock is high. Q clears immediately after relay settling. Release rst and capture again. |
| reg4 | Write 0101 with en high. Set d=0011 and en low, then clock. Q retains 0101. |
| reg4_compact | Repeat the reg4 test with a 7.5 V VMID supply. Change en during the high clock phase and confirm Q holds. |
| counter4 | Clock once with rst high. Release rst. Read 0, 1, …, 15, 0 on successive rising edges. |
| alu8 | Use a=0x55 and b=0x63. For op=0,1,2,3 read 0xB8, 0x41, 0x77, 0x36. Addition wraps to eight bits. |
| shift8 | Clock in 1,0,1,0,0,1,0,1. After eight edges read 0xA5. The newest bit is q[0]. |
| regfile | With we high write 9, 7, 0, 15 to addresses 0, 1, 2, 3 on separate edges. Lower we and select each ra to read those values without clocking. |
| fsm | Reset on a rising edge. Pulse advance on successive rising edges. Active alternates between 0 and 1. With advance low it holds. |
| small_mem | Write 1 to address 0 and 0 to address 1 using we and two rising edges. Lower we. Switch addr to read each bit. |
| rom4 | Set addr to 0,1,2,3 and read 0,1,1,0. This read-only example requires no clock. |
| serial_add | Pulse clear on a separate edge. Add two LSB-first bit streams. Read sum after data settles, before the rising edge that saves the new carry. For 0011 + 0001 the four successive sum samples are 0,0,1,0. |
| tiny_cpu | Clock with rst high to set the one-bit program counter to 0. Release rst and set data_in=0. The next edge executes LOAD, giving pc=1 and acc=0. The following edge executes complement, giving pc=0 and acc=1. Repeat with data_in=1. |

The tiny processor's program is a fixed two-instruction ROM implemented in combinational control. Reset initializes the program counter. The first LOAD establishes the accumulator. The three-board assembly contains 35 parts including connectors and vias. Its electrical test uses the generated NBT and wiring manifest. A full RISC-V processor and live in-game execution remain unverified.

`external.sv` demonstrates a separately provided ROM. Run the following command, then connect the outbound address and the return data to an external circuit with that interface. Set its contents to [0,1]. The inverted output should be [1,0] as the address changes.

```sh
sv2powergrid synth examples/external.sv --top rom_reader \
  --external-module external_rom -o rom-reader.nbt
```
