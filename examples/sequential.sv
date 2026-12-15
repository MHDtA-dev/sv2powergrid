module dff(input logic clk, d, output logic q);
    always_ff @(posedge clk) q <= d;
endmodule

module reset_dff(input logic clk, rst, d, output logic q);
    always_ff @(posedge clk or posedge rst)
        if (rst) q <= 0;
        else q <= d;
endmodule

module reg4(input logic clk, en, input logic [3:0] d, output logic [3:0] q);
    always_ff @(posedge clk) if (en) q <= d;
endmodule

module counter4(input logic clk, rst, output logic [3:0] q);
    always_ff @(posedge clk) q <= rst ? 0 : q + 1'b1;
endmodule

module shift8(input logic clk, d, output logic [7:0] q);
    always_ff @(posedge clk) q <= {q[6:0], d};
endmodule

module regfile(input logic clk, we, input logic [1:0] wa, ra,
               input logic [3:0] d, output logic [3:0] q);
    logic [3:0] words [4];
    always_ff @(posedge clk) if (we) words[wa] <= d;
    assign q = words[ra];
endmodule

module small_mem(input logic clk, we, addr, d, output logic q);
    logic words [2];
    always_ff @(posedge clk) if (we) words[addr] <= d;
    assign q = words[addr];
endmodule

module fsm(input logic clk, rst, advance, output logic active);
    typedef enum logic {IDLE, ACTIVE} state_t;
    state_t state;
    always_ff @(posedge clk)
        if (rst) state <= IDLE;
        else if (advance) state <= state == IDLE ? ACTIVE : IDLE;
    assign active = state == ACTIVE;
endmodule

// One bit per cycle, LSB first. Clear carry on a separate edge between words.
module serial_add(input logic clk, clear, a, b, output logic sum);
    logic carry, next_carry;
    logic propagate_bit;
    assign propagate_bit = a ^ b;
    assign sum = propagate_bit ^ carry;
    assign next_carry = propagate_bit ? carry : a;
    always_ff @(posedge clk) carry <= clear ? 0 : next_carry;
endmodule

// Two-address Harvard demonstrator with one accumulator bit and a hardwired ROM.
// Address 0 loads the external data bit. Address 1 complements the accumulator.
module tiny_cpu(input logic clk, rst, data_in, output logic acc, pc);
    always_ff @(posedge clk) begin
        pc <= rst ? 1'b0 : ~pc;
        acc <= pc ? ~acc : data_in;
    end
endmodule
