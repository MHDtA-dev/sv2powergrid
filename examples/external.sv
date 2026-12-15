(* blackbox *) module external_rom(input logic addr, output logic data);
endmodule

module rom_reader(input logic address, output logic inverted);
    logic value;
    external_rom mem(.addr(address), .data(value));
    assign inverted = ~value;
endmodule
