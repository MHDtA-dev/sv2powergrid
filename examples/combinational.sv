module inverter(input logic a, output logic y);
    assign y = ~a;
endmodule

module nand2(input logic a, b, output logic y);
    assign y = ~(a & b);
endmodule

module mux2(input logic a, b, s, output logic y);
    assign y = s ? b : a;
endmodule

module half_adder(input logic a, b, output logic sum, carry);
    assign {carry, sum} = a + b;
endmodule

module full_adder(input logic a, b, cin, output logic sum, carry);
    logic partial, c0, c1;
    half_adder first(a, b, partial, c0);
    half_adder second(partial, cin, sum, c1);
    assign carry = c0 | c1;
endmodule

module alu8(input logic [7:0] a, b, input logic [1:0] op, output logic [7:0] y);
    always_comb case (op)
        0: y = a + b;
        1: y = a & b;
        2: y = a | b;
        3: y = a ^ b;
    endcase
endmodule

// Fully specified table. Yosys may implement it directly as gates.
module rom4(input logic [1:0] addr, output logic y);
    logic data [4];
    initial begin
        data[0]=0;
        data[1]=1;
        data[2]=1;
        data[3]=0;
    end
    assign y=data[addr];
endmodule

module constants(output logic zero, one);
    assign zero = 1'b0;
    assign one = 1'b1;
endmodule
